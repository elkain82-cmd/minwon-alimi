"""수집기 공통 HTTP 처리: 브라우저 User-Agent, 타임아웃, 지수 백오프 재시도, 오류 분류."""

import time
from collections.abc import Callable
from typing import Any

import httpx

from src.domain.errors import ExternalSystemError

BROWSER_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
DEFAULT_TIMEOUT = 15.0
DEFAULT_ATTEMPTS = 3
DEFAULT_BASE_DELAY = 1.0
_AUTH_STATUSES = (401, 403)


def new_browser_client() -> httpx.Client:
    # 리다이렉트를 따라가면 로그인 페이지가 200으로 보여 세션 만료를 알아챌 수 없다
    return httpx.Client(
        headers={"User-Agent": BROWSER_USER_AGENT},
        timeout=DEFAULT_TIMEOUT,
        follow_redirects=False,
    )


def send(
    client: httpx.Client,
    method: str,
    url: str,
    *,
    attempts: int = DEFAULT_ATTEMPTS,
    base_delay: float = DEFAULT_BASE_DELAY,
    sleep: Callable[[float], None] = time.sleep,
    **kwargs: Any,
) -> httpx.Response:
    """요청을 보내고 2xx·3xx 응답을 돌려준다.

    일시적인 실패(네트워크, 5xx)만 재시도한다. 인증 실패와 그 밖의 4xx는
    다시 보내도 결과가 같고, 반복 요청이 계정 제재를 부를 수 있어 바로 실패시킨다.
    """
    for attempt in range(1, attempts + 1):
        last = attempt == attempts
        try:
            response = client.request(method, url, **kwargs)
        except httpx.TransportError as error:
            if last:
                raise ExternalSystemError(f"{method} {url} failed: {error}") from error
        else:
            status = response.status_code
            if status in _AUTH_STATUSES:
                raise ExternalSystemError(f"{method} {url} auth rejected ({status})")
            if 400 <= status < 500:
                raise ExternalSystemError(f"{method} {url} returned {status}")
            if status < 500:
                return response
            if last:
                raise ExternalSystemError(f"{method} {url} returned {status}")
        sleep(base_delay * 2 ** (attempt - 1))
    raise AssertionError("unreachable")
