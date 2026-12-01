from datetime import UTC, datetime

import pytest

from src.domain.alerting import AlertRecord
from src.infrastructure.supabase.alert_log import SupabaseAlertLogRepository
from src.infrastructure.supabase.queue_health import SupabaseQueueHealth
from src.infrastructure.supabase.rest_client import SupabaseRestClient

NOW = datetime(2026, 12, 1, 3, 0, tzinfo=UTC)


@pytest.fixture
def rest(mocker):
    return mocker.Mock(spec=SupabaseRestClient)


class TestAlertLog:
    def test_reads_only_unresolved_alerts(self, rest):
        rest.select.return_value = [
            {
                "alert_key": "apartner/collect:ExternalSystemError",
                "last_alerted_at": "2026-12-01T03:00:00+00:00",
                "occurrences": 3,
                "resolved_at": None,
            }
        ]

        records = SupabaseAlertLogRepository(rest).open_alerts()

        assert records == [AlertRecord("apartner/collect:ExternalSystemError", NOW, 3, None)]
        params = rest.select.call_args.args[1]
        assert params["resolved_at"] == "is.null"

    def test_saves_records_by_key(self, rest):
        SupabaseAlertLogRepository(rest).save([AlertRecord("bot/heartbeat_stale", NOW, 2, NOW)])

        table, rows = rest.upsert.call_args.args
        assert table == "error_alert_log"
        assert rows == [
            {
                "alert_key": "bot/heartbeat_stale",
                "last_alerted_at": NOW.isoformat(),
                "occurrences": 2,
                "resolved_at": NOW.isoformat(),
            }
        ]
        assert rest.upsert.call_args.kwargs == {"on_conflict": "alert_key"}

    def test_empty_save_does_nothing(self, rest):
        SupabaseAlertLogRepository(rest).save([])

        rest.upsert.assert_not_called()


class TestQueueHealth:
    def test_last_heartbeat_is_newest_device(self, rest):
        rest.select.return_value = [{"last_seen_at": "2026-12-01T03:00:00+00:00"}]

        assert SupabaseQueueHealth(rest).last_heartbeat() == NOW
        params = rest.select.call_args.args[1]
        assert params["order"] == "last_seen_at.desc"
        assert params["limit"] == "1"

    def test_no_heartbeat_returns_none(self, rest):
        rest.select.return_value = []

        assert SupabaseQueueHealth(rest).last_heartbeat() is None

    def test_counts_old_pending_bot_rows(self, rest):
        rest.select.return_value = [{"id": 1}, {"id": 2}]

        assert SupabaseQueueHealth(rest).stale_pending_count(NOW) == 2
        table, params = rest.select.call_args.args
        assert table == "notification_queue"
        assert params["status"] == "eq.PENDING"
        assert params["target_type"] == "eq.messenger_bot_r"
        assert params["created_at"] == f"lt.{NOW.isoformat()}"
