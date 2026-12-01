from datetime import UTC, datetime, time

import pytest

from src.domain.alerting import CollectorWarning
from src.domain.errors import BusinessError, ExternalSystemError, InvalidRoutingConfigError
from src.domain.routing import RoutingRule
from src.domain.routing_config import QuietHours, RoutingConfig, Target
from src.ports.collector import CollectorPort
from src.ports.notifier import NotifierPort
from src.ports.state_repo import StateRepository
from src.usecases.collect_and_dispatch import CollectAndDispatch, SourceStatus

NOON_KST = datetime(2026, 11, 30, 3, 0, tzinfo=UTC)
MIDNIGHT_KST = datetime(2026, 11, 30, 15, 0, tzinfo=UTC)


def make_config(quiet_hours=None, rules=None) -> RoutingConfig:
    return RoutingConfig(
        targets={"apt_group": Target("apt_group", "messenger_bot_r", {"room": "민원방"})},
        rules=rules
        if rules is not None
        else (RoutingRule(name="전체", source="*", targets=("apt_group",)),),
        quiet_hours=quiet_hours,
    )


def make_collector(mocker, source, posts=None, error=None):
    collector = mocker.Mock(spec=CollectorPort)
    collector.source = source
    collector.warnings.return_value = []
    if error:
        collector.fetch_recent_posts.side_effect = error
    else:
        collector.fetch_recent_posts.return_value = posts or []
    return collector


@pytest.fixture
def state(mocker):
    repo = mocker.Mock(spec=StateRepository)
    repo.get_seen_ids.return_value = []
    return repo


@pytest.fixture
def notifier(mocker):
    return mocker.Mock(spec=NotifierPort)


def build(collectors, state, notifier, config=None, **kwargs):
    return CollectAndDispatch(
        collectors=collectors,
        state_repo=state,
        notifiers={"messenger_bot_r": notifier},
        config=config or make_config(),
        **kwargs,
    )


class TestBootstrap:
    def test_first_run_saves_baseline_without_sending(self, mocker, make_post, state, notifier):
        state.get_seen_ids.return_value = None
        posts = [make_post(post_id="2"), make_post(post_id="1")]
        use_case = build([make_collector(mocker, "naver_cafe", posts)], state, notifier)

        report = use_case.execute(NOON_KST)

        notifier.send.assert_not_called()
        state.save_seen_ids.assert_called_once()
        assert set(state.save_seen_ids.call_args.args[1]) == {"1", "2"}
        assert report.sources[0].status is SourceStatus.BOOTSTRAPPED

    def test_collector_is_told_source_is_uninitialized(self, mocker, state, notifier):
        state.get_seen_ids.return_value = None
        collector = make_collector(mocker, "apartner")

        build([collector], state, notifier).execute(NOON_KST)

        collector.fetch_recent_posts.assert_called_once_with(None)


class TestKnownIds:
    def test_collector_receives_seen_ids_so_it_can_skip_details(self, mocker, state, notifier):
        state.get_seen_ids.return_value = ["2", "1"]
        collector = make_collector(mocker, "apartner")

        build([collector], state, notifier).execute(NOON_KST)

        collector.fetch_recent_posts.assert_called_once_with(frozenset({"1", "2"}))

    def test_state_read_failure_skips_fetch(self, mocker, state, notifier):
        state.get_seen_ids.side_effect = ExternalSystemError("supabase down")
        collector = make_collector(mocker, "apartner")

        report = build([collector], state, notifier).execute(NOON_KST)

        collector.fetch_recent_posts.assert_not_called()
        assert report.sources[0].status is SourceStatus.FAILED


class TestDispatch:
    def test_sends_only_unseen_posts_and_saves_state(self, mocker, make_post, state, notifier):
        state.get_seen_ids.return_value = ["1"]
        posts = [make_post(post_id="2"), make_post(post_id="1")]
        use_case = build([make_collector(mocker, "naver_cafe", posts)], state, notifier)

        report = use_case.execute(NOON_KST)

        assert notifier.send.call_count == 1
        sent = notifier.send.call_args.args[0]
        assert sent.dedup_key == "naver_cafe:2:apt_group"
        state.save_seen_ids.assert_called_once()
        assert state.save_seen_ids.call_args.args[1][0] == "2"
        result = report.sources[0]
        assert (result.status, result.new_posts, result.sent) == (SourceStatus.OK, 1, 1)

    def test_no_new_posts_skips_send_and_state_write(self, mocker, make_post, state, notifier):
        state.get_seen_ids.return_value = ["1"]
        use_case = build(
            [make_collector(mocker, "naver_cafe", [make_post(post_id="1")])], state, notifier
        )

        report = use_case.execute(NOON_KST)

        notifier.send.assert_not_called()
        state.save_seen_ids.assert_not_called()
        assert report.sources[0].new_posts == 0

    def test_unrouted_new_posts_are_marked_seen(self, mocker, make_post, state, notifier):
        config = make_config(
            rules=(
                RoutingRule(name="주차", source="*", keywords=("주차",), targets=("apt_group",)),
            )
        )
        use_case = build(
            [make_collector(mocker, "naver_cafe", [make_post(post_id="5", title="엘리베이터")])],
            state,
            notifier,
            config=config,
        )

        use_case.execute(NOON_KST)

        notifier.send.assert_not_called()
        assert state.save_seen_ids.call_args.args[1] == ["5"]

    def test_keeps_previous_seen_ids_and_caps_size(self, mocker, make_post, state, notifier):
        state.get_seen_ids.return_value = [str(i) for i in range(100, 0, -1)]
        use_case = build(
            [make_collector(mocker, "naver_cafe", [make_post(post_id="101")])],
            state,
            notifier,
            seen_ids_limit=50,
        )

        use_case.execute(NOON_KST)

        saved = state.save_seen_ids.call_args.args[1]
        assert saved[0] == "101"
        assert saved[1] == "100"
        assert len(saved) == 50


