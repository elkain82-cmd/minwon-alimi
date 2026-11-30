from abc import ABC, abstractmethod

from src.domain.post import Post


class CollectorPort(ABC):
    @property
    @abstractmethod
    def source(self) -> str: ...

    @abstractmethod
    def fetch_recent_posts(self) -> list[Post]:
        """최근 글 목록을 가져온다.

        Raises:
            ExternalSystemError: 네트워크 오류, 인증 만료(401/403) 등
            BusinessError: 응답 형식이 바뀌어 파싱할 수 없을 때
        """
