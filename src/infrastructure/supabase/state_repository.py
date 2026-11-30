from datetime import UTC, datetime

from src.infrastructure.supabase.rest_client import SupabaseRestClient
from src.ports.state_repo import StateRepository

TABLE = "collector_state"


class SupabaseStateRepository(StateRepository):
    def __init__(self, rest: SupabaseRestClient) -> None:
        self._rest = rest

    def get_seen_ids(self, source: str) -> list[str] | None:
        rows = self._rest.select(TABLE, {"source": f"eq.{source}", "select": "seen_ids"})
        # 행이 없으면 한 번도 초기화되지 않은 소스다. UseCase가 이를 보고 부트스트랩한다
        if not rows:
            return None
        return list(rows[0]["seen_ids"])

    def save_seen_ids(self, source: str, ids: list[str]) -> None:
        self._rest.upsert(
            TABLE,
            [
                {
                    "source": source,
                    "seen_ids": list(ids),
                    "updated_at": datetime.now(UTC).isoformat(),
                }
            ],
            on_conflict="source",
        )
