from datetime import UTC, datetime, timedelta

import pytest

from src.domain.errors import ExternalSystemError
from src.entrypoints.kakao_login import complete_login, parse_callback
from src.infrastructure.kakao.api import KakaoApi, TokenSet
from src.infrastructure.kakao.memo import KakaoMemoSender, KakaoTokenStore

NOW = datetime(2026, 12, 1, 3, 0, tzinfo=UTC)
TOKEN = TokenSet("acc", NOW + timedelta(hours=6), "ref", NOW + timedelta(days=60))


class TestParseCallback:
    def test_extracts_code(self):
        assert parse_callback("/callback?code=abc&state=x") == "abc"

    def test_user_denied_consent(self):
        with pytest.raises(ExternalSystemError, match="access_denied"):
            parse_callback("/callback?error=access_denied&error_description=User+denied")

    def test_unrelated_path_returns_none(self):
        assert parse_callback("/favicon.ico") is None


def test_complete_login_stores_token_and_sends_test_message(mocker):
    api = mocker.Mock(spec=KakaoApi)
    api.exchange_code.return_value = TOKEN
    store = mocker.Mock(spec=KakaoTokenStore)
    sender = mocker.Mock(spec=KakaoMemoSender)

    complete_login(api, store, sender, "abc", "http://localhost:8765/callback")

    api.exchange_code.assert_called_once_with("abc", "http://localhost:8765/callback")
    store.save.assert_called_once_with(TOKEN)
    assert "연결" in sender.send.call_args.args[0]
