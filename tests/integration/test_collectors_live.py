"""실제 네이버 카페·아파트너에 접속하는 수집기 테스트. MINWON_LIVE_TESTS=1 일 때만 실행한다."""

import os
from pathlib import Path

import pytest

from src.infrastructure.collectors.apartner import ApartnerCollector
from src.infrastructure.collectors.http import new_browser_client
from src.infrastructure.collectors.naver_cafe import NaverCafeCollector
from src.infrastructure.config.env import load_dotenv

pytestmark = [
    pytest.mark.live,
    pytest.mark.skipif(os.environ.get("MINWON_LIVE_TESTS") != "1", reason="live tests disabled"),
]


@pytest.fixture(scope="module", autouse=True)
def env():
    load_dotenv(Path(__file__).resolve().parents[2] / ".env")


def test_naver_cafe_returns_posts():
    with new_browser_client() as client:
        posts = NaverCafeCollector(
            client, cafe_id=os.environ["NAVER_CAFE_ID"], menu_id=os.environ["NAVER_MENU_ID"]
        ).fetch_recent_posts(None)

    assert posts
    assert all(p.source == "naver_cafe" and p.title for p in posts)


def test_apartner_returns_posts_with_detail_for_new_one():
    with new_browser_client() as client:
        collector = ApartnerCollector(
            client,
            base_url=os.environ["APARTNER_BASE_URL"],
            user_id=os.environ["APARTNER_ID"],
            password=os.environ["APARTNER_PASSWD"],
        )
        listed = collector.fetch_recent_posts(None)
        known = frozenset(p.post_id for p in listed[1:])
        with_detail = collector.fetch_recent_posts(known)

    assert listed
    newest = with_detail[0]
    # 상세를 읽었다면 목록의 0시가 아니라 실제 등록 시각이 들어간다
    assert (newest.created_at.hour, newest.created_at.minute) != (15, 0)
    assert newest.content_summary
