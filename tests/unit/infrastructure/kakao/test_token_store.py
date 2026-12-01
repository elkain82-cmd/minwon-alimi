from datetime import UTC, datetime, timedelta

import pytest

from src.infrastructure.kakao.api import TokenSet
from src.infrastructure.kakao.token_store import SupabaseKakaoTokenStore
from src.infrastructure.supabase.rest_client import SupabaseRestClient

NOW = datetime(2026, 12, 1, 3, 0, tzinfo=UTC)


@pytest.fixture
def rest(mocker):
    return mocker.Mock(spec=SupabaseRestClient)


def test_load_returns_none_before_first_login(rest):
    rest.select.return_value = []

    assert SupabaseKakaoTokenStore(rest).load() is None


def test_load_parses_row(rest):
    rest.select.return_value = [
        {
            "access_token": "acc",
            "access_expires_at": "2026-12-01T03:00:00+00:00",
            "refresh_token": "ref",
            "refresh_expires_at": None,
        }
    ]

    assert SupabaseKakaoTokenStore(rest).load() == TokenSet("acc", NOW, "ref", None)
    assert rest.select.call_args.args[1]["id"] == "eq.1"


def test_save_upserts_single_row(rest):
    SupabaseKakaoTokenStore(rest).save(TokenSet("acc", NOW, "ref", NOW + timedelta(days=60)))

    table, rows = rest.upsert.call_args.args
    assert table == "kakao_token"
    row = rows[0]
    assert row["id"] == 1
    assert row["access_token"] == "acc"
    assert row["refresh_token"] == "ref"
    assert row["refresh_expires_at"] == (NOW + timedelta(days=60)).isoformat()
    assert rest.upsert.call_args.kwargs == {"on_conflict": "id"}
