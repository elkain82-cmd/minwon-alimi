from abc import ABC, abstractmethod
from collections.abc import Sequence

from src.domain.alerting import AlertRecord


class AlertLogRepository(ABC):
    @abstractmethod
    def open_alerts(self) -> list[AlertRecord]:
        """아직 복구되지 않은(resolved_at이 없는) 알림 기록."""

    @abstractmethod
    def save(self, records: Sequence[AlertRecord]) -> None:
        """key 기준으로 덮어쓴다."""
