from collections.abc import Callable
from datetime import UTC, datetime

from src.domain.errors import ExternalSystemError
from src.domain.notification import Notification
from src.infrastructure.supabase.rest_client import SupabaseRestClient
from src.ports.notifier import NotifierPort

QUEUE_TABLE = "notification_queue"
ERROR_LIMIT = 500

Delivery = Callable[[Notification], None]


class RecordedNotifier(NotifierPort):
    """외부 API로 바로 보내는 발송기(카카오 나에게 보내기, 텔레그램).

    이런 API는 같은 메시지를 다시 보내면 그대로 두 번 도착한다. 이전 실행이 발송 후
    상태 저장 전에 실패하면 같은 글을 다시 보내게 되므로, 큐 테이블의 dedup_key로
    이미 보낸 알림인지 확인한다.
    """

    def __init__(
        self,
        deliver: Delivery,
        rest: SupabaseRestClient,
        *,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._deliver = deliver
        self._rest = rest
        self._clock = clock

    def send(self, notification: Notification) -> None:
        key_filter = {"dedup_key": f"eq.{notification.dedup_key}"}
        inserted = self._rest.insert(
            QUEUE_TABLE,
            [
                {
                    "dedup_key": notification.dedup_key,
                    "target_id": notification.target.id,
                    "target_type": notification.target.type,
                    "room": None,
                    "message": notification.text,
                    # 공기계 봇은 PENDING만 가져가므로 처음부터 PROCESSING으로 둔다
                    "status": "PROCESSING",
                }
            ],
            on_conflict="dedup_key",
        )
        if not inserted:
            existing = self._rest.select(QUEUE_TABLE, {**key_filter, "select": "status"})
            if existing and existing[0]["status"] == "SENT":
                return
        try:
            self._deliver(notification)
        except ExternalSystemError as error:
            self._rest.update(
                QUEUE_TABLE,
                key_filter,
                {"status": "FAILED", "last_error": str(error)[:ERROR_LIMIT]},
            )
            raise
        self._rest.update(
            QUEUE_TABLE,
            key_filter,
            {"status": "SENT", "sent_at": self._clock().isoformat(), "last_error": None},
        )
