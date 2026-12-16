from datetime import UTC, datetime, time

import pytest

from src.domain.errors import BusinessError, InvalidRoutingConfigError
from src.domain.routing import RoutingRule
from src.domain.routing_config import QuietHours, RoutingConfig, Target


def target(target_id="apt_group", type_="messenger_bot_r", **options):
    if type_ == "messenger_bot_r" and "room" not in options:
        options["room"] = "우리아파트 민원방"
    return Target(id=target_id, type=type_, options=options)


def rule(name="주차", targets=("apt_group",), **overrides):
    fields = {"name": name, "source": "naver_cafe", "keywords": ("주차",), "targets": targets}
    fields.update(overrides)
    return RoutingRule(**fields)


class TestTarget:
    def test_messenger_bot_target_requires_room(self):
        with pytest.raises(InvalidRoutingConfigError):
            Target(id="apt_group", type="messenger_bot_r", options={})

    def test_kakao_memo_target_needs_no_options(self):
        assert Target(id="admin_me", type="kakao_memo", options={}).type == "kakao_memo"

    def test_telegram_target_requires_chat_id(self):
        with pytest.raises(InvalidRoutingConfigError, match="chat_id"):
            Target(id="apt_telegram", type="telegram", options={})

    def test_telegram_target_accepts_numeric_chat_id(self):
        t = Target(id="apt_telegram", type="telegram", options={"chat_id": -1001234567890})

        assert t.options["chat_id"] == -1001234567890

    def test_rejects_unknown_type(self):
        with pytest.raises(InvalidRoutingConfigError):
            Target(id="x", type="slack", options={})

    def test_room_accessor(self):
        assert target().room == "우리아파트 민원방"
        assert Target(id="admin_me", type="kakao_memo", options={}).room is None


class TestRoutingConfig:
    def test_returns_target_objects_for_matching_post(self, make_post):
        config = RoutingConfig(
            targets={"apt_group": target(), "admin_me": target("admin_me", "kakao_memo")},
            rules=(rule(), rule("전체", targets=("admin_me",), source="*", keywords=())),
        )

        result = config.targets_for(make_post(title="주차 문의"))

        assert [t.id for t in result] == ["apt_group", "admin_me"]

    def test_returns_empty_when_no_rule_matches(self, make_post):
        config = RoutingConfig(targets={"apt_group": target()}, rules=(rule(),))

        assert config.targets_for(make_post(title="엘리베이터")) == []

    def test_rejects_rule_referencing_unknown_target(self):
        with pytest.raises(InvalidRoutingConfigError, match="unknown_room"):
            RoutingConfig(targets={"apt_group": target()}, rules=(rule(targets=("unknown_room",)),))

    def test_rejects_duplicate_rule_names(self):
        with pytest.raises(InvalidRoutingConfigError, match="주차"):
            RoutingConfig(targets={"apt_group": target()}, rules=(rule(), rule()))

    def test_rejects_target_key_mismatch(self):
        with pytest.raises(InvalidRoutingConfigError):
            RoutingConfig(targets={"other_key": target("apt_group")}, rules=())

    def test_quiet_hours_are_optional(self):
        assert RoutingConfig(targets={}, rules=()).quiet_hours is None

    def test_error_is_business_error(self):
        assert issubclass(InvalidRoutingConfigError, BusinessError)


class TestQuietHours:
    @pytest.mark.parametrize(
        ("utc_hour", "expected"),
        [
            (13, False),  # 22:00 KST
            (14, True),  # 23:00 KST, 시작 시각 포함
            (17, True),  # 02:00 KST
            (21, True),  # 06:00 KST
            (22, False),  # 07:00 KST, 종료 시각 제외
            (3, False),  # 12:00 KST
        ],
    )
    def test_overnight_range_in_kst(self, utc_hour, expected):
        quiet = QuietHours(start=time(23, 0), end=time(7, 0))
        moment = datetime(2026, 11, 30, utc_hour, 0, tzinfo=UTC)

        assert quiet.contains(moment) is expected

    def test_same_day_range(self):
        quiet = QuietHours(start=time(12, 0), end=time(13, 0))

        assert quiet.contains(datetime(2026, 11, 30, 3, 30, tzinfo=UTC))  # 12:30 KST
        assert not quiet.contains(datetime(2026, 11, 30, 4, 0, tzinfo=UTC))  # 13:00 KST

    def test_rejects_equal_start_and_end(self):
        # 시작=종료는 "항상"인지 "없음"인지 모호하므로 설정 실수로 본다
        with pytest.raises(InvalidRoutingConfigError):
            QuietHours(start=time(7, 0), end=time(7, 0))

    def test_rejects_naive_datetime(self):
        quiet = QuietHours(start=time(23, 0), end=time(7, 0))

        with pytest.raises(ValueError):
            quiet.contains(datetime(2026, 11, 30, 23, 0))
