import json

import httpx
import pytest
import respx

from src.domain.errors import ExternalSystemError
from src.domain.notification import Notification
from src.domain.routing_config import Target
from src.infrastructure.telegram.api import TEXT_LIMIT, TelegramApi, telegram_delivery

TOKEN = "123456:SECRET-token"
SEND = f"https://api.telegram.org/bot{TOKEN}/sendMessage"
UPDATES = f"https://api.telegram.org/bot{TOKEN}/getUpdates"


def ok(result=None) -> httpx.Response:
    return httpx.Response(200, json={"ok": True, "result": result or {"message_id": 1}})


def error(status: int, description: str, **extra) -> httpx.Response:
    return httpx.Response(
        status, json={"ok": False, "error_code": status, "description": description, **extra}
    )


@pytest.fixture
def api():
    with httpx.Client() as client:
        yield TelegramApi(client, token=TOKEN)


@respx.mock
def test_sends_plain_text_without_link_preview(api):
    route = respx.post(SEND).mock(return_value=ok())

    api.send_message(-1001234567890, "[네이버카페] 주차 문의\nhttps://cafe.naver.com/x/1")

    body = json.loads(route.calls.last.request.content)
    assert body == {
        "chat_id": -1001234567890,
        "text": "[네이버카페] 주차 문의\nhttps://cafe.naver.com/x/1",
        # 회원 전용 카페 글은 미리보기가 로그인 화면으로 나와 오히려 헷갈린다
        "link_preview_options": {"is_disabled": True},
    }


@respx.mock
def test_long_text_is_split_on_lines_in_order(api):
    route = respx.post(SEND).mock(return_value=ok())
    url = "https://cafe.naver.com/x/1"

    api.send_message("@apt", "가" * (TEXT_LIMIT - 10) + "\n" + url)

    texts = [json.loads(c.request.content)["text"] for c in route.calls]
    assert texts == ["가" * (TEXT_LIMIT - 10), url]


@respx.mock
def test_unauthorized_hides_token(api):
    respx.post(SEND).mock(return_value=error(401, "Unauthorized"))

    with pytest.raises(ExternalSystemError, match="401") as caught:
        api.send_message(-100, "hi")

    assert TOKEN not in str(caught.value)


@respx.mock
def test_bad_chat_id_reports_description(api):
    respx.post(SEND).mock(return_value=error(400, "Bad Request: chat not found"))

    with pytest.raises(ExternalSystemError, match="chat not found"):
        api.send_message(-100, "hi")


@respx.mock
def test_rate_limit_reports_retry_after(api):
    respx.post(SEND).mock(
        return_value=error(429, "Too Many Requests", parameters={"retry_after": 7})
    )

    with pytest.raises(ExternalSystemError, match="retry_after=7"):
        api.send_message(-100, "hi")


@respx.mock
def test_network_error_hides_token(api):
    # httpx 오류 메시지에는 요청 주소가 들어갈 수 있고, 주소에 토큰이 있다
    respx.post(SEND).mock(side_effect=httpx.ConnectError(f"cannot reach {SEND}"))

    with pytest.raises(ExternalSystemError) as caught:
        api.send_message(-100, "hi")

    assert TOKEN not in str(caught.value)
    assert caught.value.__cause__ is None


@respx.mock
def test_non_json_response_is_external_error(api):
    respx.post(SEND).mock(return_value=httpx.Response(502, text="<html>bad gateway</html>"))

    with pytest.raises(ExternalSystemError, match="502"):
        api.send_message(-100, "hi")


@respx.mock
def test_get_updates_returns_results(api):
    respx.get(UPDATES).mock(return_value=ok([{"update_id": 1}]))

    assert api.get_updates() == [{"update_id": 1}]


def test_delivery_uses_target_chat_id(mocker):
    api = mocker.Mock(spec=TelegramApi)
    notification = Notification(
        target=Target("apt_telegram", "telegram", {"chat_id": -100123}),
        text="본문",
        dedup_key="naver_cafe:1:apt_telegram",
        post_identities=(("naver_cafe", "1"),),
    )

    telegram_delivery(api)(notification)

    api.send_message.assert_called_once_with(-100123, "본문")
