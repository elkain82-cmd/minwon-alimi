"""실행 진입점(Composition Root). 의존성을 조립하고 UseCase를 실행한 뒤 종료 코드를 정한다."""

import argparse
import os
import sys
from contextlib import ExitStack
from datetime import UTC, datetime
from pathlib import Path

import httpx

from src.domain.errors import BusinessError
from src.domain.routing_config import TARGET_REQUIRED_OPTIONS, RoutingConfig
from src.infrastructure.collectors.apartner import ApartnerCollector
from src.infrastructure.collectors.http import new_browser_client
from src.infrastructure.collectors.naver_cafe import NaverCafeCollector
from src.infrastructure.collectors.sample_collector import load_sample_collectors
from src.infrastructure.config.env import load_dotenv, require_env
from src.infrastructure.config.routing_rules_loader import load_routing_config, parse_routing_config
from src.infrastructure.kakao.api import KakaoApi
from src.infrastructure.kakao.memo import KakaoAdminAlert, KakaoMemoSender, memo_delivery
from src.infrastructure.kakao.token_store import SupabaseKakaoTokenStore
from src.infrastructure.notifiers.console import ConsoleAdminAlert, ConsoleNotifier
from src.infrastructure.repositories.in_memory_state_repository import InMemoryStateRepository
from src.infrastructure.supabase.alert_log import SupabaseAlertLogRepository
from src.infrastructure.supabase.queue_health import SupabaseQueueHealth
from src.infrastructure.supabase.queue_notifier import SupabaseQueueNotifier
from src.infrastructure.supabase.recorded_notifier import RecordedNotifier
from src.infrastructure.supabase.rest_client import SupabaseRestClient
from src.infrastructure.supabase.state_repository import SupabaseStateRepository
from src.infrastructure.telegram.api import TelegramApi, telegram_delivery
from src.ports.alert import AdminAlertPort
from src.ports.collector import CollectorPort
from src.ports.notifier import NotifierPort
from src.usecases.collect_and_dispatch import CollectAndDispatch, RunReport
from src.usecases.report_health import ReportHealth

DEFAULT_CONFIG = Path("config/routing_rules.json")
DOTENV_PATH = Path(".env")
EXIT_OK, EXIT_SOURCE_FAILED, EXIT_USAGE = 0, 1, 2


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="minwon-alimi")
    parser.add_argument("--dry-run", action="store_true", help="발송하지 않고 보낼 내용만 출력")
    parser.add_argument("--sample", type=Path, help="dry-run에서 사용할 샘플 글 JSON")
    parser.add_argument("--config", type=Path, help="라우팅 설정 파일 (기본: 환경변수 → 파일)")
    parser.add_argument(
        "--now", type=datetime.fromisoformat, help="기준 시각(ISO 8601, 시간대 포함)"
    )
    parser.add_argument("--no-dotenv", action="store_true", help=".env 파일을 읽지 않음")
    return parser.parse_args(argv)


def _load_config(path: Path | None) -> RoutingConfig:
    if path is not None:
        return load_routing_config(path)
    # Actions에서는 방 이름이 담긴 설정을 파일로 커밋할 수 없어 Secret으로 받는다
    inline = os.environ.get("ROUTING_RULES_JSON")
    if inline:
        return parse_routing_config(inline)
    return load_routing_config(DEFAULT_CONFIG)


NAVER_REQUIRED = ("NAVER_CAFE_ID", "NAVER_MENU_ID")
APARTNER_REQUIRED = ("APARTNER_BASE_URL", "APARTNER_ID", "APARTNER_PASSWD")


def _missing(names: tuple[str, ...]) -> list[str]:
    return [name for name in names if not os.environ.get(name, "").strip()]


def _naver_cookie() -> str | None:
    aut = os.environ.get("NAVER_NID_AUT", "").strip()
    ses = os.environ.get("NAVER_NID_SES", "").strip()
    # 한쪽만 있으면 로그인으로 인정되지 않으므로 보내지 않는다
    return f"NID_AUT={aut}; NID_SES={ses}" if aut and ses else None


def build_collectors(stack: ExitStack) -> list[CollectorPort]:
    collectors: list[CollectorPort] = []
    if missing := _missing(NAVER_REQUIRED):
        print(f"경고: naver_cafe 수집 건너뜀 (미설정: {', '.join(missing)})", file=sys.stderr)
    else:
        collectors.append(
            NaverCafeCollector(
                stack.enter_context(new_browser_client()),
                cafe_id=os.environ["NAVER_CAFE_ID"].strip(),
                menu_id=os.environ["NAVER_MENU_ID"].strip(),
                cookie=_naver_cookie(),
                cafe_url_name=os.environ.get("NAVER_CAFE_URL_NAME", "").strip() or None,
            )
        )
    if missing := _missing(APARTNER_REQUIRED):
        print(f"경고: apartner 수집 건너뜀 (미설정: {', '.join(missing)})", file=sys.stderr)
    else:
        collectors.append(
            ApartnerCollector(
                stack.enter_context(new_browser_client()),
                base_url=os.environ["APARTNER_BASE_URL"].strip(),
                user_id=os.environ["APARTNER_ID"].strip(),
                password=os.environ["APARTNER_PASSWD"].strip(),
            )
        )
    if not collectors:
        raise BusinessError("설정된 수집기가 없습니다 (네이버·아파트너 환경변수 확인)")
    return collectors


