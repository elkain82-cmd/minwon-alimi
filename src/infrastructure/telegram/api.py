"""텔레그램 Bot API 어댑터."""

from collections.abc import Callable
from typing import Any

import httpx

from src.domain.errors import ExternalSystemError
from src.domain.notification import Notification
from src.infrastructure.kakao.api import split_text

API_BASE = "https://api.telegram.org"
# sendMessage text 필드의 최대 길이
TEXT_LIMIT = 4096
DEFAULT_TIMEOUT = 15.0


class TelegramApi:
    def __init__(self, client: httpx.Client, *, token: str) -> None:
        self._client = client
        self._token = token

    def send_message(self, chat_id: int | str, text: str) -> None:
        # 주소가 잘리면 알림을 받아도 원문을 열 수 없어, 자르지 않고 줄 단위로 나눠 보낸다
        for chunk in split_text(text, TEXT_LIMIT):
            self._call(
                "POST",
                "sendMessage",
                json={
                    "chat_id": chat_id,
                    "text": chunk,
                    "link_preview_options": {"is_disabled": True},
                },
            )

    def get_updates(self) -> list[dict[str, Any]]:
        return self._call("GET", "getUpdates")

    def _call(self, http_method: str, method: str, **kwargs: Any) -> Any:
        # 봇 토큰이 주소에 들어가므로, 오류 메시지·원인 예외에 주소가 남지 않게 한다
        url = f"{API_BASE}/bot{self._token}/{method}"
        try:
            response = self._client.request(http_method, url, timeout=DEFAULT_TIMEOUT, **kwargs)
        except httpx.TransportError as error:
            raise ExternalSystemError(
                f"telegram {method} request failed: {type(error).__name__}"
            ) from None
        try:
            body = response.json()
        except ValueError:
            raise ExternalSystemError(
                f"telegram {method} returned {response.status_code} (not JSON)"
            ) from None
        if not body.get("ok"):
            code = body.get("error_code", response.status_code)
            description = str(body.get("description", "")).replace(self._token, "***")
            retry = (body.get("parameters") or {}).get("retry_after")
            suffix = f", retry_after={retry}" if retry is not None else ""
            raise ExternalSystemError(f"telegram {method} failed ({code}): {description}{suffix}")
        return body.get("result")


def telegram_delivery(api: TelegramApi) -> Callable[[Notification], None]:
    """라우팅 대상 telegram의 발송 방법. 중복 방지는 RecordedNotifier가 맡는다."""

    def deliver(notification: Notification) -> None:
        api.send_message(notification.target.options["chat_id"], notification.text)

    return deliver
