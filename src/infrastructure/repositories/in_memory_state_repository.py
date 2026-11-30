from src.ports.state_repo import StateRepository


class InMemoryStateRepository(StateRepository):
    """dry-run용 상태 저장소. 프로세스가 끝나면 사라진다."""

    def __init__(self, *, assume_initialized: bool = False) -> None:
        # dry-run에서 부트스트랩으로 빠지면 아무것도 출력되지 않으므로
        # 이미 초기화된 것으로 간주할 수 있게 한다
        self._assume_initialized = assume_initialized
        self._seen: dict[str, list[str]] = {}

    def get_seen_ids(self, source: str) -> list[str] | None:
        if source in self._seen:
            return list(self._seen[source])
        return [] if self._assume_initialized else None

    def save_seen_ids(self, source: str, ids: list[str]) -> None:
        self._seen[source] = list(ids)
