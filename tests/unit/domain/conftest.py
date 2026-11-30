from datetime import UTC, datetime

import pytest

from src.domain.post import Post


@pytest.fixture
def make_post():
    def _make(**overrides) -> Post:
        fields = {
            "source": "naver_cafe",
            "post_id": "15955",
            "title": "주차장 조명이 꺼져 있어요",
            "author": "101동주민",
            "url": "https://cafe.naver.com/ca-fe/cafes/24780932/articles/15955",
            "created_at": datetime(2026, 11, 30, 4, 5, tzinfo=UTC),
            "content_summary": "지하 2층 B구역 조명이 어제부터 꺼져 있습니다.",
            "category": "시설",
        }
        fields.update(overrides)
        return Post(**fields)

    return _make
