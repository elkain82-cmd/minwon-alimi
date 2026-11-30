import httpx
import pytest
import respx

from src.domain.errors import ExternalSystemError
from src.infrastructure.collectors.http import BROWSER_USER_AGENT, new_browser_client, send

URL = "https://site.example.com/list"


@pytest.fixture
def client():
    with new_browser_client() as c:
        yield c


@pytest.fixture
def sleep(mocker):
    return mocker.Mock()


def test_browser_client_uses_browser_user_agent_and_no_redirects(client):
    assert client.headers["user-agent"] == BROWSER_USER_AGENT
    assert "Mozilla" in BROWSER_USER_AGENT
    # 로그인 페이지로의 리다이렉트를 따라가 버리면 세션 만료를 알아챌 수 없다
    assert client.follow_redirects is False


@respx.mock
def test_returns_successful_response(client, sleep):
    respx.get(URL).mock(return_value=httpx.Response(200, text="ok"))

    assert send(client, "GET", URL, sleep=sleep).text == "ok"
    sleep.assert_not_called()


@respx.mock
def test_retries_server_errors_with_exponential_backoff(client, sleep):
    respx.get(URL).mock(
        side_effect=[httpx.Response(503), httpx.Response(502), httpx.Response(200, text="ok")]
    )

    assert send(client, "GET", URL, sleep=sleep).text == "ok"
    assert [c.args[0] for c in sleep.call_args_list] == [1.0, 2.0]


@respx.mock
def test_gives_up_after_max_attempts(client, sleep):
    route = respx.get(URL).mock(return_value=httpx.Response(500))

    with pytest.raises(ExternalSystemError, match="500"):
        send(client, "GET", URL, sleep=sleep)
    assert route.call_count == 3


@respx.mock
def test_retries_network_errors(client, sleep):
    respx.get(URL).mock(side_effect=[httpx.ConnectTimeout("slow"), httpx.Response(200)])

    assert send(client, "GET", URL, sleep=sleep).status_code == 200


@respx.mock
def test_network_error_after_retries_is_external_error(client, sleep):
    respx.get(URL).mock(side_effect=httpx.ConnectError("down"))

    with pytest.raises(ExternalSystemError, match="down"):
        send(client, "GET", URL, sleep=sleep)


@respx.mock
@pytest.mark.parametrize("status", [401, 403])
def test_auth_errors_fail_fast(client, sleep, status):
    route = respx.get(URL).mock(return_value=httpx.Response(status))

    with pytest.raises(ExternalSystemError, match="auth"):
        send(client, "GET", URL, sleep=sleep)
    assert route.call_count == 1


@respx.mock
def test_other_client_errors_fail_fast(client, sleep):
    route = respx.get(URL).mock(return_value=httpx.Response(404))

    with pytest.raises(ExternalSystemError, match="404"):
        send(client, "GET", URL, sleep=sleep)
    assert route.call_count == 1


@respx.mock
def test_redirect_is_returned_to_caller(client, sleep):
    respx.get(URL).mock(return_value=httpx.Response(307, headers={"Location": "/login"}))

    assert send(client, "GET", URL, sleep=sleep).status_code == 307
