from datetime import UTC, datetime

import pytest

from src.domain.errors import ExternalSystemError
from src.domain.notification import Notification
from src.domain.routing_config import Target
from src.infrastructure.supabase.recorded_notifier import RecordedNotifier
from src.infrastructure.supabase.rest_client import SupabaseRestClient

NOW = datetime(2026, 12, 1, 3, 0, tzinfo=UTC)


@pytest.fixture
def rest(mocker):
    return mocker.Mock(spec=SupabaseRestClient)


@pytest.fixture
def deliver(mocker):
    return mocker.Mock()


@pytest.fixture
def notification():
    return Notification(
        target=Target("apt_telegram", "telegram", {"chat_id": -100123}),
        text="[네이버카페] 주차 문의",
        dedup_key="naver_cafe:1:apt_telegram",
        post_identities=(("naver_cafe", "1"),),
    )


def notifier(deliver, rest):
    return RecordedNotifier(deliver, rest, clock=lambda: NOW)


def test_new_notification_is_recorded_delivered_and_marked(deliver, rest, notification):
    rest.insert.return_value = [{"id": 7}]

    notifier(deliver, rest).send(notification)

    row = rest.insert.call_args.args[1][0]
    assert row["dedup_key"] == "naver_cafe:1:apt_telegram"
    assert row["target_id"] == "apt_telegram"
    assert row["target_type"] == "telegram"
    assert row["room"] is None
    # 공기계 봇은 PENDING만 가져가므로 직접 발송하는 행은 처음부터 PROCESSING으로 둔다
    assert row["status"] == "PROCESSING"
    assert rest.insert.call_args.kwargs == {"on_conflict": "dedup_key"}
    deliver.assert_called_once_with(notification)
    filters, values = rest.update.call_args.args[1:]
    assert filters == {"dedup_key": "eq.naver_cafe:1:apt_telegram"}
    assert values["status"] == "SENT"
    assert values["sent_at"] == NOW.isoformat()


def test_already_sent_is_skipped(deliver, rest, notification):
    rest.insert.return_value = []
    rest.select.return_value = [{"status": "SENT"}]

    notifier(deliver, rest).send(notification)

    deliver.assert_not_called()
    rest.update.assert_not_called()


def test_previously_failed_is_retried(deliver, rest, notification):
    rest.insert.return_value = []
    rest.select.return_value = [{"status": "FAILED"}]

    notifier(deliver, rest).send(notification)

    deliver.assert_called_once()
    assert rest.update.call_args.args[2]["status"] == "SENT"


def test_delivery_failure_is_recorded_and_raised(deliver, rest, notification):
    rest.insert.return_value = [{"id": 7}]
    deliver.side_effect = ExternalSystemError("telegram down")

    with pytest.raises(ExternalSystemError):
        notifier(deliver, rest).send(notification)

    values = rest.update.call_args.args[2]
    assert values["status"] == "FAILED"
    assert "telegram down" in values["last_error"]


def test_long_error_is_trimmed(deliver, rest, notification):
    rest.insert.return_value = [{"id": 7}]
    deliver.side_effect = ExternalSystemError("x" * 2000)

    with pytest.raises(ExternalSystemError):
        notifier(deliver, rest).send(notification)

    assert len(rest.update.call_args.args[2]["last_error"]) == 500


def test_queue_failure_stops_before_delivery(deliver, rest, notification):
    # 기록을 남기지 못한 채 보내면 다음 실행에서 중복 발송을 막을 수 없다
    rest.insert.side_effect = ExternalSystemError("supabase down")

    with pytest.raises(ExternalSystemError):
        notifier(deliver, rest).send(notification)

    deliver.assert_not_called()
