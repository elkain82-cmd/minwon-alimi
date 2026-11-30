import logging
import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

import httpx
from bs4 import BeautifulSoup, Tag

from src.domain.errors import BusinessError, ExternalSystemError
from src.domain.kst import KST
from src.domain.post import Post
from src.infrastructure.collectors.http import send
from src.ports.collector import CollectorPort

SOURCE = "apartner"
BOARD = "complaint"
SIGN_IN_PATH = "/v2/sign/in"
LIST_PATH = f"/v2/board/lists/{BOARD}"
DETAIL_PATH = f"/v2/board/view/{BOARD}/{{post_id}}"
DEFAULT_DETAIL_DELAY = 1.5

_POST_ID = re.compile(rf"goList\('{BOARD}','(\d+)'\)")
_DETAIL_DATETIME = re.compile(r"\d{4}\.\d{2}\.\d{2} \d{2}:\d{2}:\d{2}")
_LIST_COLUMNS = 6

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
    """아파트너 웹 민원 게시판 어댑터 (서버 렌더링 HTML).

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
        response = send(
            self._client,
            "POST",
            self._base + SIGN_IN_PATH,
            data={"id": self._user_id, "passwd": self._password, "refer": LIST_PATH},
            headers={"X-Requested-With": "XMLHttpRequest"},
            sleep=self._sleep,
        )
        try:
            result = response.json().get("result")
        except (ValueError, AttributeError):
            result = None
        if result != "success":
            # 응답 메시지에 계정 정보가 섞일 수 있어 결과 값만 남긴다
            raise ExternalSystemError(f"apartner login failed (result={result!r})")

    def _fetch_list(self) -> list[_ListRow]:
        response = send(self._client, "GET", self._base + LIST_PATH, sleep=self._sleep)
        if response.is_redirect:
            raise ExternalSystemError("apartner session rejected (redirected from board list)")
        table = BeautifulSoup(response.text, "html.parser").find("table")
        if table is None:
            raise BusinessError("apartner board list has no table")
        return [row for tr in table.select("tbody tr") if (row := self._parse_row(tr))]

    @staticmethod
    def _parse_row(tr: Tag) -> _ListRow | None:
        link = tr.find("a", href=_POST_ID)
        if link is None:
            # "등록된 글이 없습니다" 같은 안내 행
            return None
        cells = tr.find_all("td")
        if len(cells) < _LIST_COLUMNS:
            raise BusinessError(f"apartner list row has {len(cells)} columns")
        date_text = _text(cells[5])
        try:
            listed_on = datetime.strptime(date_text, "%Y.%m.%d").replace(tzinfo=KST)
        except ValueError as error:
            raise BusinessError(f"unexpected apartner list date {date_text!r}") from error
        return _ListRow(
            post_id=_POST_ID.search(link["href"]).group(1),
            category=_text(cells[0]),
            title=_text(link),
            author=_text(cells[3]),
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
        info = soup.select_one(".writer-info")
        # 댓글에도 시각이 있어 글쓴이 정보 영역 안에서만 찾는다
        match = _DETAIL_DATETIME.search(info.get_text(" ")) if info else None
        if match is None:
            raise BusinessError("apartner detail has no timestamp")
        body = soup.select_one(".contents-text-area")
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
