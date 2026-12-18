import json
from datetime import UTC, datetime, timedelta

import aiohttp
import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer

from aquarea_client import (
    InvalidAnswer,
    RefreshRefused,
    RequestFailed,
    TokenExpired,
)
from aquarea_client.constants import APP_CLIENT_ID, APP_REDIRECT_URI
from aquarea_client.signin import SignIn
from aquarea_client.tokens import (
    Tokens,
    exchange_code,
    refresh,
    retry_once_on_expired,
)

NOW = datetime(2026, 12, 18, 12, 0, tzinfo=UTC)
GOOD = {
    "access_token": "access-1",
    "refresh_token": "refresh-1",
    "id_token": "id-1",
    "scope": "openid offline_access comfortcloud.control a2w.control",
    "expires_in": 86400,
    "token_type": "Bearer",
}
TOKENS = Tokens("access-0", "refresh-0", NOW + timedelta(hours=1), "openid x")


class FakeTokenEndpoint:
    def __init__(self, status: int = 200, answer: object = GOOD) -> None:
        self.status = status
        self.answer = answer
        self.seen: list[dict] = []

    async def handle(self, request: web.Request) -> web.Response:
        self.seen.append(await request.json())
        text = self.answer if isinstance(self.answer, str) else json.dumps(self.answer)
        return web.Response(status=self.status, text=text)


async def call(fake: FakeTokenEndpoint, what):
    app = web.Application()
    app.router.add_post("/oauth/token", fake.handle)
    server = TestServer(app)
    await server.start_server()
    try:
        async with aiohttp.ClientSession() as session:
            return await what(session, str(server.make_url("/")))
    finally:
        await server.close()


def exchanging(session, base):
    return exchange_code(
        session, SignIn(code="code-1", verifier="verifier-1"), auth_base=base, now=NOW
    )


def refreshing(session, base):
    return refresh(session, TOKENS, auth_base=base, now=NOW)


async def test_exchange_code_sends_the_code_and_verifier():
    fake = FakeTokenEndpoint()
    tokens = await call(fake, exchanging)
    assert fake.seen == [
        {
            "scope": "openid",
            "client_id": APP_CLIENT_ID,
            "grant_type": "authorization_code",
            "code": "code-1",
            "redirect_uri": APP_REDIRECT_URI,
            "code_verifier": "verifier-1",
        }
    ]
    assert tokens == Tokens(
        "access-1", "refresh-1", NOW + timedelta(days=1), GOOD["scope"]
    )


async def test_exchange_code_needs_a_refresh_token():
    fake = FakeTokenEndpoint(answer={**GOOD, "refresh_token": None})
    with pytest.raises(InvalidAnswer, match="refresh_token"):
        await call(fake, exchanging)


async def test_exchange_code_refused():
    fake = FakeTokenEndpoint(403, {"error": "invalid_grant"})
    with pytest.raises(RequestFailed) as error:
        await call(fake, exchanging)
    assert (error.value.what, error.value.status) == ("token", 403)


@pytest.mark.parametrize(
    ("answer", "missing"),
    [
        ("<html>", "not JSON"),
        ([1], "not a JSON object"),
        ({**GOOD, "access_token": ""}, "access_token"),
        ({**GOOD, "expires_in": None}, "expires_in"),
        ({**GOOD, "expires_in": True}, "expires_in"),
    ],
)
async def test_exchange_code_unreadable(answer, missing):
    with pytest.raises(InvalidAnswer, match=missing):
        await call(FakeTokenEndpoint(answer=answer), exchanging)


async def test_refresh_sends_the_refresh_token():
    fake = FakeTokenEndpoint()
    tokens = await call(fake, refreshing)
    assert fake.seen == [
        {
            "client_id": APP_CLIENT_ID,
            "grant_type": "refresh_token",
            "refresh_token": "refresh-0",
            "scope": "openid x",
        }
    ]
    assert tokens.access_token == "access-1"
    assert tokens.refresh_token == "refresh-1"
    assert tokens.expires_at == NOW + timedelta(days=1)


async def test_refresh_keeps_the_old_refresh_token_when_given_none():
    answer = {"access_token": "access-2", "expires_in": 60}
    tokens = await call(FakeTokenEndpoint(answer=answer), refreshing)
    assert tokens == Tokens(
        "access-2", "refresh-0", NOW + timedelta(minutes=1), "openid x"
    )


@pytest.mark.parametrize("status", [400, 401, 403])
async def test_refresh_refused_means_sign_in_again(status):
    answer = {
        "error": "invalid_grant",
        "error_description": "Unknown or invalid refresh token.",
    }
    with pytest.raises(RefreshRefused, match="Unknown or invalid refresh token"):
        await call(FakeTokenEndpoint(status, answer), refreshing)


async def test_refresh_failing_otherwise():
    with pytest.raises(RequestFailed) as error:
        await call(FakeTokenEndpoint(502, "bad gateway"), refreshing)
    assert (error.value.what, error.value.status) == ("refresh", 502)


def test_expired_a_little_before_it_runs_out():
    expires = NOW + timedelta(hours=1)
    tokens = Tokens("a", "r", expires, "")
    assert not tokens.expired(expires - timedelta(minutes=6))
    assert tokens.expired(expires - timedelta(minutes=5))
    assert tokens.expired(expires + timedelta(seconds=1))


def test_tokens_never_shown():
    text = repr(TOKENS)
    assert "access-0" not in text
    assert "refresh-0" not in text


async def test_retry_once_after_renewing():
    calls: list[str] = []

    async def request():
        calls.append("request")
        if calls.count("request") == 1:
            raise TokenExpired(4100, "Token expires")
        return "answer"

    async def renew():
        calls.append("renew")

    assert await retry_once_on_expired(request, renew) == "answer"
    assert calls == ["request", "renew", "request"]


async def test_retry_only_once():
    calls: list[str] = []

    async def request():
        calls.append("request")
        raise TokenExpired(4100, "Token expires")

    async def renew():
        calls.append("renew")

    with pytest.raises(TokenExpired):
        await retry_once_on_expired(request, renew)
    assert calls == ["request", "renew", "request"]


async def test_no_retry_without_an_expired_token():
    calls: list[str] = []

    async def request():
        calls.append("request")
        return 1

    async def renew():
        calls.append("renew")

    assert await retry_once_on_expired(request, renew) == 1
    assert calls == ["request"]
