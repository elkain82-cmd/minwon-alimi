from datetime import datetime
from pathlib import Path

import httpx
import pytest
import respx

from src.domain.errors import BusinessError, ExternalSystemError
from src.domain.kst import KST
from src.infrastructure.collectors.apartner import ApartnerCollector
from src.infrastructure.collectors.http import new_browser_client

FIXTURES = Path(__file__).resolve().parents[3] / "fixtures"
BASE = "https://apt.example.com"
LOGIN = f"{BASE}/v2/login"
LIST = f"{BASE}/v2/boards/complaint"
FRAMEWORK_JS = f"{BASE}/v2/_next/static/chunks/framework.js"
LOGIN_JS = f"{BASE}/v2/_next/static/chunks/login.js"
ACTION_ID = "606a47b1cd63b2154ba51715c8532c699ac9c30f1e"
PASSWORD = "secret-pw-123"

LOGIN_PAGE = (
    "<html><head>"
    '<script src="/v2/_next/static/chunks/framework.js" async=""></script>'
    '<script src="/v2/_next/static/chunks/login.js" async=""></script>'
    "</head><body><form><input name='id'/><input name='password'/></form></body></html>"
)
LOGIN_CHUNK = (
    'let l=(0,n.createServerReference)("'
    + ACTION_ID
    + '",n.callServer,void 0,n.findSourceMapURL,"loginAction");'
)
SESSION_COOKIE = "hp_access_token=abc; Path=/; HttpOnly"


def detail_url(post_id: str) -> str:
    return f"{BASE}/v2/boards/complaint/{post_id}"


def logged_in() -> httpx.Response:
    return httpx.Response(200, headers={"Set-Cookie": SESSION_COOKIE})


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
def site():
    with respx.mock(assert_all_called=False) as mock:
        mock.get(LOGIN).mock(return_value=httpx.Response(200, text=LOGIN_PAGE))
        mock.get(FRAMEWORK_JS).mock(return_value=httpx.Response(200, text="var a=1;"))
        mock.get(LOGIN_JS).mock(return_value=httpx.Response(200, text=LOGIN_CHUNK))
        mock.post(LOGIN, name="sign_in").mock(return_value=logged_in())
        yield mock


@pytest.fixture
def board(site, list_html):
    site.get(LIST).mock(return_value=httpx.Response(200, text=list_html))
    return site


def test_bootstrap_uses_list_only(board, collector, sleep):
    detail = board.get(url__startswith=f"{LIST}/")

    posts = collector.fetch_recent_posts(None)

    assert [p.post_id for p in posts] == ["5003", "5002", "5001"]
    assert not detail.called
    sleep.assert_not_called()
    first = posts[0]
    assert first.source == "apartner"
    # 제목 옆 댓글 수 표시는 제목이 아니다
    assert first.title == "엘리베이터 소음 문의"
    assert first.category == "시설관리"
    assert first.author == "101동 주민1234"
    assert first.created_at == datetime(2026, 11, 30, tzinfo=KST)
    assert first.url == detail_url("5003")
    assert posts[2].author == ""


def test_logs_in_through_server_action_found_in_page_scripts(board, collector):
    collector.fetch_recent_posts(None)

    request = board["sign_in"].calls.last.request
    assert request.headers["next-action"] == ACTION_ID
    assert request.headers["accept"] == "text/x-component"
    body = request.content.decode()
    # React 폼 인코딩: 두 번째 인자(FormData) 값은 "_1_" 접두사로 보낸다
    assert 'name="_1_id"\r\n\r\nme\r\n' in body
    assert f'name="_1_password"\r\n\r\n{PASSWORD}\r\n' in body
    assert 'name="0"\r\n\r\n[{},"$K1"]\r\n' in body


def test_signs_in_again_on_reused_client(board, collector):
    def login_page(request: httpx.Request) -> httpx.Response:
        # 이미 로그인된 상태에서는 로그인 화면 대신 홈으로 보낸다
        if "hp_access_token" in request.headers.get("cookie", ""):
            return httpx.Response(307, headers={"Location": "/v2"})
        return httpx.Response(200, text=LOGIN_PAGE)

    board.get(LOGIN).mock(side_effect=login_page)

    collector.fetch_recent_posts(None)
    collector.fetch_recent_posts(None)

    assert board["sign_in"].call_count == 2


def test_stops_reading_scripts_once_action_is_found(collector):
    page = LOGIN_PAGE.replace(
        "</head>", '<script src="/v2/_next/static/chunks/later.js"></script></head>'
    )
    with respx.mock(assert_all_called=False) as mock:
        mock.get(LOGIN).mock(return_value=httpx.Response(200, text=page))
        mock.get(FRAMEWORK_JS).mock(return_value=httpx.Response(200, text="var a=1;"))
        mock.get(LOGIN_JS).mock(return_value=httpx.Response(200, text=LOGIN_CHUNK))
        later = mock.get(f"{BASE}/v2/_next/static/chunks/later.js")
        mock.post(LOGIN).mock(return_value=logged_in())
        mock.get(LIST).mock(return_value=httpx.Response(200, text="<table></table>"))

        with pytest.raises(BusinessError):
            collector.fetch_recent_posts(None)

    assert not later.called


