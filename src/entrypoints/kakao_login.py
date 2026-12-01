"""카카오 "나에게 보내기" 최초 연결 (로컬에서 한 번만 실행).

  python -m src.entrypoints.kakao_login

브라우저에서 동의하면 토큰을 Supabase에 저장하고 시험 메시지를 보낸다.
토큰은 화면에 출력하지 않는다. 이후 갱신은 실행 때마다 자동으로 이뤄진다.
"""

import os
import sys
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import httpx

from src.domain.errors import BusinessError, ExternalSystemError
from src.infrastructure.config.env import load_dotenv, require_env
from src.infrastructure.kakao.api import KakaoApi
from src.infrastructure.kakao.memo import KakaoMemoSender, KakaoTokenStore
from src.infrastructure.kakao.token_store import SupabaseKakaoTokenStore
from src.infrastructure.supabase.rest_client import SupabaseRestClient

PORT = 8765
REDIRECT_URI = f"http://localhost:{PORT}/callback"
TEST_MESSAGE = "[민원알리미] 카카오톡 연결 완료. 관리자 알림이 이 대화방으로 옵니다."


def parse_callback(path: str) -> str | None:
    url = urlparse(path)
    if url.path != "/callback":
        return None
    query = parse_qs(url.query)
    if "error" in query:
        raise ExternalSystemError(f"kakao consent failed: {query['error'][0]}")
    return query.get("code", [None])[0]


def complete_login(
    api: KakaoApi, store: KakaoTokenStore, sender: KakaoMemoSender, code: str, redirect_uri: str
) -> None:
    store.save(api.exchange_code(code, redirect_uri))
    sender.send(TEST_MESSAGE)


def _wait_for_code() -> str:
    result: dict[str, str | Exception] = {}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802 - http.server 규약
            try:
                code = parse_callback(self.path)
            except ExternalSystemError as error:
                result["error"] = error
                code = None
            if code:
                result["code"] = code
            body = "인증을 받았습니다. 이 창을 닫고 터미널을 확인하세요." if code else "대기 중"
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.end_headers()
            self.wfile.write(body.encode("utf-8"))

        def log_message(self, *args: object) -> None:
            # 기본 로그는 code가 담긴 요청 줄을 출력한다
            pass

    with HTTPServer(("127.0.0.1", PORT), Handler) as server:
        while "code" not in result and "error" not in result:
            server.handle_request()
    if "error" in result:
        raise result["error"]  # type: ignore[misc]
    return str(result["code"])


def main() -> int:
    load_dotenv(Path(".env"))
    try:
        key = require_env("KAKAO_REST_API_KEY")
        url = require_env("SUPABASE_URL")
        service_key = require_env("SUPABASE_SERVICE_ROLE_KEY")
    except BusinessError as error:
        print(f"설정 오류: {error}", file=sys.stderr)
        return 2
    secret = os.environ.get("KAKAO_CLIENT_SECRET", "").strip() or None

    with httpx.Client(timeout=15.0) as client, SupabaseRestClient(url, service_key) as rest:
        api = KakaoApi(client, rest_api_key=key, client_secret=secret)
        store = SupabaseKakaoTokenStore(rest)
        authorize = api.authorize_url(REDIRECT_URI)
        print("브라우저에서 카카오 로그인·동의를 진행하세요. 창이 안 열리면 아래 주소를 여세요.")
        print(authorize)
        webbrowser.open(authorize)
        try:
            code = _wait_for_code()
            complete_login(api, store, KakaoMemoSender(api, store), code, REDIRECT_URI)
        except ExternalSystemError as error:
            print(f"실패: {error}", file=sys.stderr)
            return 1
    print("완료: 토큰을 Supabase에 저장했고 시험 메시지를 보냈습니다. 카카오톡을 확인하세요.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
