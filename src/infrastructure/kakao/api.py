"""카카오 OAuth 토큰과 "나에게 보내기" REST API 어댑터."""

import json
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlencode

import httpx

from src.domain.errors import ExternalSystemError

AUTHORIZE_URL = "https://kauth.kakao.com/oauth/authorize"
TOKEN_URL = "https://kauth.kakao.com/oauth/token"
MEMO_URL = "https://kapi.kakao.com/v2/api/talk/memo/default/send"
SCOPE = "talk_message"
# 텍스트 템플릿 text 필드의 최대 길이
TEXT_LIMIT = 200


class KakaoUnauthorizedError(ExternalSystemError):
    """액세스 토큰이 만료·폐기됨. 토큰을 갱신하면 해결될 수 있다."""


@dataclass(frozen=True, slots=True)
class TokenSet:
    access_token: str
    access_expires_at: datetime
    # 갱신 응답에는 리프레시 토큰 만료가 1개월 미만으로 남았을 때만 새 값이 온다
    refresh_token: str | None
    refresh_expires_at: datetime | None


def _truncate(text: str) -> str:
    return text if len(text) <= TEXT_LIMIT else text[: TEXT_LIMIT - 1] + "…"


def split_text(text: str, limit: int = TEXT_LIMIT) -> list[str]:
    """limit을 넘는 텍스트를 줄 경계에서 나눈다.

    알림 끝의 글 주소가 잘리면 알림을 받아도 원문을 열 수 없으므로, 잘라내지 않고
    줄 단위로 여러 메시지에 나눠 담는다. 한 줄이 limit보다 길 때만 줄 중간을 자른다.
    """
    if len(text) <= limit:
        return [text]
    chunks: list[str] = []
    current: str | None = None
    for line in text.split("\n"):
        candidate = line if current is None else f"{current}\n{line}"
        if len(candidate) <= limit:
            current = candidate
            continue
        if current is not None:
            chunks.append(current)
        while len(line) > limit:
            chunks.append(line[:limit])
            line = line[limit:]
        current = line
    if current:
        chunks.append(current)
    return chunks


class KakaoApi:
    def __init__(
        self,
        client: httpx.Client,
        *,
        rest_api_key: str,
        client_secret: str | None = None,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._client = client
        self._key = rest_api_key
        self._secret = client_secret
        self._clock = clock

    def authorize_url(self, redirect_uri: str) -> str:
        query = {
            "client_id": self._key,
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "scope": SCOPE,
        }
        return f"{AUTHORIZE_URL}?{urlencode(query)}"

    def exchange_code(self, code: str, redirect_uri: str) -> TokenSet:
        return self._token(
            {"grant_type": "authorization_code", "code": code, "redirect_uri": redirect_uri}
        )

    def refresh(self, refresh_token: str) -> TokenSet:
        return self._token({"grant_type": "refresh_token", "refresh_token": refresh_token})

    def send_memo(self, access_token: str, text: str, *, link_url: str | None = None) -> None:
        link = {"web_url": link_url, "mobile_web_url": link_url} if link_url else {}
        template = {"object_type": "text", "text": _truncate(text), "link": link}
        body = self._post(
            MEMO_URL,
            {"template_object": json.dumps(template, ensure_ascii=False)},
            headers={"Authorization": f"Bearer {access_token}"},
        )
        if body.get("result_code") != 0:
            raise ExternalSystemError(
                f"kakao memo not sent (result_code={body.get('result_code')})"
            )

    def _token(self, form: dict[str, str]) -> TokenSet:
        form = {**form, "client_id": self._key}
        if self._secret:
            form["client_secret"] = self._secret
        body = self._post(TOKEN_URL, form)
        now = self._clock()
        try:
            refresh_ttl = body.get("refresh_token_expires_in")
            return TokenSet(
                access_token=body["access_token"],
                access_expires_at=now + timedelta(seconds=body["expires_in"]),
                refresh_token=body.get("refresh_token"),
                refresh_expires_at=now + timedelta(seconds=refresh_ttl) if refresh_ttl else None,
            )
        except (KeyError, TypeError) as error:
            raise ExternalSystemError(f"unexpected kakao token response: {error!r}") from error

    def _post(
        self, url: str, form: dict[str, str], headers: dict[str, str] | None = None
    ) -> dict[str, Any]:
        try:
            response = self._client.post(url, data=form, headers=headers)
        except httpx.TransportError as error:
            raise ExternalSystemError(f"kakao request failed: {type(error).__name__}") from error
        if response.status_code == 401:
            raise KakaoUnauthorizedError("kakao access token rejected (401)")
        try:
            body = response.json()
        except ValueError:
            body = {}
        if response.is_error:
            # 응답의 오류 코드만 남긴다. 요청 본문(토큰)은 메시지에 넣지 않는다
            code = body.get("error_code") or body.get("code") or body.get("error")
            reason = body.get("msg") or body.get("error_description") or ""
            raise ExternalSystemError(
                f"kakao {url} returned {response.status_code}: {code} {reason}"
            )
        return body
