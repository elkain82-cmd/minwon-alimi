from datetime import datetime

from src.infrastructure.supabase.rest_client import SupabaseRestClient
from src.ports.queue_health import QueueHealthPort

# 정확한 개수보다 "쌓였는지"가 중요하므로 조회량을 제한한다
BACKLOG_SCAN_LIMIT = 100


class SupabaseQueueHealth(QueueHealthPort):
    def __init__(self, rest: SupabaseRestClient) -> None:
        self._rest = rest

    def last_heartbeat(self) -> datetime | None:
        rows = self._rest.select(
            "bot_heartbeat",
            {"select": "last_seen_at", "order": "last_seen_at.desc", "limit": "1"},
        )
        return datetime.fromisoformat(rows[0]["last_seen_at"]) if rows else None

    def stale_pending_count(self, older_than: datetime) -> int:
        rows = self._rest.select(
            "notification_queue",
            {
                "select": "id",
                "status": "eq.PENDING",
                "target_type": "eq.messenger_bot_r",
                "created_at": f"lt.{older_than.isoformat()}",
                "limit": str(BACKLOG_SCAN_LIMIT),
            },
        )
        return len(rows)
