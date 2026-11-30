import re
from collections.abc import Iterable
from dataclasses import dataclass

from src.domain.errors import InvalidRoutingRuleError
from src.domain.post import Post

WILDCARD_SOURCE = "*"
MATCHABLE_FIELDS = frozenset({"title", "content_summary", "author", "category"})
_WHITESPACE = re.compile(r"\s+")


def _normalize(text: str) -> str:
    # 게시글마다 띄어쓰기가 제각각이라("주차장"/"주 차장") 공백을 제거하고 비교한다
    return _WHITESPACE.sub("", text).lower()


@dataclass(frozen=True, slots=True)
class RoutingRule:
    name: str
    source: str
    targets: tuple[str, ...]
    keywords: tuple[str, ...] = ()
    exclude_keywords: tuple[str, ...] = ()
    match_fields: tuple[str, ...] = ("title",)

    def __post_init__(self) -> None:
        for field in ("targets", "keywords", "exclude_keywords", "match_fields"):
            object.__setattr__(self, field, tuple(getattr(self, field)))

        if not self.source.strip():
            raise InvalidRoutingRuleError(f"[{self.name}] source is required")
        if not self.targets:
            raise InvalidRoutingRuleError(f"[{self.name}] at least one target is required")
        unknown = set(self.match_fields) - MATCHABLE_FIELDS
        if unknown:
            raise InvalidRoutingRuleError(f"[{self.name}] unknown match_fields: {sorted(unknown)}")
        if any(not _normalize(k) for k in (*self.keywords, *self.exclude_keywords)):
            raise InvalidRoutingRuleError(f"[{self.name}] keywords must not be blank")

    def matches(self, post: Post) -> bool:
        if self.source != WILDCARD_SOURCE and self.source != post.source:
            return False
        haystack = _normalize(" ".join(getattr(post, f) for f in self.match_fields))
        if any(_normalize(k) in haystack for k in self.exclude_keywords):
            return False
        if not self.keywords:
            return True
        return any(_normalize(k) in haystack for k in self.keywords)


def route(post: Post, rules: Iterable[RoutingRule]) -> list[str]:
    targets: list[str] = []
    for rule in rules:
        if rule.matches(post):
            targets.extend(t for t in rule.targets if t not in targets)
    return targets
