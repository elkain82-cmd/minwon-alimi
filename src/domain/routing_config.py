from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime, time
from types import MappingProxyType
from typing import Any

from src.domain.errors import InvalidRoutingConfigError
from src.domain.kst import KST
from src.domain.post import Post
from src.domain.routing import RoutingRule, route

TARGET_REQUIRED_OPTIONS: Mapping[str, tuple[str, ...]] = MappingProxyType(
    {
        "messenger_bot_r": ("room",),
        "kakao_memo": (),
        "telegram": ("chat_id",),
    }
)


@dataclass(frozen=True, slots=True)
class Target:
    id: str
    type: str
    options: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.type not in TARGET_REQUIRED_OPTIONS:
            raise InvalidRoutingConfigError(f"target [{self.id}] unknown type: {self.type}")
        missing = [k for k in TARGET_REQUIRED_OPTIONS[self.type] if not self.options.get(k)]
        if missing:
            raise InvalidRoutingConfigError(f"target [{self.id}] missing options: {missing}")
        object.__setattr__(self, "options", MappingProxyType(dict(self.options)))

    @property
    def room(self) -> str | None:
        return self.options.get("room")


@dataclass(frozen=True, slots=True)
class QuietHours:
    start: time
    end: time

    def __post_init__(self) -> None:
        if self.start == self.end:
            raise InvalidRoutingConfigError("quiet_hours start and end must differ")

    def contains(self, moment: datetime) -> bool:
        if moment.tzinfo is None:
            raise ValueError("moment must be timezone-aware")
        now = moment.astimezone(KST).time()
        if self.start < self.end:
            return self.start <= now < self.end
        return now >= self.start or now < self.end


@dataclass(frozen=True, slots=True)
class RoutingConfig:
    targets: Mapping[str, Target]
    rules: tuple[RoutingRule, ...]
    quiet_hours: QuietHours | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "targets", MappingProxyType(dict(self.targets)))
        object.__setattr__(self, "rules", tuple(self.rules))

        for key, target in self.targets.items():
            if key != target.id:
                raise InvalidRoutingConfigError(f"target key [{key}] != target id [{target.id}]")

        seen: set[str] = set()
        for rule in self.rules:
            if rule.name in seen:
                raise InvalidRoutingConfigError(f"duplicate rule name: {rule.name}")
            seen.add(rule.name)
            unknown = [t for t in rule.targets if t not in self.targets]
            if unknown:
                raise InvalidRoutingConfigError(f"rule [{rule.name}] unknown targets: {unknown}")

    def targets_for(self, post: Post) -> list[Target]:
        return [self.targets[target_id] for target_id in route(post, self.rules)]
