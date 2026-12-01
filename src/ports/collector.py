from abc import ABC, abstractmethod

from src.domain.alerting import CollectorWarning
from src.domain.post import Post


class CollectorPort(ABC):
    @property
    @abstractmethod
    def source(self) -> str: ...

    @abstractmethod
    def fetch_recent_posts(self, known_ids: frozenset[str] | None) -> list[Post]:
        """최근 글 목록을 가져온다.

        Args:
            known_ids: 이미 본 글 ID. None이면 아직 초기화되지 않은 소스다.
                목록만으로 정보가 부족한 사이트가 새 글에 한해서만 상세를 조회하도록 넘긴다.

        Raises:
            ExternalSystemError: 네트워크 오류, 인증 만료(401/403) 등
            BusinessError: 응답 형식이 바뀌어 파싱할 수 없을 때
        """

    def warnings(self) -> list[CollectorWarning]:
        """직전 수집에서 발견한, 수집 자체는 성공했지만 관리자가 알아야 할 이상 징후."""
        return []
