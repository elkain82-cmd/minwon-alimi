import json
from contextlib import ExitStack
from pathlib import Path

import pytest

from src.domain.errors import BusinessError, ExternalSystemError
from src.entrypoints.run import build_collectors, main
from src.infrastructure.collectors.sample_collector import load_sample_collectors

ROOT = Path(__file__).resolve().parents[3]
SAMPLE = ROOT / "tests" / "fixtures" / "sample_posts.json"
EXAMPLE_CONFIG = ROOT / "config" / "routing_rules.example.json"
QUEUE_ONLY_CONFIG = ROOT / "tests" / "fixtures" / "routing_rules.queue_only.json"
# 예시 설정에 방해 금지 시간(23~07시)이 있어 실행 시각을 고정해야 결과가 일정하다
NOON = "2026-11-30T12:00:00+09:00"


def dry_run(*extra: str) -> list[str]:
    return ["--dry-run", "--sample", str(SAMPLE), "--now", NOON, "--no-dotenv", *extra]


def test_dry_run_prints_planned_notifications(capsys):
    exit_code = main(dry_run("--config", str(EXAMPLE_CONFIG)))

    out = capsys.readouterr().out
    assert exit_code == 0
    assert "[DRY-RUN] -> apt_group (messenger_bot_r: 우리아파트 민원방)" in out
    assert "[DRY-RUN] -> apt_telegram (telegram)" in out
    assert "[네이버카페]" in out
    assert "[아파트너]" in out
    assert "naver_cafe: ok" in out
    assert "공지" not in out


def test_dry_run_defers_during_quiet_hours(capsys):
    exit_code = main(
        [
            "--dry-run",
            "--sample",
            str(SAMPLE),
            "--config",
            str(EXAMPLE_CONFIG),
            "--now",
            "2026-11-30T23:30:00+09:00",
        ]
    )

    out = capsys.readouterr().out
    assert exit_code == 0
    assert "[DRY-RUN] ->" not in out
    assert "naver_cafe: deferred" in out


def test_dry_run_reports_invalid_config(tmp_path, capsys):
    broken = tmp_path / "routing_rules.json"
    broken.write_text("{ broken", encoding="utf-8")

    exit_code = main(dry_run("--config", str(broken)))

    assert exit_code == 2
    assert "invalid JSON" in capsys.readouterr().err


def real_run(config=QUEUE_ONLY_CONFIG) -> list[str]:
    return ["--config", str(config), "--no-dotenv", "--now", NOON]


@pytest.fixture
def supabase_env(monkeypatch):
    monkeypatch.setenv("SUPABASE_URL", "https://example.supabase.co")
    monkeypatch.setenv("SUPABASE_SERVICE_ROLE_KEY", "sb_secret_test")


@pytest.fixture
def sample_collectors(mocker):
    return mocker.patch(
        "src.entrypoints.run.build_collectors", return_value=load_sample_collectors(SAMPLE)
    )


COLLECTOR_ENV = {
    "NAVER_CAFE_ID": "11111111",
    "NAVER_MENU_ID": "9",
    "APARTNER_BASE_URL": "https://apt.example.com",
    "APARTNER_ID": "me",
    "APARTNER_PASSWD": "pw",
}


@pytest.fixture
def collector_env(monkeypatch):
    for key in (*COLLECTOR_ENV, "NAVER_NID_AUT", "NAVER_NID_SES", "NAVER_CAFE_URL_NAME"):
        monkeypatch.delenv(key, raising=False)

    def apply(**overrides):
        for key, value in {**COLLECTOR_ENV, **overrides}.items():
            if value is not None:
                monkeypatch.setenv(key, value)

    return apply


class TestBuildCollectors:
    def test_builds_both_sources(self, collector_env):
        collector_env()

        with ExitStack() as stack:
            collectors = build_collectors(stack)

        assert [c.source for c in collectors] == ["naver_cafe", "apartner"]

    def test_skips_source_with_missing_settings(self, collector_env, capsys):
        collector_env(NAVER_MENU_ID=None)

        with ExitStack() as stack:
            collectors = build_collectors(stack)

        assert [c.source for c in collectors] == ["apartner"]
        assert "NAVER_MENU_ID" in capsys.readouterr().err

    def test_no_sources_is_config_error(self, collector_env):
        with ExitStack() as stack, pytest.raises(BusinessError, match="수집기"):
            build_collectors(stack)

    def test_naver_cookie_used_only_when_both_parts_present(self, collector_env, mocker):
        spy = mocker.patch("src.entrypoints.run.NaverCafeCollector")
        collector_env(NAVER_NID_AUT="a")

        with ExitStack() as stack:
            build_collectors(stack)

        assert spy.call_args.kwargs["cookie"] is None

    @pytest.mark.parametrize(("value", "expected"), [(" mycafe ", "mycafe"), ("", None)])
    def test_naver_cafe_url_name_is_optional(self, collector_env, mocker, value, expected):
        spy = mocker.patch("src.entrypoints.run.NaverCafeCollector")
        collector_env(NAVER_CAFE_URL_NAME=value)

        with ExitStack() as stack:
            build_collectors(stack)

        assert spy.call_args.kwargs["cafe_url_name"] == expected


def test_sample_is_rejected_outside_dry_run(capsys):
    # 샘플 글이 실제 상태·큐에 들어가면 첫 실제 실행에서 모든 글이 신규로 잡히거나
    # 가짜 메시지가 단톡방으로 발송된다
    exit_code = main(["--sample", str(SAMPLE), *real_run()])

    assert exit_code == 2
    assert "--dry-run" in capsys.readouterr().err


