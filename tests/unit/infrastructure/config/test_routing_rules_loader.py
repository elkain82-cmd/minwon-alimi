import json
from datetime import time
from pathlib import Path

import pytest

from src.domain.errors import InvalidRoutingConfigError, InvalidRoutingRuleError
from src.infrastructure.config.routing_rules_loader import load_routing_config, parse_routing_config

PROJECT_ROOT = Path(__file__).resolve().parents[4]


def valid_config() -> dict:
    return {
        "targets": {
            "apt_group": {"type": "messenger_bot_r", "room": "우리아파트 민원방"},
            "admin_me": {"type": "kakao_memo"},
        },
        "rules": [
            {
                "name": "주차 민원",
                "source": "naver_cafe",
                "match_fields": ["title", "content_summary"],
                "keywords": ["주차", "차량"],
                "exclude_keywords": ["공지"],
                "targets": ["apt_group"],
            },
            {"name": "전체", "source": "*", "keywords": [], "targets": ["admin_me"]},
        ],
        "quiet_hours": {"start": "23:00", "end": "07:00", "mode": "defer"},
    }


def parse(data: dict):
    return parse_routing_config(json.dumps(data, ensure_ascii=False))


class TestParseSuccess:
    def test_builds_domain_config(self):
        config = parse(valid_config())

        assert set(config.targets) == {"apt_group", "admin_me"}
        assert config.targets["apt_group"].room == "우리아파트 민원방"
        assert [r.name for r in config.rules] == ["주차 민원", "전체"]
        assert config.rules[0].keywords == ("주차", "차량")
        assert config.rules[0].match_fields == ("title", "content_summary")

    def test_parses_quiet_hours(self):
        quiet = parse(valid_config()).quiet_hours

        assert quiet.start == time(23, 0)
        assert quiet.end == time(7, 0)

    def test_optional_fields_use_defaults(self):
        data = valid_config()
        del data["quiet_hours"]
        data["rules"] = [{"name": "최소", "source": "apartner", "targets": ["admin_me"]}]

        config = parse(data)

        assert config.quiet_hours is None
        assert config.rules[0].keywords == ()
        assert config.rules[0].match_fields == ("title",)

    @pytest.mark.parametrize("chat_id", [-1001234567890, "-1001234567890", "@apt_notice"])
    def test_accepts_telegram_target(self, chat_id):
        data = valid_config()
        data["targets"]["apt_telegram"] = {"type": "telegram", "chat_id": chat_id}
        data["rules"][0]["targets"] = ["apt_group", "apt_telegram"]

        config = parse(data)

        assert config.targets["apt_telegram"].options["chat_id"] == chat_id

    def test_routes_with_loaded_config(self, make_post):
        config = parse(valid_config())

        targets = config.targets_for(make_post(title="주차 문의"))

        assert [t.id for t in targets] == ["apt_group", "admin_me"]


class TestParseFailure:
    def test_rejects_malformed_json(self):
        with pytest.raises(InvalidRoutingConfigError, match="JSON"):
            parse_routing_config("{ not json")

    def test_rejects_missing_rules(self):
        data = valid_config()
        del data["rules"]

        with pytest.raises(InvalidRoutingConfigError, match="rules"):
            parse(data)

    def test_rejects_typo_in_rule_field(self):
        # "keyword" 같은 오타가 조용히 무시되면 모든 글이 매칭되는 사고로 이어진다
        data = valid_config()
        data["rules"][0]["keyword"] = data["rules"][0].pop("keywords")

        with pytest.raises(InvalidRoutingConfigError, match="keyword"):
            parse(data)

    def test_rejects_unknown_source(self):
        data = valid_config()
        data["rules"][0]["source"] = "daum_cafe"

        with pytest.raises(InvalidRoutingConfigError, match=r"rules/0/source"):
            parse(data)

    def test_rejects_unknown_target_type(self):
        data = valid_config()
        data["targets"]["apt_group"]["type"] = "slack"

        with pytest.raises(InvalidRoutingConfigError, match="apt_group"):
            parse(data)

    def test_rejects_messenger_bot_without_room(self):
        data = valid_config()
        del data["targets"]["apt_group"]["room"]

        with pytest.raises(InvalidRoutingConfigError):
            parse(data)

    def test_rejects_telegram_without_chat_id(self):
        data = valid_config()
        data["targets"]["apt_telegram"] = {"type": "telegram"}

        with pytest.raises(InvalidRoutingConfigError, match="apt_telegram"):
            parse(data)

    @pytest.mark.parametrize("chat_id", ["", "우리방", "-100abc", 1.5])
    def test_rejects_malformed_telegram_chat_id(self, chat_id):
        # 방 이름을 넣는 실수가 흔하다. 실행 중 400으로 발송이 막히기 전에 설정 단계에서 거른다
        data = valid_config()
        data["targets"]["apt_telegram"] = {"type": "telegram", "chat_id": chat_id}

        with pytest.raises(InvalidRoutingConfigError, match="apt_telegram"):
            parse(data)

    def test_rejects_invalid_time_format(self):
        data = valid_config()
        data["quiet_hours"]["start"] = "25:00"

        with pytest.raises(InvalidRoutingConfigError, match="quiet_hours"):
            parse(data)

    def test_rejects_rule_with_unknown_target(self):
        data = valid_config()
        data["rules"][0]["targets"] = ["ghost"]

        with pytest.raises(InvalidRoutingConfigError, match="ghost"):
            parse(data)

    def test_rejects_blank_keyword_at_schema_level(self):
        data = valid_config()
        data["rules"][0]["keywords"] = ["주차", "   "]

        with pytest.raises(InvalidRoutingConfigError, match=r"rules/0/keywords/1"):
            parse(data)

    def test_rejects_duplicate_rule_names(self):
        # 스키마로는 배열 원소 간 이름 중복을 표현할 수 없어 도메인 검증에 맡긴다
        data = valid_config()
        data["rules"][1]["name"] = "주차 민원"

        with pytest.raises(InvalidRoutingConfigError, match="주차 민원"):
            parse(data)

    def test_wraps_domain_rule_error_as_config_error(self, mocker):
        mocker.patch(
            "src.infrastructure.config.routing_rules_loader.RoutingRule",
            side_effect=InvalidRoutingRuleError("[주차 민원] boom"),
        )

        with pytest.raises(InvalidRoutingConfigError, match="주차 민원") as caught:
            parse(valid_config())

        assert isinstance(caught.value.__cause__, InvalidRoutingRuleError)


class TestLoadFromFile:
    def test_loads_utf8_file(self, tmp_path):
        path = tmp_path / "routing_rules.json"
        path.write_text(json.dumps(valid_config(), ensure_ascii=False), encoding="utf-8")

        assert load_routing_config(path).targets["apt_group"].room == "우리아파트 민원방"

    def test_missing_file_is_config_error(self, tmp_path):
        with pytest.raises(InvalidRoutingConfigError, match="not found"):
            load_routing_config(tmp_path / "missing.json")

    def test_committed_example_file_is_valid(self):
        # 예시 파일이 스키마와 어긋나면 새로 설정하는 사람이 처음부터 실패한다
        config = load_routing_config(PROJECT_ROOT / "config" / "routing_rules.example.json")

        assert config.rules
