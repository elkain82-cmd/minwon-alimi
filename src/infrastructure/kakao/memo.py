from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Protocol

from src.domain.errors import ExternalSystemError
from src.domain.notification import Notification
from src.infrastructure.kakao.api import KakaoApi, KakaoUnauthorizedError, TokenSet, split_text
from src.infrastructure.supabase.rest_client import SupabaseRestClient
from src.ports.alert import AdminAlertPort
from src.ports.notifier import NotifierPort

# 만료 직전 토큰으로 보내다 실패하지 않도록 여유를 두고 미리 갱신한다
REFRESH_MARGIN = timedelta(minutes=5)
QUEUE_TABLE = "notification_queue"
ERROR_LIMIT = 500


class KakaoTokenStore(Protocol):
    def load(self) -> TokenSet | None: ...

    def save(self, token: TokenSet) -> None: ...


class KakaoMemoSender:
    def __init__(
        self,
        api: KakaoApi,
        store: KakaoTokenStore,
        *,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._api = api
        self._store = store
        self._clock = clock

    def send(self, text: str, *, link_url: str | None = None) -> None:
        token = self._store.load()
        if token is None:
            raise ExternalSystemError(
                "kakao token missing: run python -m src.entrypoints.kakao_login once"
            )
        if token.access_expires_at - self._clock() < REFRESH_MARGIN:
            token = self._refresh(token)
        # 중간 조각에서 실패하면 다음 실행이 앞 조각부터 다시 보낸다 (중복이 누락보다 낫다)
        for chunk in split_text(text):
            token = self._send_one(token, chunk, link_url)

    def _send_one(self, token: TokenSet, text: str, link_url: str | None) -> TokenSet:
        try:
            self._api.send_memo(token.access_token, text, link_url=link_url)
        except KakaoUnauthorizedError:
            # 만료 시각 전이라도 사용자가 연결을 끊거나 비밀번호를 바꾸면 토큰이 폐기된다
            token = self._refresh(token)
            self._api.send_memo(token.access_token, text, link_url=link_url)
        return token

    def _refresh(self, token: TokenSet) -> TokenSet:
        if not token.refresh_token:
            raise ExternalSystemError(
                "kakao refresh token missing: run python -m src.entrypoints.kakao_login"
            )
        fresh = self._api.refresh(token.refresh_token)
        merged = TokenSet(
            access_token=fresh.access_token,
            access_expires_at=fresh.access_expires_at,
            refresh_token=fresh.refresh_token or token.refresh_token,
            refresh_expires_at=fresh.refresh_expires_at or token.refresh_expires_at,
        )
        self._store.save(merged)
        return merged


class KakaoAdminAlert(AdminAlertPort):
    def __init__(self, sender: KakaoMemoSender) -> None:
        self._sender = sender

    def alert(self, message: str, *, key: str) -> None:
        self._sender.send(message)


class KakaoMemoNotifier(NotifierPort):
    """라우팅 대상 kakao_memo 발송기.

    카카오 API는 같은 메시지를 다시 보내면 그대로 두 번 도착한다. 이전 실행이 발송 후
    상태 저장 전에 실패하면 같은 글을 다시 보내게 되므로, 큐 테이블의 dedup_key로
    이미 보낸 알림인지 확인한다.
    """

    def __init__(
        self,
        sender: KakaoMemoSender,
        rest: SupabaseRestClient,
        *,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._sender = sender
        self._rest = rest
        self._clock = clock

    def send(self, notification: Notification) -> None:
        key_filter = {"dedup_key": f"eq.{notification.dedup_key}"}
        inserted = self._rest.insert(
            QUEUE_TABLE,
            [
                {
                    "dedup_key": notification.dedup_key,
                    "target_id": notification.target.id,
                    "target_type": notification.target.type,
                    "room": None,
                    "message": notification.text,
                    "status": "PROCESSING",
                }
            ],
            on_conflict="dedup_key",
        )
        if not inserted:
            existing = self._rest.select(QUEUE_TABLE, {**key_filter, "select": "status"})
            if existing and existing[0]["status"] == "SENT":
                return
        try:
            self._sender.send(notification.text)
        except ExternalSystemError as error:
            self._rest.update(
                QUEUE_TABLE,
                key_filter,
                {"status": "FAILED", "last_error": str(error)[:ERROR_LIMIT]},
            )
            raise
        self._rest.update(
            QUEUE_TABLE,
            key_filter,
            {"status": "SENT", "sent_at": self._clock().isoformat(), "last_error": None},
        )