def _print_report(report: RunReport) -> None:
    print("=== 실행 결과 ===")
    for r in report.sources:
        line = f"{r.source}: {r.status.value} (new {r.new_posts}, sent {r.sent})"
        print(f"{line} - {r.error}" if r.error else line)


def _finish(use_case: CollectAndDispatch, now: datetime) -> int:
    report = use_case.execute(now)
    _print_report(report)
    return EXIT_SOURCE_FAILED if report.has_failures else EXIT_OK


def _run_dry(args: argparse.Namespace, config: RoutingConfig, now: datetime) -> int:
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
        config=config,
    )
    return _finish(use_case, now)


def _run_real(config: RoutingConfig, now: datetime) -> int:
    with ExitStack() as stack:
        try:
            url = require_env("SUPABASE_URL")
            key = require_env("SUPABASE_SERVICE_ROLE_KEY")
            collectors = build_collectors(stack)
        except BusinessError as error:
            print(f"설정 오류: {error}", file=sys.stderr)
            return EXIT_USAGE

        rest = stack.enter_context(SupabaseRestClient(url, key))
        notifiers: dict[str, NotifierPort] = {"messenger_bot_r": SupabaseQueueNotifier(rest)}
        admin_alert: AdminAlertPort = ConsoleAdminAlert()
        if kakao_key := os.environ.get("KAKAO_REST_API_KEY", "").strip():
            api = KakaoApi(
                stack.enter_context(httpx.Client(timeout=15.0)),
                rest_api_key=kakao_key,
                client_secret=os.environ.get("KAKAO_CLIENT_SECRET", "").strip() or None,
            )
            sender = KakaoMemoSender(api, SupabaseKakaoTokenStore(rest))
            notifiers["kakao_memo"] = RecordedNotifier(memo_delivery(sender), rest)
            admin_alert = KakaoAdminAlert(sender)
        else:
            print("경고: KAKAO_REST_API_KEY 미설정 — 관리자 알림은 로그로만 출력", file=sys.stderr)
        if telegram_token := os.environ.get("TELEGRAM_BOT_TOKEN", "").strip():
            telegram = TelegramApi(stack.enter_context(httpx.Client()), token=telegram_token)
            notifiers["telegram"] = RecordedNotifier(telegram_delivery(telegram), rest)

        try:
            use_case = CollectAndDispatch(
                collectors=collectors,
                state_repo=SupabaseStateRepository(rest),
                notifiers=notifiers,
                config=config,
            )
        except BusinessError as error:
            print(f"설정 오류: {error}", file=sys.stderr)
            return EXIT_USAGE

        report = use_case.execute(now)
        _print_report(report)
        health = ReportHealth(
            SupabaseAlertLogRepository(rest), admin_alert, SupabaseQueueHealth(rest)
        ).execute(report, now)
        print(f"관리자 알림: 문제 {len(health.problems)}건, 발송 {health.sent}건")
        # 관리자 알림이 카카오톡으로 전달되지 않았을 때만 Actions 실패 메일을 예비 채널로 쓴다.
        # 소스 실패마다 실패로 끝내면 장애가 이어지는 동안 10분마다 메일이 쌓인다
        alert_reached_admin = kakao_key and not health.delivery_failed
        if health.delivery_failed or (report.has_failures and not alert_reached_admin):
            return EXIT_SOURCE_FAILED
        return EXIT_OK


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    if not args.no_dotenv:
        load_dotenv(DOTENV_PATH)
    now = args.now or datetime.now(UTC)
    if now.tzinfo is None:
        print("--now에는 시간대를 포함해야 합니다 (예: 2026-11-30T12:00:00+09:00)", file=sys.stderr)
        return EXIT_USAGE
    if args.sample is not None and not args.dry_run:
        # 샘플 글이 실제 상태·큐에 들어가면 가짜 메시지가 단톡방으로 발송될 수 있다
        print("--sample은 --dry-run과 함께만 사용할 수 있습니다.", file=sys.stderr)
        return EXIT_USAGE

    try:
        config = _load_config(args.config)
    except BusinessError as error:
        print(f"설정 오류: {error}", file=sys.stderr)
        return EXIT_USAGE

    if args.dry_run:
        return _run_dry(args, config, now)
    return _run_real(config, now)


if __name__ == "__main__":
    sys.exit(main())
