"""텔레그램 그룹 chat_id 확인 (로컬에서 한 번만 실행).

  python -m src.entrypoints.telegram_chat_id

봇을 그룹에 초대하거나 그룹에 메시지를 보낸 뒤 실행하면, 봇이 최근에 본 대화방의
chat_id를 출력한다. 출력한 값을 ROUTING_RULES_JSON의 telegram 대상 chat_id에 넣는다.
"""

import argparse
import sys
from collections.abc import Iterable
from pathlib import Path
from typing import Any

import httpx

from src.domain.errors import BusinessError, ExternalSystemError
from src.infrastructure.config.env import load_dotenv, require_env
from src.infrastructure.telegram.api import TelegramApi

_CHAT_HOLDERS = (
    "message",
    "edited_message",
    "channel_post",
    "edited_channel_post",
    "my_chat_member",
    "chat_member",
)


def list_chats(updates: Iterable[dict[str, Any]]) -> list[tuple[int, str, str]]:
    chats: dict[int, tuple[int, str, str]] = {}
    for update in updates:
        for holder in _CHAT_HOLDERS:
            chat = (update.get(holder) or {}).get("chat")
            if chat and chat["id"] not in chats:
                name = chat.get("title") or chat.get("first_name") or ""
                chats[chat["id"]] = (chat["id"], chat.get("type", ""), name)
    return list(chats.values())


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="telegram_chat_id")
    parser.add_argument("--no-dotenv", action="store_true", help=".env 파일을 읽지 않음")
    args = parser.parse_args(argv)
    if not args.no_dotenv:
        load_dotenv(Path(".env"))
    try:
        token = require_env("TELEGRAM_BOT_TOKEN")
    except BusinessError as error:
        print(f"설정 오류: {error}", file=sys.stderr)
        return 2

    with httpx.Client() as client:
        try:
            updates = TelegramApi(client, token=token).get_updates()
        except ExternalSystemError as error:
            print(f"실패: {error}", file=sys.stderr)
            return 1
    chats = list_chats(updates)
    if not chats:
        print(
            "최근 대화가 없습니다. 봇을 그룹에 초대하거나 그룹에서 봇을 멘션해 메시지를 보낸 뒤"
            " 다시 실행하세요 (최근 24시간 기록만 보입니다).",
            file=sys.stderr,
        )
        return 1
    print("chat_id\t종류\t이름")
    for chat_id, chat_type, name in chats:
        print(f"{chat_id}\t{chat_type}\t{name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
