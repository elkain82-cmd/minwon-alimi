import pytest

from src.domain.errors import ExternalSystemError
from src.entrypoints.telegram_chat_id import list_chats, main
from src.infrastructure.telegram.api import TelegramApi

GROUP = {"id": -1001234567890, "type": "supergroup", "title": "우리아파트 민원"}
PRIVATE = {"id": 555, "type": "private", "first_name": "나"}


def test_lists_unique_chats_from_various_updates():
    updates = [
        {"update_id": 1, "my_chat_member": {"chat": GROUP}},
        {"update_id": 2, "message": {"chat": GROUP, "text": "hi"}},
        {"update_id": 3, "message": {"chat": PRIVATE, "text": "/start"}},
        {
            "update_id": 4,
            "channel_post": {"chat": {"id": -100999, "type": "channel", "title": "공지"}},
        },
        {"update_id": 5, "edited_message": {"chat": GROUP}},
    ]

    assert list_chats(updates) == [
        (-1001234567890, "supergroup", "우리아파트 민원"),
        (555, "private", "나"),
        (-100999, "channel", "공지"),
    ]


def test_ignores_updates_without_chat():
    assert list_chats([{"update_id": 1, "callback_query": {"id": "x"}}]) == []


@pytest.fixture
def api(mocker):
    fake = mocker.Mock(spec=TelegramApi)
    mocker.patch("src.entrypoints.telegram_chat_id.TelegramApi", return_value=fake)
    return fake


def test_main_prints_chat_ids(monkeypatch, api, capsys):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123:abc")
    api.get_updates.return_value = [{"update_id": 1, "my_chat_member": {"chat": GROUP}}]

    assert main(["--no-dotenv"]) == 0

    out = capsys.readouterr().out
    assert "-1001234567890" in out
    assert "우리아파트 민원" in out
    assert "123:abc" not in out


def test_main_explains_when_no_chats(monkeypatch, api, capsys):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123:abc")
    api.get_updates.return_value = []

    assert main(["--no-dotenv"]) == 1
    assert "그룹" in capsys.readouterr().err


def test_main_requires_token(monkeypatch, capsys):
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN", raising=False)

    assert main(["--no-dotenv"]) == 2
    assert "TELEGRAM_BOT_TOKEN" in capsys.readouterr().err


def test_main_reports_api_failure(monkeypatch, api, capsys):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123:abc")
    api.get_updates.side_effect = ExternalSystemError("telegram getUpdates failed (401)")

    assert main(["--no-dotenv"]) == 1
    assert "401" in capsys.readouterr().err