class TestFailureIsolation:
    @pytest.mark.parametrize(
        "error", [ExternalSystemError("401 unauthorized"), BusinessError("parse failed")]
    )
    def test_collector_failure_is_reported_and_others_continue(
        self, mocker, make_post, state, notifier, error
    ):
        broken = make_collector(mocker, "naver_cafe", error=error)
        healthy = make_collector(mocker, "apartner", [make_post(source="apartner", post_id="9")])
        use_case = build([broken, healthy], state, notifier)

        report = use_case.execute(NOON_KST)

        statuses = {r.source: r.status for r in report.sources}
        assert statuses == {"naver_cafe": SourceStatus.FAILED, "apartner": SourceStatus.OK}
        failed = report.sources[0]
        assert failed.error_key == f"collect:{type(error).__name__}"
        assert failed.error == str(error)
        assert report.sources[1].error_key is None
        assert notifier.send.call_count == 1
        assert report.has_failures

    def test_send_failure_keeps_posts_unseen_for_retry(self, mocker, make_post, state, notifier):
        notifier.send.side_effect = ExternalSystemError("supabase down")
        use_case = build(
            [make_collector(mocker, "naver_cafe", [make_post(post_id="3")])], state, notifier
        )

        report = use_case.execute(NOON_KST)

        state.save_seen_ids.assert_not_called()
        assert report.sources[0].status is SourceStatus.FAILED
        assert report.sources[0].error_key == "send:ExternalSystemError"

    def test_state_save_failure_is_reported(self, mocker, make_post, state, notifier):
        state.save_seen_ids.side_effect = ExternalSystemError("supabase down")
        use_case = build(
            [make_collector(mocker, "naver_cafe", [make_post(post_id="3")])], state, notifier
        )

        report = use_case.execute(NOON_KST)

        assert report.sources[0].error_key == "state:ExternalSystemError"
        assert report.sources[0].sent == 1

    def test_unexpected_error_is_not_swallowed(self, mocker, state, notifier):
        # 코드 버그(TypeError 등)를 장애 알림으로 덮으면 원인 파악이 늦어진다
        broken = make_collector(mocker, "naver_cafe", error=TypeError("bug"))
        use_case = build([broken], state, notifier)

        with pytest.raises(TypeError):
            use_case.execute(NOON_KST)


class TestQuietHours:
    def test_defers_sending_during_quiet_hours(self, mocker, make_post, state, notifier):
        config = make_config(quiet_hours=QuietHours(start=time(23, 0), end=time(7, 0)))
        use_case = build(
            [make_collector(mocker, "naver_cafe", [make_post(post_id="3")])],
            state,
            notifier,
            config=config,
        )

        report = use_case.execute(MIDNIGHT_KST)

        notifier.send.assert_not_called()
        state.save_seen_ids.assert_not_called()
        assert report.sources[0].status is SourceStatus.DEFERRED

    def test_sends_outside_quiet_hours(self, mocker, make_post, state, notifier):
        config = make_config(quiet_hours=QuietHours(start=time(23, 0), end=time(7, 0)))
        use_case = build(
            [make_collector(mocker, "naver_cafe", [make_post(post_id="3")])],
            state,
            notifier,
            config=config,
        )

        use_case.execute(NOON_KST)

        assert notifier.send.call_count == 1


class TestConstruction:
    def test_rejects_config_target_without_notifier(self, state):
        with pytest.raises(InvalidRoutingConfigError, match="messenger_bot_r"):
            CollectAndDispatch(collectors=[], state_repo=state, notifiers={}, config=make_config())


class TestWarnings:
    def test_collector_warnings_are_attached_to_result(self, mocker, make_post, state, notifier):
        warning = CollectorWarning("cookie_expired", "쿠키 만료 의심")
        collector = make_collector(mocker, "naver_cafe", [make_post(post_id="3")])
        collector.warnings.return_value = [warning]

        report = build([collector], state, notifier).execute(NOON_KST)

        assert report.sources[0].warnings == (warning,)
        assert report.sources[0].status is SourceStatus.OK

    def test_no_warnings_when_fetch_failed(self, mocker, state, notifier):
        collector = make_collector(mocker, "naver_cafe", error=ExternalSystemError("down"))

        report = build([collector], state, notifier).execute(NOON_KST)

        assert report.sources[0].warnings == ()

    def test_requires_timezone_aware_now(self, state, notifier):
        with pytest.raises(ValueError):
            build([], state, notifier).execute(datetime(2026, 11, 30, 12, 0))
