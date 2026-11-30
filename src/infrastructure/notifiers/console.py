import sys
from typing import TextIO

from src.domain.notification import Notification
from src.ports.alert import AdminAlertPort
from src.ports.notifier import NotifierPort


class ConsoleNotifier(NotifierPort):
    """dry-run용 발송기. 실제로 보내지 않고 보낼 내용을 출력한다."""

    def __init__(self, stream: TextIO | None = None) -> None:
        self._stream = stream

    def send(self, notification: Notification) -> None:
        target = notification.target
        where = f"{target.type}: {target.room}" if target.room else target.type
        out = self._stream or sys.stdout
        print(f"[DRY-RUN] -> {target.id} ({where}) key={notification.dedup_key}", file=out)
        print(notification.text, file=out)
        print("", file=out)


class ConsoleAdminAlert(AdminAlertPort):
    def __init__(self, stream: TextIO | None = None) -> None:
        self._stream = stream

    def alert(self, message: str, *, key: str) -> None:
        print(f"[ADMIN ALERT] ({key}) {message}", file=self._stream or sys.stderr)
