import httpx
import pytest
import respx

from src.domain.errors import ExternalSystemError
from src.infrastructure.supabase.rest_client import SupabaseRestClient

URL = "https://example.supabase.co"
KEY = "sb_secret_test"


@pytest.fixture
def client():
    with SupabaseRestClient(URL, KEY) as c:
        yield c


@respx.mock
def test_select_sends_api_key_and_non_browser_user_agent(client):
    route = respx.get(f"{URL}/rest/v1/collector_state").mock(
        return_value=httpx.Response(200, json=[{"source": "naver_cafe"}])
    )

    rows = client.select("collector_state", {"source": "eq.naver_cafe", "select": "source"})

    assert rows == [{"source": "naver_cafe"}]
    request = route.calls.last.request
    assert request.headers["apikey"] == KEY
    # Supabase는 브라우저처럼 보이는 요청에서 secret key 사용을 거부한다
    assert "mozilla" not in request.headers["user-agent"].lower()
    assert request.url.params["source"] == "eq.naver_cafe"


@respx.mock
def test_upsert_merge_sets_prefer_and_on_conflict(client):
    route = respx.post(f"{URL}/rest/v1/collector_state").mock(return_value=httpx.Response(201))

    client.upsert("collector_state", [{"source": "a"}], on_conflict="source")

    request = route.calls.last.request
    assert request.url.params["on_conflict"] == "source"
    assert "resolution=merge-duplicates" in request.headers["prefer"]
    assert "return=minimal" in request.headers["prefer"]


@respx.mock
def test_upsert_ignore_duplicates(client):
    route = respx.post(f"{URL}/rest/v1/notification_queue").mock(return_value=httpx.Response(201))

    client.upsert(
        "notification_queue", [{"dedup_key": "k"}], on_conflict="dedup_key", ignore_duplicates=True
    )

    assert "resolution=ignore-duplicates" in route.calls.last.request.headers["prefer"]


@respx.mock
def test_delete_with_filters(client):
    route = respx.delete(f"{URL}/rest/v1/collector_state").mock(return_value=httpx.Response(204))

    client.delete("collector_state", {"source": "eq.test"})

    assert route.calls.last.request.url.params["source"] == "eq.test"


@respx.mock
@pytest.mark.parametrize("status", [400, 401, 404, 500, 503])
def test_http_error_becomes_external_system_error(client, status):
    respx.get(f"{URL}/rest/v1/t").mock(
        return_value=httpx.Response(status, json={"message": "boom"})
    )

    with pytest.raises(ExternalSystemError, match=str(status)):
        client.select("t", {})


@respx.mock
def test_network_error_becomes_external_system_error(client):
    respx.get(f"{URL}/rest/v1/t").mock(side_effect=httpx.ConnectError("down"))

    with pytest.raises(ExternalSystemError, match="down"):
        client.select("t", {})


def test_error_message_does_not_leak_key(client):
    with respx.mock:
        respx.get(f"{URL}/rest/v1/t").mock(return_value=httpx.Response(500, text="err"))
        with pytest.raises(ExternalSystemError) as caught:
            client.select("t", {})

    assert KEY not in str(caught.value)


def test_strips_trailing_slash_from_url():
    with respx.mock, SupabaseRestClient(URL + "/", KEY) as c:
        route = respx.get(f"{URL}/rest/v1/t").mock(return_value=httpx.Response(200, json=[]))
        c.select("t", {})

        assert route.called
