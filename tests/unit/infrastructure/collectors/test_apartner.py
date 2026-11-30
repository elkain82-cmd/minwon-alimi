from datetime import datetime
from pathlib import Path
from urllib.parse import parse_qs

import httpx
import pytest
import respx

from src.domain.errors import BusinessError, ExternalSystemError
from src.domain.kst import KST
from src.infrastructure.collectors.apartner import ApartnerCollector
from src.infrastructure.collectors.http import new_browser_client

FIXTURES = Path(__file__).resolve().parents[3] / "fixtures"
BASE = "https://apt.example.com"
SIGN_IN = f"{BASE}/v2/sign/in"
LIST = f"{BASE}/v2/board/lists/complaint"
PASSWORD = "secret-pw-123"


def detail_url(post_id: str) -> str:
    return f"{BASE}/v2/board/view/complaint/{post_id}"


@pytest.fixture
def list_html():
    return (FIXTURES / "apartner_list.html").read_text(encoding="utf-8")


@pytest.fixture
def detail_html():
    return (FIXTURES / "apartner_detail.html").read_text(encoding="utf-8")


@pytest.fixture
def sleep(mocker):
    return mocker.Mock()


@pytest.fixture
def collector(sleep):
    with new_browser_client() as client:
        yield ApartnerCollector(
            client,
            base_url=BASE + "/",
            user_id="me",
            password=PASSWORD,
            detail_delay=1.5,
            sleep=sleep,
        )


@pytest.fixture
def site(list_html):
    with respx.mock(assert_all_called=False) as mock:
        mock.post(SIGN_IN).mock(return_value=httpx.Response(200, json={"result": "success"}))
        mock.get(LIST).mock(return_value=httpx.Response(200, text=list_html))
        yield mock


def test_bootstrap_uses_list_only(site, collector, sleep):
    detail = site.get(url__startswith=f"{BASE}/v2/board/view/")

    posts = collector.fetch_recent_posts(None)

    assert [p.post_id for p in posts] == ["5003", "5002", "5001"]
    assert not detail.called
    sleep.assert_not_called()
    first = posts[0]
    assert first.source == "apartner"
    assert first.title == "엘리베이터 소음 문의"
    assert first.category == "시설관리"
    assert first.author == "101동 주민1234"
    assert first.created_at == datetime(2026, 11, 30, tzinfo=KST)
    assert first.url == detail_url("5003")
    assert posts[2].author == ""


def test_logs_in_with_form_credentials(site, collector):
    collector.fetch_recent_posts(None)

    request = site.routes[0].calls.last.request
    form = parse_qs(request.content.decode())
    assert form["id"] == ["me"]
    assert form["passwd"] == [PASSWORD]
    assert request.headers["x-requested-with"] == "XMLHttpRequest"


def test_fetches_details_only_for_new_posts(site, collector, sleep, detail_html):
    detail = site.get(detail_url("5003")).mock(return_value=httpx.Response(200, text=detail_html))
    others = site.get(url__regex=r".*/view/complaint/500[12]$")

    posts = collector.fetch_recent_posts(frozenset({"5002", "5001"}))

    assert detail.call_count == 1
    assert not others.called
    new = posts[0]
    # 댓글의 시각이 아니라 글쓴이 정보 영역의 첫 시각을 써야 한다
    assert new.created_at == datetime(2026, 11, 30, 7, 45, 12, tzinfo=KST)
    assert new.content_summary == (
        "2호기 엘리베이터에서 덜컹거리는 소리가 납니다. 점검 부탁드립니다."
    )
    assert posts[1].content_summary == ""
    sleep.assert_called_once_with(1.5)


def test_detail_failure_falls_back_to_list_data(site, collector):
    site.get(detail_url("5003")).mock(return_value=httpx.Response(404))

    posts = collector.fetch_recent_posts(frozenset({"5002", "5001"}))

    assert posts[0].created_at == datetime(2026, 11, 30, tzinfo=KST)
    assert posts[0].content_summary == ""


def test_detail_without_timestamp_falls_back(site, collector):
    site.get(detail_url("5003")).mock(
        return_value=httpx.Response(200, text="<html><body>구조 변경</body></html>")
    )

    posts = collector.fetch_recent_posts(frozenset({"5002", "5001"}))

    assert posts[0].created_at == datetime(2026, 11, 30, tzinfo=KST)


def test_login_failure_is_external_error_without_password(collector):
    with respx.mock:
        respx.post(SIGN_IN).mock(
            return_value=httpx.Response(200, json={"result": "failure", "message": "틀림"})
        )
        with pytest.raises(ExternalSystemError, match="login") as caught:
            collector.fetch_recent_posts(None)

    assert PASSWORD not in str(caught.value)


def test_unexpected_login_response_is_external_error(collector):
    with respx.mock:
        respx.post(SIGN_IN).mock(return_value=httpx.Response(200, text="<html>점검</html>"))
        with pytest.raises(ExternalSystemError, match="login"):
            collector.fetch_recent_posts(None)


def test_redirect_on_list_means_session_rejected(collector):
    with respx.mock:
        respx.post(SIGN_IN).mock(return_value=httpx.Response(200, json={"result": "success"}))
        respx.get(LIST).mock(return_value=httpx.Response(307, headers={"Location": "/"}))
        with pytest.raises(ExternalSystemError, match="session"):
            collector.fetch_recent_posts(None)


def test_list_without_table_is_business_error(collector):
    with respx.mock:
        respx.post(SIGN_IN).mock(return_value=httpx.Response(200, json={"result": "success"}))
        respx.get(LIST).mock(return_value=httpx.Response(200, text="<html><body></body></html>"))
        with pytest.raises(BusinessError):
            collector.fetch_recent_posts(None)


def test_empty_board_returns_no_posts(collector):
    html = (
        "<table><thead><tr><th>제목</th></tr></thead><tbody>"
        "<tr><td colspan='6'>등록된 글이 없습니다.</td></tr></tbody></table>"
    )
    with respx.mock:
        respx.post(SIGN_IN).mock(return_value=httpx.Response(200, json={"result": "success"}))
        respx.get(LIST).mock(return_value=httpx.Response(200, text=html))

        assert collector.fetch_recent_posts(None) == []


def test_bad_list_date_is_business_error(collector, list_html):
    with respx.mock:
        respx.post(SIGN_IN).mock(return_value=httpx.Response(200, json={"result": "success"}))
        respx.get(LIST).mock(
            return_value=httpx.Response(200, text=list_html.replace("2026.11.29", "어제"))
        )
        with pytest.raises(BusinessError):
            collector.fetch_recent_posts(None)