def test_real_run_requires_supabase_env(monkeypatch, capsys):
    monkeypatch.delenv("SUPABASE_URL", raising=False)
    monkeypatch.delenv("SUPABASE_SERVICE_ROLE_KEY", raising=False)

    exit_code = main(real_run())

    assert exit_code == 2
    assert "SUPABASE_URL" in capsys.readouterr().err


def test_real_run_reports_missing_collectors(supabase_env, collector_env, capsys):
    exit_code = main(real_run())

    assert exit_code == 2
    assert "수집기" in capsys.readouterr().err


@pytest.fixture
def no_kakao(monkeypatch):
    monkeypatch.delenv("KAKAO_REST_API_KEY", raising=False)


@pytest.fixture
def fake_rest(mocker):
    tables = {
        "collector_state": [{"seen_ids": []}],
        "error_alert_log": [],
        "bot_heartbeat": [],
        "notification_queue": [],
        "kakao_token": [],
    }
    rest = mocker.MagicMock()
    rest.__enter__.return_value = rest
    rest.select.side_effect = lambda table, params: tables[table]
    rest.tables = tables
    mocker.patch("src.entrypoints.run.SupabaseRestClient", return_value=rest)
    return rest


def test_real_run_rejects_kakao_target_when_kakao_not_configured(
    supabase_env, sample_collectors, no_kakao, capsys
):
    exit_code = main(real_run(EXAMPLE_CONFIG))

    assert exit_code == 2
    assert "kakao_memo" in capsys.readouterr().err


def test_real_run_accepts_kakao_target_when_configured(
    supabase_env, sample_collectors, fake_rest, monkeypatch
):
    monkeypatch.setenv("KAKAO_REST_API_KEY", "rest-key")
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123:abc")
    fake_rest.tables["collector_state"] = []

    # 첫 실행이라 기준점만 저장되고 카카오 발송은 일어나지 않는다
    assert main(real_run(EXAMPLE_CONFIG)) == 0


@pytest.fixture
def telegram_config(tmp_path):
    path = tmp_path / "routing_rules.json"
    path.write_text(
        json.dumps(
            {
                "targets": {"apt_telegram": {"type": "telegram", "chat_id": -100123}},
                "rules": [{"name": "전체", "source": "*", "targets": ["apt_telegram"]}],
            }
        ),
        encoding="utf-8",
    )
    return path


def test_real_run_rejects_telegram_target_without_token(
    supabase_env, sample_collectors, telegram_config, monkeypatch, capsys
):
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN", raising=False)

    assert main(real_run(telegram_config)) == 2
    assert "telegram" in capsys.readouterr().err


def test_real_run_sends_to_telegram_when_configured(
    supabase_env, sample_collectors, telegram_config, no_kakao, fake_rest, monkeypatch, mocker
):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123:abc")
    api = mocker.patch("src.entrypoints.run.TelegramApi").return_value

    assert main(real_run(telegram_config)) == 0

    chat_ids = {c.args[0] for c in api.send_message.call_args_list}
    assert chat_ids == {-100123}
    recorded = [c.args[1][0] for c in fake_rest.insert.call_args_list]
    assert {row["target_type"] for row in recorded} == {"telegram"}


def test_real_run_prints_admin_alerts_without_kakao(
    supabase_env, collector_env, no_kakao, fake_rest, mocker, capsys
):
    broken = mocker.MagicMock()
    broken.source = "apartner"
    broken.fetch_recent_posts.side_effect = ExternalSystemError("login failed")
    mocker.patch("src.entrypoints.run.build_collectors", return_value=[broken])

    exit_code = main(real_run())

    captured = capsys.readouterr()
    # 로그로만 알린 장애는 아무도 보지 못하므로 Actions 실패 메일로 알린다
    assert exit_code == 1
    assert "[ADMIN ALERT]" in captured.err
    assert "apartner 수집 실패" in captured.err
    saved = [c.args[1] for c in fake_rest.upsert.call_args_list if c.args[0] == "error_alert_log"]
    assert saved[0][0]["alert_key"] == "apartner/collect:ExternalSystemError"


class TestExitCodeWithKakao:
    @pytest.fixture
    def broken_source(self, supabase_env, fake_rest, mocker, monkeypatch):
        monkeypatch.setenv("KAKAO_REST_API_KEY", "rest-key")
        broken = mocker.MagicMock()
        broken.source = "apartner"
        broken.fetch_recent_posts.side_effect = ExternalSystemError("login failed")
        mocker.patch("src.entrypoints.run.build_collectors", return_value=[broken])

    def test_source_failure_delivered_to_kakao_is_not_a_run_failure(self, broken_source, mocker):
        # 장애가 이어지는 동안 10분마다 Actions 실패 메일이 쌓이지 않게 한다
        sender = mocker.patch("src.entrypoints.run.KakaoMemoSender").return_value

        assert main(real_run()) == 0
        assert "apartner 수집 실패" in sender.send.call_args.args[0]

    def test_admin_alert_delivery_failure_is_a_run_failure(self, broken_source, mocker):
        sender = mocker.patch("src.entrypoints.run.KakaoMemoSender").return_value
        sender.send.side_effect = ExternalSystemError("kakao down")

        assert main(real_run()) == 1


def test_real_run_enqueues_through_supabase(
    supabase_env, sample_collectors, no_kakao, fake_rest, capsys
):
    rest = fake_rest

    exit_code = main(real_run())

    assert exit_code == 0
    queued = [c.args[1][0] for c in rest.upsert.call_args_list if c.args[0] == "notification_queue"]
    assert {row["dedup_key"] for row in queued} == {
        "naver_cafe:90001:apt_group",
        "naver_cafe:90003:apt_group",
        "apartner:5002:apt_group",
    }
    assert "naver_cafe: ok (new 3, sent 2)" in capsys.readouterr().out
