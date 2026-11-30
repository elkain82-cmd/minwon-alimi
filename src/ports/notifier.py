from abc import ABC, abstractmethod

from src.domain.notification import Notification


class NotifierPort(ABC):
    @abstractmethod
    def send(self, notification: Notification) -> None:
        """알림을 발송(또는 발송 큐에 적재)한다.

        같은 dedup_key로 여러 번 호출되어도 한 번만 발송되도록 구현한다.

        Raises:
            ExternalSystemError: 발송 실패
        """
