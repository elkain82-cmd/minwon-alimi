import httpx
import pytest
import respx

from src.domain.errors import ExternalSystemError
from src.infrastructure.supabase.rest_client import SupabaseRestClient

URL = "https://example.supabase.co"
KEY = "sb_secret_test"


@pytest.fixture
def sleeps():
    return []


@pytest.fixture
def client(sleeps):
    with SupabaseRestClient(URL, KEY, sleep=sleeps.append) as c:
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
def test_insert_returns_inserted_rows_and_ignores_duplicates(client):
    route = respx.post(f"{URL}/rest/v1/notification_queue").mock(
        return_value=httpx.Response(201, json=[{"id": 1}])
    )

    rows = client.insert("notification_queue", [{"dedup_key": "k"}], on_conflict="dedup_key")

    assert rows == [{"id": 1}]
    request = route.calls.last.request
    assert request.url.params["on_conflict"] == "dedup_key"
    assert "resolution=ignore-duplicates" in request.headers["prefer"]
    assert "return=representation" in request.headers["prefer"]


@respx.mock
def test_update_with_filters(client):
    route = respx.patch(f"{URL}/rest/v1/notification_queue").mock(return_value=httpx.Response(204))

    client.update("notification_queue", {"dedup_key": "eq.k"}, {"status": "SENT"})

    request = route.calls.last.request
    assert request.url.params["dedup_key"] == "eq.k"
    assert request.content == b'{"status":"SENT"}'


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


class TestReadRetry:
    @respx.mock
    def test_select_retries_timeout_then_succeeds(self, client, sleeps):
        route = respx.get(f"{URL}/rest/v1/t").mock(
            side_effect=[
                httpx.ReadTimeout("slow"),
                httpx.ConnectError("down"),
                httpx.Response(200, json=[{"id": 1}]),
            ]
        )

        assert client.select("t", {}) == [{"id": 1}]
        assert route.call_count == 3
        assert sleeps == [1.0, 2.0]

    @respx.mock
    def test_select_gives_up_after_three_attempts(self, client, sleeps):
        route = respx.get(f"{URL}/rest/v1/t").mock(side_effect=httpx.ReadTimeout("slow"))

        with pytest.raises(ExternalSystemError, match="slow"):
            client.select("t", {})
        assert route.call_count == 3
        assert sleeps == [1.0, 2.0]

    @respx.mock
    def test_http_error_response_is_not_retried(self, client, sleeps):
        route = respx.get(f"{URL}/rest/v1/t").mock(return_value=httpx.Response(503))

        with pytest.raises(ExternalSystemError, match="503"):
            client.select("t", {})
        assert route.call_count == 1
        assert sleeps == []

    @respx.mock
    @pytest.mark.parametrize(
        "call",
        [
            lambda c: c.upsert("t", [{"a": 1}], on_conflict="a"),
            lambda c: c.insert("t", [{"a": 1}], on_conflict="a"),
            lambda c: c.update("t", {"a": "eq.1"}, {"b": 2}),
            lambda c: c.delete("t", {"a": "eq.1"}),
        ],
        ids=["upsert", "insert", "update", "delete"],
    )
    def test_writes_are_not_retried(self, client, sleeps, call):
        route = respx.route(url__startswith=f"{URL}/rest/v1/t").mock(
            side_effect=httpx.ReadTimeout("slow")
        )

        with pytest.raises(ExternalSystemError):
            call(client)
        assert route.call_count == 1
        assert sleeps == []


def test_default_timeout_tolerates_slow_free_tier():
    with SupabaseRestClient(URL, KEY) as c:
        assert c._http.timeout.read == 30.0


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
