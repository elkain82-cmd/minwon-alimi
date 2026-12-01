import json
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
import respx

from src.domain.errors import ExternalSystemError
from src.infrastructure.kakao.api import (
    MEMO_URL,
    TEXT_LIMIT,
    TOKEN_URL,
    KakaoApi,
    KakaoUnauthorizedError,
    split_text,
)

NOW = datetime(2026, 12, 1, 3, 0, tzinfo=UTC)


@pytest.fixture
def api():
    with httpx.Client() as client:
        yield KakaoApi(client, rest_api_key="rest-key", client_secret="sec", clock=lambda: NOW)


def form(request) -> dict[str, list[str]]:
    return parse_qs(request.content.decode())


def test_authorize_url_requests_message_scope(api):
    url = urlparse(api.authorize_url("http://localhost:8765/callback"))
    query = parse_qs(url.query)

    assert url.netloc == "kauth.kakao.com"
    assert query["client_id"] == ["rest-key"]
    assert query["response_type"] == ["code"]
    assert query["scope"] == ["talk_message"]


@respx.mock
def test_exchange_code(api):
    route = respx.post(TOKEN_URL).mock(
        return_value=httpx.Response(
            200,
            json={
                "access_token": "acc",
                "expires_in": 21599,
                "refresh_token": "ref",
                "refresh_token_expires_in": 5183999,
            },
        )
    )

    token = api.exchange_code("the-code", "http://localhost:8765/callback")

    sent = form(route.calls.last.request)
    assert sent["grant_type"] == ["authorization_code"]
    assert sent["code"] == ["the-code"]
    assert sent["client_secret"] == ["sec"]
    assert token.access_token == "acc"
    assert token.access_expires_at == NOW + timedelta(seconds=21599)
    assert token.refresh_token == "ref"
    assert token.refresh_expires_at == NOW + timedelta(seconds=5183999)


@respx.mock
def test_refresh_without_new_refresh_token(api):
    route = respx.post(TOKEN_URL).mock(
        return_value=httpx.Response(200, json={"access_token": "acc2", "expires_in": 100})
    )

    token = api.refresh("ref")

    assert form(route.calls.last.request)["grant_type"] == ["refresh_token"]
    assert token.access_token == "acc2"
    assert token.refresh_token is None
    assert token.refresh_expires_at is None


@respx.mock
def test_refresh_rejected_is_external_error_without_token(api):
    respx.post(TOKEN_URL).mock(
        return_value=httpx.Response(400, json={"error": "invalid_grant", "error_code": "KOE320"})
    )

    with pytest.raises(ExternalSystemError, match="KOE320") as caught:
        api.refresh("secret-refresh-token")

    assert "secret-refresh-token" not in str(caught.value)


@respx.mock
def test_send_memo_builds_text_template(api):
    route = respx.post(MEMO_URL).mock(return_value=httpx.Response(200, json={"result_code": 0}))

    api.send_memo("acc", "안녕하세요", link_url="https://cafe.naver.com/x")

    request = route.calls.last.request
    assert request.headers["authorization"] == "Bearer acc"
    template = json.loads(form(request)["template_object"][0])
    assert template["object_type"] == "text"
    assert template["text"] == "안녕하세요"
    assert template["link"] == {
        "web_url": "https://cafe.naver.com/x",
        "mobile_web_url": "https://cafe.naver.com/x",
    }


@respx.mock
def test_send_memo_without_link_and_truncates_to_limit(api):
    route = respx.post(MEMO_URL).mock(return_value=httpx.Response(200, json={"result_code": 0}))

    api.send_memo("acc", "가" * 250)

    template = json.loads(form(route.calls.last.request)["template_object"][0])
    assert template["link"] == {}
    assert len(template["text"]) == 200
    assert template["text"].endswith("…")


@respx.mock
def test_expired_access_token_raises_unauthorized(api):
    respx.post(MEMO_URL).mock(return_value=httpx.Response(401, json={"code": -401}))

    with pytest.raises(KakaoUnauthorizedError):
        api.send_memo("acc", "x")


@respx.mock
def test_other_errors_are_external(api):
    respx.post(MEMO_URL).mock(
        return_value=httpx.Response(403, json={"code": -402, "msg": "insufficient scopes"})
    )

    with pytest.raises(ExternalSystemError, match="-402"):
        api.send_memo("acc", "x")


@respx.mock
def test_network_error_is_external(api):
    respx.post(MEMO_URL).mock(side_effect=httpx.ConnectError("down"))

    with pytest.raises(ExternalSystemError):
        api.send_memo("acc", "x")


class TestSplitText:
    URL = "https://nhcentral.aptner.com/v2/board/view/complaint/123456"

    def test_short_text_is_single_chunk(self):
        assert split_text("제목\n주소") == ["제목\n주소"]

    def test_exact_limit_is_single_chunk(self):
        text = "가" * TEXT_LIMIT

        assert split_text(text) == [text]

    def test_splits_on_line_boundaries_and_keeps_url_whole(self):
        lines = ["[아파트너] 제목", "작성자 · 12/01 10:30", "요" * 150, self.URL]

        chunks = split_text("\n".join(lines))

        assert chunks == ["\n".join(lines[:3]), self.URL]
        assert all(len(c) <= TEXT_LIMIT for c in chunks)

    def test_packs_as_many_lines_as_fit(self):
        lines = [f"- 글 {i} " + "x" * 40 for i in range(10)]

        chunks = split_text("\n".join(lines))

        assert "\n".join(chunks) == "\n".join(lines)
        assert all(len(c) <= TEXT_LIMIT for c in chunks)
        assert len(chunks) == 3

    def test_single_line_over_limit_is_hard_split(self):
        text = "가" * (TEXT_LIMIT * 2 + 10)

        chunks = split_text(text)

        assert [len(c) for c in chunks] == [TEXT_LIMIT, TEXT_LIMIT, 10]
        assert "".join(chunks) == text

    def test_blank_lines_do_not_create_empty_chunks(self):
        chunks = split_text("a" * 150 + "\n\n" + "b" * 150)

        assert chunks == ["a" * 150 + "\n", "b" * 150]
