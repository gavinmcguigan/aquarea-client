from datetime import UTC, datetime, timedelta

import pytest
from fake_cloud import FakeCloud, start
from fake_panasonic_id import EMAIL, PASSWORD

from aquarea_client import AppVersionTooOld, PasswordNeeded, TokenExpired
from aquarea_client.session import LoggedIn, Session
from aquarea_client.store import MemoryTokenStore, StoredLogin
from aquarea_client.tokens import Tokens

LATER = datetime.now(UTC) + timedelta(hours=12)
GONE = datetime.now(UTC) - timedelta(minutes=1)
SIGN_IN = ["/authorize", "/login", "/usernamepassword/login", "/login/callback"]


def stored(expires_at=LATER, account=EMAIL, client_id="client-0"):
    tokens = Tokens("access-0", "refresh-0", expires_at, "openid")
    return MemoryTokenStore(StoredLogin(account, tokens, client_id))


class Asked:
    """A password function that counts how often it's asked."""

    def __init__(self, password=PASSWORD):
        self.password, self.times = password, 0

    def __call__(self):
        self.times += 1
        return self.password


async def logged_in(fake, store, password=PASSWORD, *, devices=False):
    server, base = await start(fake)
    try:
        async with Session(
            EMAIL, password, store=store, auth_base=base, cloud_base=base
        ) as session:
            how = await session.login()
            found = await session.aquarea_devices() if devices else None
            return how, found
    finally:
        await server.close()


async def test_first_login_signs_in_and_keeps_it():
    fake, store = FakeCloud(), MemoryTokenStore()
    how, _ = await logged_in(fake, store)
    assert how is LoggedIn.SIGNED_IN
    assert fake.paths()[:4] == SIGN_IN
    login = store.login
    assert login.account == EMAIL
    assert login.tokens.access_token == "access-1"
    assert login.client_id == "client-1"


async def test_the_client_id_asked_without_one():
    fake = FakeCloud()
    await logged_in(fake, MemoryTokenStore())
    path, headers = fake.cloud_seen[0]
    assert path == "/auth/v2/login"
    assert headers["x-user-authorization-v2"] == "Bearer access-1"
    assert "x-client-id" not in {k.lower() for k in headers}


async def test_good_stored_tokens_need_nothing_else():
    fake, store, asked = FakeCloud(), stored(), Asked()
    how, _ = await logged_in(fake, store, asked)
    assert how is LoggedIn.STORED
    assert fake.seen == [] and fake.token_seen == [] and fake.cloud_seen == []
    assert asked.times == 0


async def test_expired_stored_tokens_refreshed_without_the_password():
    fake, store, asked = FakeCloud(), stored(GONE), Asked()
    how, _ = await logged_in(fake, store, asked)
    assert how is LoggedIn.REFRESHED
    assert fake.token_seen == [
        {
            "client_id": fake.token_seen[0]["client_id"],
            "grant_type": "refresh_token",
            "refresh_token": "refresh-0",
            "scope": "openid",
        }
    ]
    assert asked.times == 0
    assert store.login.tokens.access_token == "access-1"
    assert store.login.client_id == "client-0"  # kept


async def test_refresh_refused_signs_in_again():
    fake, store, asked = FakeCloud(refusing_refresh=True), stored(GONE), Asked()
    how, _ = await logged_in(fake, store, asked)
    assert how is LoggedIn.SIGNED_IN
    assert asked.times == 1
    assert store.login.tokens.refresh_token == "refresh-1"


async def test_another_accounts_login_ignored():
    fake, store = FakeCloud(), stored(account="someone-else@example.com")
    how, _ = await logged_in(fake, store)
    assert how is LoggedIn.SIGNED_IN
    assert store.login.account == EMAIL


async def test_the_email_matched_whatever_its_case():
    fake, store = FakeCloud(), stored()
    server, base = await start(fake)
    try:
        async with Session(
            "  SomeOne@Example.com ", None, store=store, auth_base=base, cloud_base=base
        ) as session:
            assert await session.login() is LoggedIn.STORED
    finally:
        await server.close()


async def test_a_stored_login_without_a_client_id_gets_one():
    fake, store = FakeCloud(), stored(client_id=None)
    how, _ = await logged_in(fake, store)
    assert how is LoggedIn.STORED
    assert store.login.client_id == "client-1"


async def test_signing_in_without_a_password():
    with pytest.raises(PasswordNeeded):
        await logged_in(FakeCloud(), MemoryTokenStore(), None)
    with pytest.raises(PasswordNeeded):
        await logged_in(FakeCloud(), MemoryTokenStore(), Asked(""))


async def test_app_version_too_old_said_so():
    fake = FakeCloud(client_id_answer=(401, {"code": 4106, "message": "old"}))
    with pytest.raises(AppVersionTooOld):
        await logged_in(fake, MemoryTokenStore())


async def test_aquarea_devices_only():
    _, devices = await logged_in(FakeCloud(), stored(), devices=True)
    assert [d["deviceGuid"] for d in devices] == ["B000000001", "B000000002"]


async def test_requests_carry_the_token_and_client_id():
    fake = FakeCloud()
    await logged_in(fake, stored(), devices=True)
    path, headers = fake.cloud_seen[-1]
    assert path == "/device/group"
    assert headers["x-user-authorization-v2"] == "Bearer access-0"
    assert headers["x-client-id"] == "client-0"
    assert headers["x-cfc-api-key"]


async def test_token_expired_renewed_and_retried_once():
    fake, store = FakeCloud(expired_answers=1), stored()
    _, devices = await logged_in(fake, store, devices=True)
    assert len(devices) == 2
    assert [p for p, _ in fake.cloud_seen] == ["/device/group", "/device/group"]
    assert fake.cloud_seen[-1][1]["x-user-authorization-v2"] == "Bearer access-1"
    assert store.login.tokens.access_token == "access-1"  # kept


async def test_token_expired_twice_given_up():
    fake = FakeCloud(expired_answers=2)
    with pytest.raises(TokenExpired):
        await logged_in(fake, stored(), devices=True)


async def test_a_session_never_shows_its_login():
    async with Session(EMAIL, PASSWORD) as session:
        assert EMAIL not in repr(session) and PASSWORD not in repr(session)
