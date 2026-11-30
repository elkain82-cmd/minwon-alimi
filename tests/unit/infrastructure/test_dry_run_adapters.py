from pathlib import Path

import pytest

from src.domain.errors import BusinessError
from src.infrastructure.collectors.sample_collector import load_sample_collectors
from src.infrastructure.repositories.in_memory_state_repository import InMemoryStateRepository

SAMPLE = Path(__file__).resolve().parents[2] / "fixtures" / "sample_posts.json"


class TestInMemoryStateRepository:
    def test_unknown_source_is_uninitialized_by_default(self):
        assert InMemoryStateRepository().get_seen_ids("naver_cafe") is None

    def test_assume_initialized_returns_empty_list(self):
        repo = InMemoryStateRepository(assume_initialized=True)

        assert repo.get_seen_ids("naver_cafe") == []

    def test_round_trip_returns_copy(self):
        repo = InMemoryStateRepository()
        repo.save_seen_ids("naver_cafe", ["2", "1"])

        ids = repo.get_seen_ids("naver_cafe")
        ids.append("x")

        assert repo.get_seen_ids("naver_cafe") == ["2", "1"]


class TestSampleCollector:
    def test_loads_one_collector_per_source(self):
        collectors = {c.source: c for c in load_sample_collectors(SAMPLE)}

        assert set(collectors) == {"naver_cafe", "apartner"}
        posts = collectors["naver_cafe"].fetch_recent_posts(None)
        assert len(posts) == 3
        assert posts[0].created_at.utcoffset().total_seconds() == 0

    def test_missing_file_is_business_error(self, tmp_path):
        with pytest.raises(BusinessError):
            load_sample_collectors(tmp_path / "missing.json")

    def test_missing_required_field_is_business_error(self, tmp_path):
        path = tmp_path / "bad.json"
        path.write_text('{"naver_cafe": [{"post_id": "1"}]}', encoding="utf-8")

        with pytest.raises(BusinessError, match="title"):
            load_sample_collectors(path)
