"""실행 진입점(Composition Root). 의존성을 조립하고 UseCase를 실행한 뒤 종료 코드를 정한다."""

import argparse
import os
import sys
from datetime import UTC, datetime
from pathlib import Path

from src.domain.errors import BusinessError
from src.domain.routing_config import TARGET_REQUIRED_OPTIONS, RoutingConfig
from src.infrastructure.collectors.sample_collector import load_sample_collectors
from src.infrastructure.config.routing_rules_loader import load_routing_config, parse_routing_config
from src.infrastructure.notifiers.console import ConsoleAdminAlert, ConsoleNotifier
from src.infrastructure.repositories.in_memory_state_repository import InMemoryStateRepository
from src.usecases.collect_and_dispatch import CollectAndDispatch, RunReport

DEFAULT_CONFIG = Path("config/routing_rules.json")
EXIT_OK, EXIT_SOURCE_FAILED, EXIT_USAGE = 0, 1, 2


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="minwon-alimi")
    parser.add_argument("--dry-run", action="store_true", help="발송하지 않고 보낼 내용만 출력")
    parser.add_argument("--sample", type=Path, help="dry-run에서 사용할 샘플 글 JSON")
    parser.add_argument("--config", type=Path, help="라우팅 설정 파일 (기본: 환경변수 → 파일)")
    parser.add_argument(
        "--now", type=datetime.fromisoformat, help="기준 시각(ISO 8601, 시간대 포함)"
    )
    return parser.parse_args(argv)


def _load_config(path: Path | None) -> RoutingConfig:
    if path is not None:
        return load_routing_config(path)
    # Actions에서는 방 이름이 담긴 설정을 파일로 커밋할 수 없어 Secret으로 받는다
    inline = os.environ.get("ROUTING_RULES_JSON")
    if inline:
        return parse_routing_config(inline)
    return load_routing_config(DEFAULT_CONFIG)


def _print_report(report: RunReport) -> None:
    print("=== 실행 결과 ===")
    for r in report.sources:
        line = f"{r.source}: {r.status.value} (new {r.new_posts}, sent {r.sent})"
        print(f"{line} - {r.error}" if r.error else line)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    now = args.now or datetime.now(UTC)
    if now.tzinfo is None:
        print("--now에는 시간대를 포함해야 합니다 (예: 2026-11-30T12:00:00+09:00)", file=sys.stderr)
        return EXIT_USAGE

    try:
        config = _load_config(args.config)
    except BusinessError as error:
        print(f"설정 오류: {error}", file=sys.stderr)
        return EXIT_USAGE

    if not args.dry_run:
        print(
            "실제 실행은 Supabase·Collector 구현(5~6단계) 후 지원됩니다. --dry-run을 사용하세요.",
            file=sys.stderr,
        )
        return EXIT_USAGE
    if args.sample is None:
        print("--dry-run에는 --sample 파일이 필요합니다.", file=sys.stderr)
        return EXIT_USAGE

    try:
        collectors = load_sample_collectors(args.sample)
    except BusinessError as error:
        print(f"샘플 오류: {error}", file=sys.stderr)
        return EXIT_USAGE

    notifier = ConsoleNotifier()
    use_case = CollectAndDispatch(
        collectors=collectors,
        state_repo=InMemoryStateRepository(assume_initialized=True),
        notifiers={target_type: notifier for target_type in TARGET_REQUIRED_OPTIONS},
        admin_alert=ConsoleAdminAlert(),
        config=config,
    )
    report = use_case.execute(now)
    _print_report(report)
    return EXIT_SOURCE_FAILED if report.has_failures else EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
