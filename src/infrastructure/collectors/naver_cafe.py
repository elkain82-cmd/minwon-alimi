import time
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

import httpx

from src.domain.errors import BusinessError
from src.domain.post import Post
from src.infrastructure.collectors.http import send
from src.ports.collector import CollectorPort

SOURCE = "naver_cafe"
LIST_URL = (
    "https://apis.naver.com/cafe-web/cafe-boardlist-api/v1/cafes/{cafe}/menus/{menu}/articles"
)
ARTICLE_URL = "https://cafe.naver.com/ca-fe/cafes/{cafe}/articles/{article}"
# API가 허용하는 최대치. 방해 금지 시간 동안 쌓인 글이 한 페이지를 넘어 누락되는 위험을 줄인다
PAGE_SIZE = 50


class NaverCafeCollector(CollectorPort):
    """네이버 카페 게시판 목록 API(비공식) 어댑터.

    쿠키가 없어도 제목·작성자·시각은 받을 수 있고, 로그인 쿠키가 있으면 요약도 채워진다.
    """

    def __init__(
        self,
        client: httpx.Client,
        *,
        cafe_id: str,
        menu_id: str,
        cookie: str | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._client = client
        self._cafe_id = cafe_id
        self._menu_id = menu_id
        self._cookie = cookie
        self._sleep = sleep

    @property
    def source(self) -> str:
        return SOURCE

    def fetch_recent_posts(self, known_ids: frozenset[str] | None) -> list[Post]:
        headers = {"Cookie": self._cookie} if self._cookie else {}
        response = send(
            self._client,
            "GET",
            LIST_URL.format(cafe=self._cafe_id, menu=self._menu_id),
            params={"page": 1, "pageSize": PAGE_SIZE, "sortBy": "TIME", "viewType": "L"},
            headers=headers,
            sleep=self._sleep,
        )
        try:
            entries = response.json()["result"]["articleList"]
            return [
                self._to_post(entry["item"])
                for entry in entries
                if entry.get("type") == "ARTICLE" and not entry["item"].get("blindArticle")
            ]
        except (ValueError, KeyError, TypeError, AttributeError) as error:
            raise BusinessError(f"unexpected naver article list format: {error!r}") from error

    def _to_post(self, item: dict[str, Any]) -> Post:
        article_id = str(item["articleId"])
        return Post(
            source=SOURCE,
            post_id=article_id,
            title=item["subject"],
            author=item["writerInfo"]["nickName"],
            url=ARTICLE_URL.format(cafe=self._cafe_id, article=article_id),
            created_at=datetime.fromtimestamp(item["writeDateTimestamp"] / 1000, tz=UTC),
            content_summary=item.get("summary") or "",
            category=item.get("headName") or "",
        )
