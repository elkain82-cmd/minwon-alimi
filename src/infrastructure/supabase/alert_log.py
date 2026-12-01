from collections.abc import Sequence
from datetime import datetime

from src.domain.alerting import AlertRecord
from src.infrastructure.supabase.rest_client import SupabaseRestClient
from src.ports.alert_log import AlertLogRepository

TABLE = "error_alert_log"


def _parse(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value) if value else None


class SupabaseAlertLogRepository(AlertLogRepository):
    def __init__(self, rest: SupabaseRestClient) -> None:
        self._rest = rest

    def open_alerts(self) -> list[AlertRecord]:
        rows = self._rest.select(
            TABLE,
            {
                "resolved_at": "is.null",
                "select": "alert_key,last_alerted_at,occurrences,resolved_at",
            },
        )
        return [
            AlertRecord(
                key=row["alert_key"],
                last_alerted_at=datetime.fromisoformat(row["last_alerted_at"]),
                occurrences=row["occurrences"],
                resolved_at=_parse(row["resolved_at"]),
            )
            for row in rows
        ]

    def save(self, records: Sequence[AlertRecord]) -> None:
        if not records:
            return
        self._rest.upsert(
            TABLE,
            [
                {
                    "alert_key": r.key,
                    "last_alerted_at": r.last_alerted_at.isoformat(),
                    "occurrences": r.occurrences,
                    "resolved_at": r.resolved_at.isoformat() if r.resolved_at else None,
                }
                for r in records
            ],
            on_conflict="alert_key",
        )
