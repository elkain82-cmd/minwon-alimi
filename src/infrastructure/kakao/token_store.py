from datetime import UTC, datetime

from src.infrastructure.kakao.api import TokenSet
from src.infrastructure.supabase.rest_client import SupabaseRestClient

TABLE = "kakao_token"
ROW_ID = 1


class SupabaseKakaoTokenStore:
    def __init__(self, rest: SupabaseRestClient) -> None:
        self._rest = rest

    def load(self) -> TokenSet | None:
        rows = self._rest.select(
            TABLE,
            {
                "id": f"eq.{ROW_ID}",
                "select": "access_token,access_expires_at,refresh_token,refresh_expires_at",
            },
        )
        if not rows:
            return None
        row = rows[0]
        refresh_expires = row["refresh_expires_at"]
        return TokenSet(
            access_token=row["access_token"],
            access_expires_at=datetime.fromisoformat(row["access_expires_at"]),
            refresh_token=row["refresh_token"],
            refresh_expires_at=datetime.fromisoformat(refresh_expires) if refresh_expires else None,
        )

    def save(self, token: TokenSet) -> None:
        if not token.refresh_token:
            raise ValueError("refresh token is required to store kakao token")
        self._rest.upsert(
            TABLE,
            [
                {
                    "id": ROW_ID,
                    "access_token": token.access_token,
                    "access_expires_at": token.access_expires_at.isoformat(),
                    "refresh_token": token.refresh_token,
                    "refresh_expires_at": (
                        token.refresh_expires_at.isoformat() if token.refresh_expires_at else None
                    ),
                    "updated_at": datetime.now(UTC).isoformat(),
                }
            ],
            on_conflict="id",
        )
