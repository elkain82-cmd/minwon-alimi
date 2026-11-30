from abc import ABC, abstractmethod


class AdminAlertPort(ABC):
    @abstractmethod
    def alert(self, message: str, *, key: str) -> None:
        """관리자에게 장애를 알린다. key는 같은 장애의 반복 알림을 억제하는 데 쓰인다."""