def test_missing_login_action_is_business_error(collector):
    with respx.mock:
        respx.get(LOGIN).mock(return_value=httpx.Response(200, text=LOGIN_PAGE))
        respx.get(FRAMEWORK_JS).mock(return_value=httpx.Response(200, text="var a=1;"))
        respx.get(LOGIN_JS).mock(return_value=httpx.Response(200, text="var b=2;"))

        with pytest.raises(BusinessError, match="loginAction"):
            collector.fetch_recent_posts(None)


def test_rejected_login_is_external_error_without_password(site, collector):
    site["sign_in"].mock(
        return_value=httpx.Response(
            200, text='0:{"a":"$@1"}\n1:{"error":"아이디 또는 비밀번호가 틀렸습니다."}\n'
        )
    )

    with pytest.raises(ExternalSystemError, match="login") as caught:
        collector.fetch_recent_posts(None)

    assert PASSWORD not in str(caught.value)


def test_login_redirected_back_is_external_error(site, collector):
    site["sign_in"].mock(return_value=httpx.Response(307, headers={"Location": "/v2/login"}))

    with pytest.raises(ExternalSystemError, match="login"):
        collector.fetch_recent_posts(None)


def test_fetches_details_only_for_new_posts(board, collector, sleep, detail_html):
    detail = board.get(detail_url("5003")).mock(return_value=httpx.Response(200, text=detail_html))
    others = board.get(url__regex=r".*/boards/complaint/500[12]$")

    posts = collector.fetch_recent_posts(frozenset({"5002", "5001"}))

    assert detail.call_count == 1
    assert not others.called
    new = posts[0]
    # 수정 시각·댓글 시각이 아니라 최초 작성 시각을 써야 한다
    assert new.created_at == datetime(2026, 11, 30, 7, 45, 12, tzinfo=KST)
    # 댓글 본문이 섞이면 안 된다
    assert new.content_summary == (
        "2호기 엘리베이터에서 덜컹거리는 소리가 납니다. 점검 부탁드립니다."
    )
    assert posts[1].content_summary == ""
    sleep.assert_called_once_with(1.5)


def test_detail_failure_falls_back_to_list_data(board, collector):
    board.get(detail_url("5003")).mock(return_value=httpx.Response(404))

    posts = collector.fetch_recent_posts(frozenset({"5002", "5001"}))

    assert posts[0].created_at == datetime(2026, 11, 30, tzinfo=KST)
    assert posts[0].content_summary == ""


def test_detail_without_timestamp_falls_back(board, collector):
    board.get(detail_url("5003")).mock(
        return_value=httpx.Response(200, text="<html><body>구조 변경</body></html>")
    )

    posts = collector.fetch_recent_posts(frozenset({"5002", "5001"}))

    assert posts[0].created_at == datetime(2026, 11, 30, tzinfo=KST)


def test_detail_without_body_keeps_timestamp(board, collector, detail_html):
    html = detail_html.replace('class="_4VoNrW_body"', 'class="other"')
    board.get(detail_url("5003")).mock(return_value=httpx.Response(200, text=html))

    posts = collector.fetch_recent_posts(frozenset({"5002", "5001"}))

    assert posts[0].created_at == datetime(2026, 11, 30, 7, 45, 12, tzinfo=KST)
    assert posts[0].content_summary == ""


def test_redirect_on_list_means_session_rejected(site, collector):
    site.get(LIST).mock(
        return_value=httpx.Response(307, headers={"Location": "/v2/login?refer=%2Fboards"})
    )

    with pytest.raises(ExternalSystemError, match="session"):
        collector.fetch_recent_posts(None)


def test_list_without_table_is_business_error(site, collector):
    site.get(LIST).mock(return_value=httpx.Response(200, text="<html><body></body></html>"))

    with pytest.raises(BusinessError):
        collector.fetch_recent_posts(None)


def test_list_with_only_empty_rows_is_business_error(site, collector, list_html):
    # 이 게시판은 비는 일이 없다. 글을 하나도 못 읽으면 구조가 바뀐 것으로 보고 알린다
    skeleton_only = list_html.split("<table", 2)
    site.get(LIST).mock(
        return_value=httpx.Response(200, text=skeleton_only[0] + "<table" + skeleton_only[1])
    )

    with pytest.raises(BusinessError, match="no posts"):
        collector.fetch_recent_posts(None)


def test_bad_list_date_is_business_error(site, collector, list_html):
    site.get(LIST).mock(
        return_value=httpx.Response(200, text=list_html.replace("2026.11.29", "어제"))
    )

    with pytest.raises(BusinessError):
        collector.fetch_recent_posts(None)
