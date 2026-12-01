import json
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest
import respx

from src.domain.errors import BusinessError, ExternalSystemError
from src.infrastructure.collectors.http import new_browser_client
from src.infrastructure.collectors.naver_cafe import NaverCafeCollector

FIXTURE = Path(__file__).resolve().parents[3] / "fixtures" / "naver_article_list.json"
LIST_URL = "https://apis.naver.com/cafe-web/cafe-boardlist-api/v1/cafes/11111111/menus/9/articles"


@pytest.fixture
def fixture_body():
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


@pytest.fixture
def client():
    with new_browser_client() as c:
        yield c


def collector(client, cookie=None, sleep=None):
    return NaverCafeCollector(
        client, cafe_id="11111111", menu_id="9", cookie=cookie, sleep=sleep or (lambda _: None)
    )


@respx.mock
def test_maps_articles_to_posts(client, fixture_body):
    respx.get(LIST_URL).mock(return_value=httpx.Response(200, json=fixture_body))

    posts = collector(client).fetch_recent_posts(None)

    assert [p.post_id for p in posts] == ["90003", "90001"]
    first = posts[0]
    assert first.source == "naver_cafe"
    assert first.title == "지하주차장 B2 누수"
    assert first.author == "주민가"
    assert first.category == "민원"
    assert first.created_at == datetime(2026, 11, 30, 0, 15, tzinfo=UTC)
    assert first.content_summary.startswith("어제부터 B2")
    assert first.url == "https://cafe.naver.com/ca-fe/cafes/11111111/articles/90003"
    assert posts[1].category == ""
    assert posts[1].content_summary == ""


@respx.mock
def test_uses_share_link_format_when_cafe_url_name_set(client, fixture_body):
    respx.get(LIST_URL).mock(return_value=httpx.Response(200, json=fixture_body))
    c = NaverCafeCollector(
        client, cafe_id="11111111", menu_id="9", cafe_url_name="mycafe", sleep=lambda _: None
    )

    posts = c.fetch_recent_posts(None)

    # 카카오톡 인앱 브라우저·네이버 앱은 공유 링크 형식만 안정적으로 연다
    assert posts[0].url == "https://cafe.naver.com/mycafe/90003"


@respx.mock
def test_skips_blinded_and_non_article_entries(client, fixture_body):
    fixture_body["result"]["articleList"].append({"type": "AD", "item": {}})
    respx.get(LIST_URL).mock(return_value=httpx.Response(200, json=fixture_body))

    posts = collector(client).fetch_recent_posts(None)

    assert "90002" not in [p.post_id for p in posts]
    assert len(posts) == 2


@respx.mock
def test_requests_large_page_to_survive_quiet_hours(client, fixture_body):
    route = respx.get(LIST_URL).mock(return_value=httpx.Response(200, json=fixture_body))

    collector(client).fetch_recent_posts(None)

    params = route.calls.last.request.url.params
    assert params["pageSize"] == "50"
    assert params["sortBy"] == "TIME"
    assert params["page"] == "1"


@respx.mock
def test_sends_cookie_only_when_configured(client, fixture_body):
    route = respx.get(LIST_URL).mock(return_value=httpx.Response(200, json=fixture_body))

    collector(client).fetch_recent_posts(None)
    assert "cookie" not in route.calls.last.request.headers

    collector(client, cookie="NID_AUT=a; NID_SES=b").fetch_recent_posts(None)
    assert route.calls.last.request.headers["cookie"] == "NID_AUT=a; NID_SES=b"


@respx.mock
def test_known_ids_do_not_change_result(client, fixture_body):
    respx.get(LIST_URL).mock(return_value=httpx.Response(200, json=fixture_body))

    posts = collector(client).fetch_recent_posts(frozenset({"90003"}))

    assert [p.post_id for p in posts] == ["90003", "90001"]


@respx.mock
def test_empty_list(client):
    respx.get(LIST_URL).mock(
        return_value=httpx.Response(200, json={"result": {"articleList": [], "pageInfo": {}}})
    )

    assert collector(client).fetch_recent_posts(None) == []


@respx.mock
@pytest.mark.parametrize(
    "body",
    [
        {"unexpected": True},
        {"result": {"articleList": [{"type": "ARTICLE", "item": {"articleId": 1}}]}},
        {"result": {"articleList": "not a list"}},
    ],
)
def test_changed_response_shape_is_business_error(client, body):
    respx.get(LIST_URL).mock(return_value=httpx.Response(200, json=body))

    with pytest.raises(BusinessError):
        collector(client).fetch_recent_posts(None)


@respx.mock
def test_non_json_is_business_error(client):
    respx.get(LIST_URL).mock(return_value=httpx.Response(200, text="<html>점검중</html>"))

    with pytest.raises(BusinessError):
        collector(client).fetch_recent_posts(None)


def without_summaries(body, copies=3):
    item = body["result"]["articleList"][0]
    entries = []
    for i in range(copies):
        entry = json.loads(json.dumps(item))
        entry["item"]["articleId"] = 100 + i
        entry["item"]["summary"] = ""
        entries.append(entry)
    body["result"]["articleList"] = entries
    return body


class TestCookieExpiryWarning:
    @respx.mock
    def test_warns_when_cookie_set_but_no_summaries(self, client, fixture_body):
        respx.get(LIST_URL).mock(
            return_value=httpx.Response(200, json=without_summaries(fixture_body))
        )
        naver = collector(client, cookie="NID_AUT=a; NID_SES=b")

        naver.fetch_recent_posts(None)

        assert [w.code for w in naver.warnings()] == ["cookie_expired"]

    @respx.mock
    def test_no_warning_when_some_summary_present(self, client, fixture_body):
        respx.get(LIST_URL).mock(return_value=httpx.Response(200, json=fixture_body))
        naver = collector(client, cookie="NID_AUT=a; NID_SES=b")

        naver.fetch_recent_posts(None)

        assert naver.warnings() == []

    @respx.mock
    def test_no_warning_without_cookie(self, client, fixture_body):
        respx.get(LIST_URL).mock(
            return_value=httpx.Response(200, json=without_summaries(fixture_body))
        )
        naver = collector(client)

        naver.fetch_recent_posts(None)

        assert naver.warnings() == []

    @respx.mock
    def test_too_few_posts_is_not_evidence(self, client, fixture_body):
        # 이미지만 있는 글은 요약이 원래 비어 있어 한두 건으로는 판단하지 않는다
        respx.get(LIST_URL).mock(
            return_value=httpx.Response(200, json=without_summaries(fixture_body, copies=2))
        )
        naver = collector(client, cookie="NID_AUT=a; NID_SES=b")

        naver.fetch_recent_posts(None)

        assert naver.warnings() == []

    @respx.mock
    def test_warning_is_reset_on_next_fetch(self, client, fixture_body):
        route = respx.get(LIST_URL)
        route.side_effect = [
            httpx.Response(200, json=without_summaries(json.loads(json.dumps(fixture_body)))),
            httpx.Response(200, json=fixture_body),
        ]
        naver = collector(client, cookie="NID_AUT=a; NID_SES=b")

        naver.fetch_recent_posts(None)
        naver.fetch_recent_posts(None)

        assert naver.warnings() == []


@respx.mock
def test_auth_failure_is_external_error(client):
    respx.get(LIST_URL).mock(return_value=httpx.Response(401))

    with pytest.raises(ExternalSystemError):
        collector(client).fetch_recent_posts(None)
