from pathlib import Path

from src.entrypoints.run import main

ROOT = Path(__file__).resolve().parents[3]
SAMPLE = ROOT / "tests" / "fixtures" / "sample_posts.json"
EXAMPLE_CONFIG = ROOT / "config" / "routing_rules.example.json"
# 예시 설정에 방해 금지 시간(23~07시)이 있어 실행 시각을 고정해야 결과가 일정하다
NOON = "2026-11-30T12:00:00+09:00"


def dry_run(*extra: str) -> list[str]:
    return ["--dry-run", "--sample", str(SAMPLE), "--now", NOON, *extra]


def test_dry_run_prints_planned_notifications(capsys):
    exit_code = main(dry_run("--config", str(EXAMPLE_CONFIG)))

    out = capsys.readouterr().out
    assert exit_code == 0
    assert "[DRY-RUN] -> apt_group (messenger_bot_r: 우리아파트 민원방)" in out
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


def test_real_run_is_not_available_yet(capsys):
    exit_code = main(["--config", str(EXAMPLE_CONFIG)])

    assert exit_code == 2
    assert "--dry-run" in capsys.readouterr().err
