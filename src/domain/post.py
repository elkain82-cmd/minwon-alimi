from dataclasses import dataclass
from datetime import UTC, datetime

from src.domain.errors import InvalidPostError

_REQUIRED_TEXT_FIELDS = ("source", "post_id", "title", "url")


@dataclass(frozen=True, slots=True)
class Post:
    source: str
    post_id: str
    title: str
    author: str
    url: str
    created_at: datetime
    content_summary: str = ""
    category: str = ""

    def __post_init__(self) -> None:
        for field in _REQUIRED_TEXT_FIELDS:
            if not getattr(self, field).strip():
                raise InvalidPostError(f"{field} is required")
        if self.created_at.tzinfo is None:
            # naive 시각은 서버 시간대에 따라 해석이 달라져 KST/UTC 혼동을 일으킨다
            raise InvalidPostError("created_at must be timezone-aware")
        object.__setattr__(self, "created_at", self.created_at.astimezone(UTC))

    @property
    def identity(self) -> tuple[str, str]:
        return (self.source, self.post_id)
