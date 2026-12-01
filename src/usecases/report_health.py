import logging
from dataclasses import dataclass
from datetime import datetime, timedelta

from src.domain.alerting import (
    DEFAULT_HEARTBEAT_TIMEOUT,
    DEFAULT_REMINDER_INTERVAL,
    AlertRecord,
    Problem,
    bot_problems,
    plan_alerts,
)
from src.domain.errors import BusinessError, ExternalSystemError
from src.ports.alert import AdminAlertPort
from src.ports.alert_log import AlertLogRepository
from src.ports.queue_health import QueueHealthPort
from src.usecases.collect_and_dispatch import RunReport, SourceStatus

logger = logging.getLogger(__name__)

BOT_SCOPE = "bot"
DEFAULT_BACKLOG_AGE = timedelta(minutes=30)
_HANDLED_ERRORS = (ExternalSystemError, BusinessError)
_STAGE_LABELS = {"collect": "수집", "send": "발송", "state": "상태 저장"}


@dataclass(frozen=True, slots=True)
class HealthReport:
    problems: tuple[str, ...]
    sent: int
    # 알림을 보내지 못했거나 기록하지 못함. 마지막 안전망인 Actions 실패 메일로 넘긴다
    delivery_failed: bool


class ReportHealth:
    """수집 결과와 봇 상태를 모아 관리자 알림 정책을 적용하고 발송한다."""

    def __init__(
        self,
        alert_log: AlertLogRepository,
        sender: AdminAlertPort,
        queue_health: QueueHealthPort | None = None,
        *,
        interval: timedelta = DEFAULT_REMINDER_INTERVAL,
        heartbeat_timeout: timedelta = DEFAULT_HEARTBEAT_TIMEOUT,
        backlog_age: timedelta = DEFAULT_BACKLOG_AGE,
    ) -> None:
        self._log = alert_log
        self._sender = sender
        self._queue_health = queue_health
        self._interval = interval
        self._heartbeat_timeout = heartbeat_timeout
        self._backlog_age = backlog_age

    def execute(self, report: RunReport, now: datetime) -> HealthReport:
        if now.tzinfo is None:
            raise ValueError("now must be timezone-aware")
        problems, checked = self._source_problems(report)
        bot = self._bot_problems(now)
        if bot is not None:
            problems += bot
            checked.add(BOT_SCOPE)
        keys = tuple(dict.fromkeys(p.key for p in problems))

        try:
            open_records = self._log.open_alerts()
        except _HANDLED_ERRORS as error:
            logger.error("alert log unavailable: %s", type(error).__name__)
            return HealthReport(keys, 0, delivery_failed=bool(problems))

        plan = plan_alerts(problems, checked, open_records, now, interval=self._interval)
        to_save: list[AlertRecord] = list(plan.silent_updates)
        sent = 0
        delivery_failed = False
        for message in plan.messages:
            try:
                self._sender.alert(message.text, key=message.key)
            except _HANDLED_ERRORS as error:
                logger.warning("admin alert %s failed: %s", message.key, type(error).__name__)
                delivery_failed = True
                continue
            to_save.append(message.record)
            sent += 1

        if to_save:
            try:
                self._log.save(to_save)
            except _HANDLED_ERRORS as error:
                # 기록이 없으면 다음 실행에서 같은 알림을 다시 보내게 된다
                logger.error("alert log save failed: %s", type(error).__name__)
                delivery_failed = True
        return HealthReport(keys, sent, delivery_failed)

    @staticmethod
    def _source_problems(report: RunReport) -> tuple[list[Problem], set[str]]:
        problems: list[Problem] = []
        checked: set[str] = set()
        for result in report.sources:
            if result.status is SourceStatus.FAILED:
                key = result.error_key or "unknown:Error"
                stage = _STAGE_LABELS.get(key.split(":", 1)[0], key)
                problems.append(
                    Problem(
                        f"{result.source}/{key}", f"{result.source} {stage} 실패: {result.error}"
                    )
                )
            else:
                checked.add(result.source)
            problems += [
                Problem(f"{result.source}/warn:{w.code}", w.message) for w in result.warnings
            ]
        return problems, checked

    def _bot_problems(self, now: datetime) -> list[Problem] | None:
        if self._queue_health is None:
            return None
        try:
            heartbeat = self._queue_health.last_heartbeat()
            pending = self._queue_health.stale_pending_count(now - self._backlog_age)
        except _HANDLED_ERRORS as error:
            logger.warning("bot health check failed: %s", type(error).__name__)
            return None
        return bot_problems(heartbeat, pending, now, heartbeat_timeout=self._heartbeat_timeout)
