import json
import logging
import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from urllib.parse import urljoin

import httpx
from bs4 import BeautifulSoup, Tag

from src.domain.errors import BusinessError, ExternalSystemError
from src.domain.kst import KST
from src.domain.post import Post
from src.infrastructure.collectors.http import send
from src.ports.collector import CollectorPort

SOURCE = "apartner"
BOARD = "complaint"
LOGIN_PATH = "/v2/login"
LIST_PATH = f"/v2/boards/{BOARD}"
DETAIL_PATH = f"/v2/boards/{BOARD}/{{post_id}}"
SESSION_COOKIE = "hp_access_token"
DEFAULT_DETAIL_DELAY = 1.5

# 서버 액션 ID는 사이트를 배포할 때마다 바뀔 수 있어 매번 로그인 화면의 스크립트에서 찾는다
_LOGIN_ACTION = re.compile(r'\("([0-9a-f]{40,})",[^()"]*,"loginAction"\)')
# React가 서버 액션 인자를 보내는 형식: 0번은 인자 목록, FormData 값은 "_1_" 접두사
_ACTION_ARGS = json.dumps([{}, "$K1"], separators=(",", ":"))
_POST_ID = re.compile(rf"/boards/{BOARD}/(\d+)$")
_DETAIL_DATETIME = re.compile(r"\d{4}\.\d{2}\.\d{2} \d{2}:\d{2}:\d{2}")
# 화면 class 이름은 "{자동 생성 접두사}_{이름}" 형태라 배포마다 접두사가 바뀐다
_FIRST_DATE_CLASS = re.compile(r"_firstDate$")
_COMMENT_COUNT_CLASS = re.compile(r"_commentCount$")

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class _ListRow:
    post_id: str
    category: str
    title: str
    author: str
    listed_on: datetime


@dataclass(frozen=True, slots=True)
class _Detail:
    created_at: datetime
    body: str


def _text(tag: Tag) -> str:
    return " ".join(tag.get_text(" ").split())


