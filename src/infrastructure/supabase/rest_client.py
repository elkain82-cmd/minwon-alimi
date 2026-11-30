"""Supabase PostgREST 최소 클라이언트.

필요한 연산만 두고, 모든 실패를 ExternalSystemError로 통일한다.
"""

from types import TracebackType
from typing import Any

import httpx

from src.domain.errors import ExternalSystemError

# Supabase는 브라우저 User-Agent로 보이는 요청의 secret key 사용을 거부하므로 고정값을 쓴다
USER_AGENT = "minwon-alimi/0.1 (+python-httpx)"
ERROR_BODY_LIMIT = 200


class SupabaseRestClient:
    def __init__(self, url: str, api_key: str, *, timeout: float = 15.0) -> None:
        self._http = httpx.Client(
            base_url=url.rstrip("/") + "/rest/v1",
            headers={"apikey": api_key, "User-Agent": USER_AGENT},
            timeout=timeout,
        )

    def __enter__(self) -> "SupabaseRestClient":
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.close()

    def close(self) -> None:
        self._http.close()

    def select(self, table: str, params: dict[str, str]) -> list[dict[str, Any]]:
        return self._request("GET", table, params=params).json()

    def upsert(
        self,
        table: str,
        rows: list[dict[str, Any]],
        *,
        on_conflict: str,
        ignore_duplicates: bool = False,
    ) -> None:
        resolution = "ignore-duplicates" if ignore_duplicates else "merge-duplicates"
        self._request(
            "POST",
            table,
            params={"on_conflict": on_conflict},
            json=rows,
            headers={"Prefer": f"resolution={resolution},return=minimal"},
        )

    def delete(self, table: str, filters: dict[str, str]) -> None:
        self._request("DELETE", table, params=filters)

    def _request(
        self,
        method: str,
        table: str,
        *,
        params: dict[str, str] | None = None,
        json: Any = None,
        headers: dict[str, str] | None = None,
    ) -> httpx.Response:
        try:
            response = self._http.request(
                method, f"/{table}", params=params, json=json, headers=headers
            )
        except httpx.HTTPError as error:
            raise ExternalSystemError(f"supabase {method} {table} failed: {error}") from error
        if response.is_error:
            raise ExternalSystemError(
                f"supabase {method} {table} returned {response.status_code}: "
                f"{response.text[:ERROR_BODY_LIMIT]}"
            )
        return response
