from datetime import UTC, datetime, timedelta

import pytest

from src.domain.alerting import AlertRecord, CollectorWarning
from src.domain.errors import BusinessError, ExternalSystemError
from src.ports.alert import AdminAlertPort
from src.ports.alert_log import AlertLogRepository
from src.ports.queue_health import QueueHealthPort
from src.usecases.collect_and_dispatch import RunReport, SourceResult, SourceStatus
from src.usecases.report_health import ReportHealth

NOW = datetime(2026, 12, 1, 3, 0, tzinfo=UTC)
OK_NAVER = SourceResult("naver_cafe", SourceStatus.OK)
FAILED_APARTNER = SourceResult(
    "apartner",
    SourceStatus.FAILED,
    error="apartner login failed (result='failure')",
    error_key="collect:ExternalSystemError",
)
APARTNER_KEY = "apartner/collect:ExternalSystemError"


@pytest.fixture
def log(mocker):
    repo = mocker.Mock(spec=AlertLogRepository)
    repo.open_alerts.return_value = []
    return repo


@pytest.fixture
def sender(mocker):
    return mocker.Mock(spec=AdminAlertPort)


@pytest.fixture
def health(mocker):
    port = mocker.Mock(spec=QueueHealthPort)
    port.last_heartbeat.return_value = None
    port.stale_pending_count.return_value = 0
    return port


def run(log, sender, health, *sources):
    return ReportHealth(log, sender, health).execute(RunReport(tuple(sources)), NOW)


def saved_records(log):
    return [r for c in log.save.call_args_list for r in c.args[0]]


class TestSourceFailures:
    def test_first_failure_is_sent_and_recorded(self, log, sender, health):
        result = run(log, sender, health, OK_NAVER, FAILED_APARTNER)

        sender.alert.assert_called_once()
        text = sender.alert.call_args.args[0]
        assert "apartner 수집 실패" in text
        assert "login failed" in text
        assert sender.alert.call_args.kwargs["key"] == APARTNER_KEY
        assert saved_records(log) == [AlertRecord(APARTNER_KEY, NOW, 1)]
        assert result.sent == 1
        assert result.problems == (APARTNER_KEY,)
        assert not result.delivery_failed

    def test_repeat_within_window_only_counts(self, log, sender, health):
        log.open_alerts.return_value = [AlertRecord(APARTNER_KEY, NOW - timedelta(hours=1), 3)]

        run(log, sender, health, FAILED_APARTNER)

        sender.alert.assert_not_called()
        assert saved_records(log) == [AlertRecord(APARTNER_KEY, NOW - timedelta(hours=1), 4)]

    def test_recovery_is_sent_once(self, log, sender, health):
        log.open_alerts.return_value = [AlertRecord(APARTNER_KEY, NOW - timedelta(hours=1), 3)]

        run(log, sender, health, SourceResult("apartner", SourceStatus.OK))

        assert "복구" in sender.alert.call_args.args[0]
        assert saved_records(log)[0].resolved_at == NOW

    @pytest.mark.parametrize("status", [SourceStatus.BOOTSTRAPPED, SourceStatus.DEFERRED])
    def test_non_failed_statuses_count_as_healthy(self, log, sender, health, status):
        log.open_alerts.return_value = [AlertRecord(APARTNER_KEY, NOW - timedelta(hours=1), 1)]

        run(log, sender, health, SourceResult("apartner", status))

        assert "복구" in sender.alert.call_args.args[0]

    def test_nothing_to_report_skips_save(self, log, sender, health):
        result = run(log, sender, health, OK_NAVER)

        sender.alert.assert_not_called()
        log.save.assert_not_called()
        assert result.problems == ()


class TestWarnings:
    def test_collector_warning_becomes_problem(self, log, sender, health):
        warned = SourceResult(
            "naver_cafe",
            SourceStatus.OK,
            warnings=(CollectorWarning("cookie_expired", "네이버 쿠키 만료 의심"),),
        )

        result = run(log, sender, health, warned)

        assert sender.alert.call_args.kwargs["key"] == "naver_cafe/warn:cookie_expired"
        assert "쿠키 만료" in sender.alert.call_args.args[0]
        assert result.problems == ("naver_cafe/warn:cookie_expired",)


class TestBotHealth:
    def test_stale_heartbeat_is_alerted(self, log, sender, health):
        health.last_heartbeat.return_value = NOW - timedelta(hours=2)

        run(log, sender, health, OK_NAVER)

        assert sender.alert.call_args.kwargs["key"] == "bot/heartbeat_stale"

    def test_backlog_query_uses_age_threshold(self, log, sender, health):
        health.last_heartbeat.return_value = NOW - timedelta(minutes=1)
        health.stale_pending_count.return_value = 2

        run(log, sender, health, OK_NAVER)

        health.stale_pending_count.assert_called_once_with(NOW - timedelta(minutes=30))
        assert sender.alert.call_args.kwargs["key"] == "bot/queue_backlog"

    def test_health_check_failure_keeps_bot_alerts_open(self, log, sender, health):
        health.last_heartbeat.side_effect = ExternalSystemError("supabase down")
        log.open_alerts.return_value = [
            AlertRecord("bot/heartbeat_stale", NOW - timedelta(hours=1), 2)
        ]

        run(log, sender, health, OK_NAVER)

        # 확인하지 못했으니 복구로 보지 않는다
        sender.alert.assert_not_called()

    def test_health_port_is_optional(self, log, sender):
        result = ReportHealth(log, sender).execute(RunReport((OK_NAVER,)), NOW)

        assert result.problems == ()


class TestDeliveryFailures:
    def test_failed_send_is_not_recorded_so_it_retries(self, log, sender, health):
        sender.alert.side_effect = ExternalSystemError("kakao down")

        result = run(log, sender, health, FAILED_APARTNER)

        assert saved_records(log) == []
        assert result.delivery_failed
        assert result.sent == 0

    def test_one_failed_send_does_not_block_others(self, log, sender, health):
        health.last_heartbeat.return_value = NOW - timedelta(hours=2)
        sender.alert.side_effect = [ExternalSystemError("kakao down"), None]

        result = run(log, sender, health, FAILED_APARTNER)

        assert sender.alert.call_count == 2
        assert len(saved_records(log)) == 1
        assert result.delivery_failed

    def test_unreadable_log_sends_nothing(self, log, sender, health):
        # 기록을 못 읽은 채 보내면 10분마다 같은 알림이 반복된다.
        # 대신 종료 코드로 Actions 실패 메일에 맡긴다
        log.open_alerts.side_effect = ExternalSystemError("supabase down")

        result = run(log, sender, health, FAILED_APARTNER)

        sender.alert.assert_not_called()
        assert result.delivery_failed

    def test_save_failure_is_reported(self, log, sender, health):
        log.save.side_effect = BusinessError("bad row")

        result = run(log, sender, health, FAILED_APARTNER)

        assert result.sent == 1
        assert result.delivery_failed


def test_requires_timezone_aware_now(log, sender):
    with pytest.raises(ValueError):
        ReportHealth(log, sender).execute(RunReport(()), datetime(2026, 12, 1, 12, 0))
