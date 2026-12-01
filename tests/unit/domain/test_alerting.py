from datetime import UTC, datetime, timedelta

import pytest

from src.domain.alerting import (
    AlertRecord,
    Problem,
    bot_problems,
    plan_alerts,
    scope_of,
)

NOW = datetime(2026, 12, 1, 3, 0, tzinfo=UTC)
APARTNER_DOWN = Problem("apartner/collect:ExternalSystemError", "apartner 수집 실패: 401")


def record(key=APARTNER_DOWN.key, ago=timedelta(hours=1), occurrences=1):
    return AlertRecord(key=key, last_alerted_at=NOW - ago, occurrences=occurrences)


class TestScope:
    def test_scope_is_prefix_before_slash(self):
        assert scope_of("apartner/collect:ExternalSystemError") == "apartner"
        assert scope_of("bot/heartbeat_stale") == "bot"

    def test_problem_key_must_have_scope(self):
        with pytest.raises(ValueError):
            Problem("no-scope", "x")


class TestNewProblem:
    def test_first_occurrence_is_alerted(self):
        plan = plan_alerts([APARTNER_DOWN], checked_scopes={"apartner"}, open_records=[], now=NOW)

        assert len(plan.messages) == 1
        message = plan.messages[0]
        assert message.key == APARTNER_DOWN.key
        assert "장애" in message.text
        assert "apartner 수집 실패: 401" in message.text
        assert message.record == AlertRecord(APARTNER_DOWN.key, NOW, 1, None)
        assert plan.silent_updates == ()

    def test_duplicate_problems_in_one_run_alert_once(self):
        plan = plan_alerts([APARTNER_DOWN, APARTNER_DOWN], {"apartner"}, [], NOW)

        assert len(plan.messages) == 1


class TestSuppression:
    def test_repeat_within_window_is_silent_but_counted(self):
        plan = plan_alerts([APARTNER_DOWN], {"apartner"}, [record(ago=timedelta(hours=5))], NOW)

        assert plan.messages == ()
        assert plan.silent_updates == (
            AlertRecord(APARTNER_DOWN.key, NOW - timedelta(hours=5), 2, None),
        )

    def test_reminder_after_window(self):
        plan = plan_alerts(
            [APARTNER_DOWN], {"apartner"}, [record(ago=timedelta(hours=6), occurrences=36)], NOW
        )

        assert len(plan.messages) == 1
        assert "37" in plan.messages[0].text
        assert plan.messages[0].record == AlertRecord(APARTNER_DOWN.key, NOW, 37, None)

    def test_custom_interval(self):
        plan = plan_alerts(
            [APARTNER_DOWN],
            {"apartner"},
            [record(ago=timedelta(minutes=30))],
            NOW,
            interval=timedelta(minutes=20),
        )

        assert len(plan.messages) == 1


class TestRecovery:
    def test_open_alert_without_problem_in_checked_scope_recovers_once(self):
        plan = plan_alerts([], {"apartner"}, [record(occurrences=4)], NOW)

        assert len(plan.messages) == 1
        assert "복구" in plan.messages[0].text
        assert "4" in plan.messages[0].text
        assert plan.messages[0].record.resolved_at == NOW

    def test_unchecked_scope_does_not_recover(self):
        # 이번 실행에서 확인하지 못한 영역(소스 실패, 점검 실패)은 복구로 판단할 수 없다
        plan = plan_alerts([], {"naver_cafe"}, [record()], NOW)

        assert plan.messages == ()
        assert plan.silent_updates == ()

    def test_different_error_in_same_scope_recovers_old_key(self):
        other = Problem("apartner/collect:BusinessError", "apartner 파싱 실패")

        plan = plan_alerts([other], {"apartner"}, [record()], NOW)

        texts = [m.text for m in plan.messages]
        assert len(texts) == 2
        assert any("복구" in t for t in texts)
        assert any("파싱 실패" in t for t in texts)

    def test_failed_source_scope_is_not_checked_so_old_key_stays_open(self):
        plan = plan_alerts([APARTNER_DOWN], set(), [record()], NOW)

        assert plan.messages == ()
        assert len(plan.silent_updates) == 1


def test_requires_timezone_aware_now():
    with pytest.raises(ValueError):
        plan_alerts([], set(), [], datetime(2026, 12, 1, 12, 0))


class TestBotProblems:
    def test_no_heartbeat_ever_means_bot_not_installed(self):
        assert bot_problems(last_heartbeat=None, stale_pending=50, now=NOW) == []

    def test_recent_heartbeat_and_empty_queue_is_healthy(self):
        assert bot_problems(NOW - timedelta(minutes=29), 0, NOW) == []

    def test_stale_heartbeat(self):
        problems = bot_problems(NOW - timedelta(minutes=45), 0, NOW)

        assert [p.key for p in problems] == ["bot/heartbeat_stale"]
        assert "45분" in problems[0].message
        assert "11:15" in problems[0].message

    def test_backlog(self):
        problems = bot_problems(NOW - timedelta(minutes=1), 3, NOW)

        assert [p.key for p in problems] == ["bot/queue_backlog"]
        assert "3건" in problems[0].message

    def test_custom_heartbeat_timeout(self):
        problems = bot_problems(
            NOW - timedelta(minutes=11), 0, NOW, heartbeat_timeout=timedelta(minutes=10)
        )

        assert [p.key for p in problems] == ["bot/heartbeat_stale"]