class ApartnerCollector(CollectorPort):
    """아파트너 웹 민원 게시판 어댑터 (Next.js 서버 렌더링 HTML).

    목록에는 등록 날짜만 있어 시각·본문을 얻으려면 상세 페이지가 필요하다.
    요청 수를 줄이려고 새 글에 한해서만 상세를 조회한다.
    """

    def __init__(
        self,
        client: httpx.Client,
        *,
        base_url: str,
        user_id: str,
        password: str,
        detail_delay: float = DEFAULT_DETAIL_DELAY,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._client = client
        self._base = base_url.rstrip("/")
        self._user_id = user_id
        self._password = password
        self._detail_delay = detail_delay
        self._sleep = sleep

    @property
    def source(self) -> str:
        return SOURCE

    def fetch_recent_posts(self, known_ids: frozenset[str] | None) -> list[Post]:
        self._sign_in()
        rows = self._fetch_list()
        posts = []
        for row in rows:
            # 첫 실행은 기준점 저장만 하므로 상세가 필요 없다
            detail = None
            if known_ids is not None and row.post_id not in known_ids:
                detail = self._fetch_detail(row.post_id)
            posts.append(self._to_post(row, detail))
        return posts

    def _sign_in(self) -> None:
        # 로그인된 상태로는 로그인 화면이 홈으로 넘어가 서버 액션 ID를 찾을 수 없다
        self._client.cookies.clear()
        action_id = self._find_login_action()
        response = send(
            self._client,
            "POST",
            self._base + LOGIN_PATH,
            files=[
                ("_1_id", (None, self._user_id)),
                ("_1_password", (None, self._password)),
                ("0", (None, _ACTION_ARGS)),
            ],
            headers={
                "Next-Action": action_id,
                "Accept": "text/x-component",
                "Origin": self._base,
                "Referer": self._base + LOGIN_PATH,
            },
            sleep=self._sleep,
        )
        # 실패 응답에도 200이 오고 사유는 본문에 있다. 계정 정보가 섞일 수 있어 본문은 남기지 않는다
        if SESSION_COOKIE not in response.cookies:
            raise ExternalSystemError(
                f"apartner login failed (status={response.status_code}, no session cookie)"
            )

    def _find_login_action(self) -> str:
        page = send(self._client, "GET", self._base + LOGIN_PATH, sleep=self._sleep)
        soup = BeautifulSoup(page.text, "html.parser")
        sources = [s["src"] for s in soup.find_all("script", src=True)]
        for src in dict.fromkeys(sources):
            script = send(self._client, "GET", urljoin(self._base + "/", src), sleep=self._sleep)
            if match := _LOGIN_ACTION.search(script.text):
                return match.group(1)
        raise BusinessError("apartner loginAction not found in login page scripts")

    def _fetch_list(self) -> list[_ListRow]:
        response = send(self._client, "GET", self._base + LIST_PATH, sleep=self._sleep)
        if response.is_redirect:
            raise ExternalSystemError("apartner session rejected (redirected from board list)")
        soup = BeautifulSoup(response.text, "html.parser")
        if soup.find("table") is None:
            raise BusinessError("apartner board list has no table")
        # 로딩용 빈 표가 함께 오므로 글 링크가 있는 행만 읽는다
        rows = [
            self._parse_row(tr)
            for tr in soup.select("table tbody tr")
            if tr.select_one("td[data-column=title] a[href]")
        ]
        if not rows:
            # 이 게시판은 비는 일이 없다. 조용히 빈 목록을 돌려주면 구조 변경을 놓친다
            raise BusinessError("apartner board list has no posts")
        return rows

    @staticmethod
    def _parse_row(tr: Tag) -> _ListRow:
        cells = {td["data-column"]: td for td in tr.select("td[data-column]")}
        missing = {"category", "title", "writer", "regDate"} - cells.keys()
        if missing:
            raise BusinessError(f"apartner list row lacks columns {sorted(missing)}")
        link = cells["title"].select_one("a[href]")
        post_id = _POST_ID.search(link["href"])
        if post_id is None:
            raise BusinessError(f"unexpected apartner post link {link['href']!r}")
        for count in link.find_all(class_=_COMMENT_COUNT_CLASS):
            count.decompose()
        date_text = _text(cells["regDate"])
        try:
            listed_on = datetime.strptime(date_text, "%Y.%m.%d").replace(tzinfo=KST)
        except ValueError as error:
            raise BusinessError(f"unexpected apartner list date {date_text!r}") from error
        return _ListRow(
            post_id=post_id.group(1),
            category=_text(cells["category"]),
            title=_text(link),
            author=_text(cells["writer"]),
            listed_on=listed_on,
        )

    def _fetch_detail(self, post_id: str) -> _Detail | None:
        self._sleep(self._detail_delay)
        try:
            response = send(
                self._client,
                "GET",
                self._base + DETAIL_PATH.format(post_id=post_id),
                sleep=self._sleep,
            )
            return self._parse_detail(response.text)
        except (ExternalSystemError, BusinessError) as error:
            # 상세 하나 때문에 새 글 알림 전체를 막지 않도록 목록 정보로 대신한다
            logger.warning("apartner detail %s unavailable: %s", post_id, type(error).__name__)
            return None

    @staticmethod
    def _parse_detail(html: str) -> _Detail:
        soup = BeautifulSoup(html, "html.parser")
        # 글 머리에는 수정 시각도 있고 댓글에도 시각이 있어, 최초 작성 시각 칸에서만 찾는다
        first_date = soup.find(class_=_FIRST_DATE_CLASS)
        match = _DETAIL_DATETIME.search(first_date.get_text(" ")) if first_date else None
        if match is None:
            raise BusinessError("apartner detail has no first-written timestamp")
        # 댓글 본문도 "_body"로 끝나므로 같은 화면 묶음(접두사)의 본문만 고른다
        prefix = next(c for c in first_date["class"] if _FIRST_DATE_CLASS.search(c))
        body = soup.find(class_=prefix.removesuffix("firstDate") + "body")
        return _Detail(
            created_at=datetime.strptime(match.group(), "%Y.%m.%d %H:%M:%S").replace(tzinfo=KST),
            body=_text(body) if body else "",
        )

    def _to_post(self, row: _ListRow, detail: _Detail | None) -> Post:
        return Post(
            source=SOURCE,
            post_id=row.post_id,
            title=row.title,
            author=row.author,
            url=self._base + DETAIL_PATH.format(post_id=row.post_id),
            created_at=detail.created_at if detail else row.listed_on,
            content_summary=detail.body if detail else "",
            category=row.category,
        )
