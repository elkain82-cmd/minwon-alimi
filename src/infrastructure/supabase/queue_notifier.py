from src.domain.notification import Notification
from src.infrastructure.supabase.rest_client import SupabaseRestClient
from src.ports.notifier import NotifierPort

TABLE = "notification_queue"


class SupabaseQueueNotifier(NotifierPort):
    """실제 발송은 폰의 메신저봇R이 큐를 가져가 수행한다. 여기서는 적재만 한다."""

    def __init__(self, rest: SupabaseRestClient) -> None:
        self._rest = rest

    def send(self, notification: Notification) -> None:
        target = notification.target
        # 상태 저장 실패로 다음 실행에서 같은 글을 다시 보내도
        # dedup_key 충돌로 무시되어 중복 발송이 없다
        self._rest.upsert(
            TABLE,
            [
                {
                    "dedup_key": notification.dedup_key,
                    "target_id": target.id,
                    "target_type": target.type,
                    "room": target.options.get("room"),
                    "message": notification.text,
                }
            ],
            on_conflict="dedup_key",
            ignore_duplicates=True,
        )
