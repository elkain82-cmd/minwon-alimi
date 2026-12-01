import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from enum import Enum

from src.domain.alerting import CollectorWarning
from src.domain.errors import BusinessError, ExternalSystemError, InvalidRoutingConfigError
from src.domain.message import DEFAULT_BATCH_THRESHOLD, DEFAULT_SUMMARY_LIMIT
from src.domain.notification import plan_notifications
from src.domain.post import Post
from src.domain.routing_config import RoutingConfig
from src.ports.collector import CollectorPort
from src.ports.notifier import NotifierPort
from src.ports.state_repo import StateRepository

logger = logging.getLogger(__name__)

DEFAULT_SEEN_IDS_LIMIT = 300
_HANDLED_ERRORS = (ExternalSystemError, BusinessError)


class SourceStatus(Enum):
    OK = "ok"
    BOOTSTRAPPED = "bootstrapped"
    DEFERRED = "deferred"
    FAILED = "failed"


@dataclass(frozen=True, slots=True)
class SourceResult:
    source: str
    status: SourceStatus
    new_posts: int = 0
    sent: int = 0
    error: str | None = None
    # "{단계}:{오류 종류}" — 관리자 알림에서 같은 장애를 묶는 기준
    error_key: str | None = None
    warnings: tuple[CollectorWarning, ...] = ()


@dataclass(frozen=True, slots=True)
class RunReport:
    sources: tuple[SourceResult, ...]

    @property
    def has_failures(self) -> bool:
        return any(r.status is SourceStatus.FAILED for r in self.sources)


def _newest_first(posts: Sequence[Post]) -> list[str]:
    return [p.post_id for p in sorted(posts, key=lambda p: p.created_at, reverse=True)]


class CollectAndDispatch:
    def __init__(
        self,
        collectors: Sequence[CollectorPort],
        state_repo: StateRepository,
        notifiers: Mapping[str, NotifierPort],
        config: RoutingConfig,
        *,
        batch_threshold: int = DEFAULT_BATCH_THRESHOLD,
        summary_limit: int = DEFAULT_SUMMARY_LIMIT,
        seen_ids_limit: int = DEFAULT_SEEN_IDS_LIMIT,
    ) -> None:
        missing = sorted({t.type for t in config.targets.values()} - set(notifiers))
        if missing:
            raise InvalidRoutingConfigError(f"no notifier for target types: {missing}")
        self._collectors = list(collectors)
        self._state = state_repo
        self._notifiers = dict(notifiers)
        self._config = config
        self._batch_threshold = batch_threshold
        self._summary_limit = summary_limit
        self._seen_ids_limit = seen_ids_limit

    def execute(self, now: datetime) -> RunReport:
        if now.tzinfo is None:
            raise ValueError("now must be timezone-aware")
        quiet = self._config.quiet_hours
        in_quiet_hours = quiet is not None and quiet.contains(now)
        return RunReport(tuple(self._process(c, in_quiet_hours) for c in self._collectors))

    def _process(self, collector: CollectorPort, in_quiet_hours: bool) -> SourceResult:
        source = collector.source
        try:
            seen = self._state.get_seen_ids(source)
            posts = collector.fetch_recent_posts(None if seen is None else frozenset(seen))
        except _HANDLED_ERRORS as error:
            return self._fail(source, "collect", error)
        result = self._handle(source, seen, posts, in_quiet_hours)
        return replace(result, warnings=tuple(collector.warnings()))

    def _handle(
        self, source: str, seen: list[str] | None, posts: list[Post], in_quiet_hours: bool
    ) -> SourceResult:
        if seen is None:
            # 첫 실행에 기존 글을 모두 보내면 단톡방이 도배되므로 기준점만 저장한다
            return self._save_or_fail(
                source, _newest_first(posts), SourceResult(source, SourceStatus.BOOTSTRAPPED)
            )

        seen_set = set(seen)
        new_posts = [p for p in posts if p.post_id not in seen_set]
        if not new_posts:
            return SourceResult(source, SourceStatus.OK)
        if in_quiet_hours:
            # 상태를 저장하지 않아야 방해 금지 시간이 끝난 뒤 첫 실행에서 다시 신규로 잡힌다
            return SourceResult(source, SourceStatus.DEFERRED, new_posts=len(new_posts))

        notifications = plan_notifications(
            new_posts, self._config, self._batch_threshold, self._summary_limit
        )
        sent = 0
        try:
            for notification in notifications:
                self._notifiers[notification.target.type].send(notification)
                sent += 1
        except _HANDLED_ERRORS as error:
            # 상태를 저장하지 않고 다음 실행에서 재시도한다. 중복 적재는 dedup_key로 막는다
            return self._fail(source, "send", error, new_posts=len(new_posts), sent=sent)

        new_ids = _newest_first(new_posts)
        merged = new_ids + [i for i in seen if i not in set(new_ids)]
        return self._save_or_fail(
            source,
            merged,
            SourceResult(source, SourceStatus.OK, new_posts=len(new_posts), sent=sent),
        )

    def _save_or_fail(self, source: str, ids: list[str], success: SourceResult) -> SourceResult:
        try:
            self._state.save_seen_ids(source, ids[: self._seen_ids_limit])
        except _HANDLED_ERRORS as error:
            return self._fail(
                source, "state", error, new_posts=success.new_posts, sent=success.sent
            )
        return success

    def _fail(
        self, source: str, stage: str, error: Exception, *, new_posts: int = 0, sent: int = 0
    ) -> SourceResult:
        logger.warning("%s %s failed: %s", source, stage, type(error).__name__)
        return SourceResult(
            source,
            SourceStatus.FAILED,
            new_posts=new_posts,
            sent=sent,
            error=str(error),
            error_key=f"{stage}:{type(error).__name__}",
        )
