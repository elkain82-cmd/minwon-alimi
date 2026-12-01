from abc import ABC, abstractmethod
from datetime import datetime


class QueueHealthPort(ABC):
    @abstractmethod
    def last_heartbeat(self) -> datetime | None:
        """봇이 마지막으로 보낸 생존 신호 시각. 한 번도 없으면 None."""

    @abstractmethod
    def stale_pending_count(self, older_than: datetime) -> int:
        """older_than 이전에 들어와 아직 PENDING인 봇 발송 알림 수."""
