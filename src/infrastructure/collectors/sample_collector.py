import json
from datetime import datetime
from pathlib import Path

from src.domain.errors import BusinessError
from src.domain.post import Post
from src.ports.collector import CollectorPort


class SampleCollector(CollectorPort):
    """dry-run용 수집기. 실제 사이트 대신 고정된 글 목록을 돌려준다."""

    def __init__(self, source: str, posts: list[Post]) -> None:
        self._source = source
        self._posts = list(posts)

    @property
    def source(self) -> str:
        return self._source

    def fetch_recent_posts(self, known_ids: frozenset[str] | None) -> list[Post]:
        return list(self._posts)


def _to_post(source: str, raw: dict) -> Post:
    return Post(
        source=source,
        post_id=str(raw["post_id"]),
        title=raw["title"],
        author=raw.get("author", ""),
        url=raw["url"],
        created_at=datetime.fromisoformat(raw["created_at"]),
        content_summary=raw.get("content_summary", ""),
        category=raw.get("category", ""),
    )


def load_sample_collectors(path: Path) -> list[SampleCollector]:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        return [
            SampleCollector(source, [_to_post(source, raw) for raw in posts])
            for source, posts in data.items()
        ]
    except (OSError, ValueError, KeyError) as error:
        raise BusinessError(f"invalid sample file {path}: {error}") from error
