"""관리자 알림 정책. 같은 장애는 일정 간격으로만 다시 알리고, 복구되면 한 번 알린다."""

from collections.abc import Iterable, Set
from dataclasses import dataclass, replace
from datetime import datetime, timedelta

from src.domain.kst import KST

DEFAULT_REMINDER_INTERVAL = timedelta(hours=12)
DEFAULT_HEARTBEAT_TIMEOUT = timedelta(minutes=30)
HEADER = "[민원알리미]"


def scope_of(key: str) -> str:
    return key.split("/", 1)[0]


@dataclass(frozen=True, slots=True)
class Problem:
    """key는 "{영역}/{세부}" 형식.

    영역(소스 이름, bot)이 정상으로 확인되면 그 영역의 열린 장애를 복구로 본다.
    """

    key: str
    message: str

    def __post_init__(self) -> None:
        scope, sep, detail = self.key.partition("/")
        if not (scope and sep and detail):
            raise ValueError(f"problem key must be 'scope/detail': {self.key!r}")


@dataclass(frozen=True, slots=True)
class CollectorWarning:
    code: str
    message: str


@dataclass(frozen=True, slots=True)
class AlertRecord:
    key: str
    last_alerted_at: datetime
    occurrences: int
    resolved_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class AlertMessage:
    key: str
    text: str
    # 발송에 성공했을 때만 저장해야 실패한 알림이 다음 실행에서 다시 시도된다
    record: AlertRecord


@dataclass(frozen=True, slots=True)
class AlertPlan:
    messages: tuple[AlertMessage, ...]
    silent_updates: tuple[AlertRecord, ...]


def plan_alerts(
    problems: Iterable[Problem],
    checked_scopes: Set[str],
    open_records: Iterable[AlertRecord],
    now: datetime,
    *,
    interval: timedelta = DEFAULT_REMINDER_INTERVAL,
) -> AlertPlan:
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    open_by_key = {r.key: r for r in open_records}
    current = {p.key: p for p in problems}
    messages: list[AlertMessage] = []
    silent: list[AlertRecord] = []

    for key, problem in current.items():
        previous = open_by_key.get(key)
        if previous is None:
            messages.append(
                AlertMessage(
                    key, f"{HEADER} 장애 발생\n{problem.message}", AlertRecord(key, now, 1)
                )
            )
        elif now - previous.last_alerted_at >= interval:
            count = previous.occurrences + 1
            messages.append(
                AlertMessage(
                    key,
                    f"{HEADER} 장애 지속 ({count}회째)\n{problem.message}",
                    AlertRecord(key, now, count),
                )
            )
        else:
            silent.append(replace(previous, occurrences=previous.occurrences + 1))

    for key, previous in open_by_key.items():
        if key in current or scope_of(key) not in checked_scopes:
            continue
        messages.append(
            AlertMessage(
                key,
                f"{HEADER} 복구됨\n{key} (장애 {previous.occurrences}회)",
                replace(previous, resolved_at=now),
            )
        )
    return AlertPlan(tuple(messages), tuple(silent))


def bot_problems(
    last_heartbeat: datetime | None,
    stale_pending: int,
    now: datetime,
    *,
    heartbeat_timeout: timedelta = DEFAULT_HEARTBEAT_TIMEOUT,
) -> list[Problem]:
    # 신호가 한 번도 없으면 봇을 아직 설치하지 않은 것이다. 이때 큐가 쌓이는 것도 정상이다
    if last_heartbeat is None:
        return []
    problems = []
    silence = now - last_heartbeat
    if silence > heartbeat_timeout:
        last_kst = last_heartbeat.astimezone(KST).strftime("%m/%d %H:%M")
        minutes = int(silence.total_seconds() // 60)
        problems.append(
            Problem(
                "bot/heartbeat_stale",
                f"메신저봇 응답 없음: 마지막 신호 {last_kst} ({minutes}분 전)",
            )
        )
    if stale_pending > 0:
        problems.append(
            Problem("bot/queue_backlog", f"오래 발송되지 않은 알림 {stale_pending}건이 큐에 있음")
        )
    return problems
