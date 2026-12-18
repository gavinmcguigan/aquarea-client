"""Tokens, the second half of the login: the code from signin.py swapped for an
access token and a refresh token, refreshed before the access token runs out.
"""

import json
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta

import aiohttp

from aquarea_client.constants import (
    APP_CLIENT_ID,
    APP_REDIRECT_URI,
    AUTH0_CLIENT,
    AUTH_API_USER_AGENT,
    AUTH_BASE,
)
from aquarea_client.errors import (
    InvalidAnswer,
    RefreshRefused,
    RequestFailed,
    TokenExpired,
)
from aquarea_client.signin import SignIn

# Refreshed this long before it runs out, so a request never starts on a token
# that dies on the way
MARGIN = timedelta(minutes=5)
# Statuses with which Panasonic ID turns a refresh token down
REFUSED = {400, 401, 403}


@dataclass(frozen=True, slots=True)
class Tokens:
    access_token: str
    refresh_token: str
    expires_at: datetime  # when the access token runs out, in UTC
    scope: str

    def expired(self, now: datetime | None = None) -> bool:
        """Whether the access token has run out, or will within MARGIN."""
        now = now if now is not None else datetime.now(UTC)
        return now >= self.expires_at - MARGIN

    def __repr__(self) -> str:
        return f"Tokens(access_token=…, refresh_token=…, expires_at={self.expires_at})"


def _headers() -> dict[str, str]:
    return {"Auth0-Client": AUTH0_CLIENT, "user-agent": AUTH_API_USER_AGENT}


def _read(step: str, body: str, sent_at: datetime) -> dict:
    try:
        answer = json.loads(body)
    except ValueError:
        raise InvalidAnswer(step, "not JSON") from None
    if not isinstance(answer, dict):
        raise InvalidAnswer(step, "not a JSON object")
    if not isinstance(answer.get("access_token"), str) or not answer["access_token"]:
        raise InvalidAnswer(step, "no access_token")
    expires_in = answer.get("expires_in")
    if isinstance(expires_in, bool) or not isinstance(expires_in, int | float):
        raise InvalidAnswer(step, "no expires_in")
    # Counted from when the request was sent, so it's never later than the truth
    answer["expires_at"] = sent_at + timedelta(seconds=expires_in)
    return answer


async def exchange_code(
    session: aiohttp.ClientSession,
    sign_in: SignIn,
    *,
    auth_base: str = AUTH_BASE,
    now: datetime | None = None,
) -> Tokens:
    """Swap a sign-in's code for tokens, proving it with the PKCE verifier."""
    sent_at = now if now is not None else datetime.now(UTC)
    async with session.post(
        f"{auth_base.rstrip('/')}/oauth/token",
        json={
            "scope": "openid",
            "client_id": APP_CLIENT_ID,
            "grant_type": "authorization_code",
            "code": sign_in.code,
            "redirect_uri": APP_REDIRECT_URI,
            "code_verifier": sign_in.verifier,
        },
        headers=_headers(),
        allow_redirects=False,
    ) as response:
        body = await response.text()
        if response.status != 200:
            raise RequestFailed("token", response.status, body)
    answer = _read("token", body, sent_at)
    if not _text(answer, "refresh_token"):
        raise InvalidAnswer("token", "no refresh_token")
    return Tokens(
        access_token=answer["access_token"],
        refresh_token=answer["refresh_token"],
        expires_at=answer["expires_at"],
        scope=_text(answer, "scope"),
    )


async def refresh(
    session: aiohttp.ClientSession,
    tokens: Tokens,
    *,
    auth_base: str = AUTH_BASE,
    now: datetime | None = None,
) -> Tokens:
    """New tokens from the refresh token, without the password.

    Raises RefreshRefused when Panasonic ID won't (the refresh token has run
    out or been revoked): then sign in again.
    """
    sent_at = now if now is not None else datetime.now(UTC)
    payload = {
        "client_id": APP_CLIENT_ID,
        "grant_type": "refresh_token",
        "refresh_token": tokens.refresh_token,
    }
    if tokens.scope:
        payload["scope"] = tokens.scope
    async with session.post(
        f"{auth_base.rstrip('/')}/oauth/token",
        json=payload,
        headers=_headers(),
        allow_redirects=False,
    ) as response:
        body = await response.text()
        if response.status in REFUSED:
            raise RefreshRefused(_description(body))
        if response.status != 200:
            raise RequestFailed("refresh", response.status, body)
    answer = _read("refresh", body, sent_at)
    # Panasonic ID may hand out a new refresh token, or keep the old one
    return replace(
        tokens,
        access_token=answer["access_token"],
        refresh_token=_text(answer, "refresh_token") or tokens.refresh_token,
        expires_at=answer["expires_at"],
        scope=_text(answer, "scope") or tokens.scope,
    )


def _text(answer: dict, key: str) -> str:
    """answer[key] if it's text, else ""."""
    value = answer.get(key)
    return value if isinstance(value, str) else ""


def _description(body: str) -> str:
    try:
        answer = json.loads(body)
    except ValueError:
        answer = None
    if isinstance(answer, dict):
        for key in ("error_description", "error"):
            if isinstance(answer.get(key), str) and answer[key]:
                return answer[key]
    return "the refresh token was refused"


async def retry_once_on_expired[T](
    request: Callable[[], Awaitable[T]],
    renew: Callable[[], Awaitable[object]],
) -> T:
    """Make a request; if the cloud says the token has run out (code 4100),
    renew it and make the request once more. A second 4100 is raised."""
    try:
        return await request()
    except TokenExpired:
        await renew()
        return await request()
