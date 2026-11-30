from abc import ABC, abstractmethod


class StateRepository(ABC):
    @abstractmethod
    def get_seen_ids(self, source: str) -> list[str] | None:
        """이미 처리한 글 ID 목록(최신순). 한 번도 저장한 적 없으면 None.

        None과 빈 목록을 구분해야 첫 실행(부트스트랩) 여부를 판단할 수 있다.
        """

    @abstractmethod
    def save_seen_ids(self, source: str, ids: list[str]) -> None: ...
