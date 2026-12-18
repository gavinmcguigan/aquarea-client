import json
import stat
from datetime import UTC, datetime, timedelta, timezone

import pytest

from aquarea_client.store import (
    FileTokenStore,
    MemoryTokenStore,
    StoredLogin,
    default_path,
)
from aquarea_client.tokens import Tokens

EXPIRES = datetime(2026, 12, 19, 12, 0, tzinfo=UTC)
LOGIN = StoredLogin(
    account="someone@example.com",
    tokens=Tokens("access-1", "refresh-1", EXPIRES, "openid x"),
    client_id="client-1",
)


def test_round_trip_through_json():
    assert StoredLogin.from_json(LOGIN.to_json()) == LOGIN


def test_without_a_client_id():
    login = StoredLogin("a@b.c", LOGIN.tokens)
    assert StoredLogin.from_json(login.to_json()) == login


def test_expiry_keeps_its_time_zone():
    tokens = Tokens(
        "a", "r", datetime(2026, 1, 1, 9, tzinfo=timezone(timedelta(hours=1))), ""
    )
    login = StoredLogin.from_json(StoredLogin("a@b.c", tokens).to_json())
    assert login.tokens.expires_at == datetime(2026, 1, 1, 8, tzinfo=UTC)


@pytest.mark.parametrize(
    "change",
    [
        {"format": 2},
        {"format": None},
        {"account": ""},
        {"access_token": None},
        {"refresh_token": 5},
        {"expires_at": "tomorrow"},
        {"expires_at": "2026-12-19T12:00:00"},  # no time zone
        {"expires_at": None},
    ],
)
def test_unreadable_login_is_none(change):
    assert StoredLogin.from_json({**LOGIN.to_json(), **change}) is None


@pytest.mark.parametrize("data", [None, [], "x", {}])
def test_not_a_login_at_all(data):
    assert StoredLogin.from_json(data) is None


def test_a_login_never_shows_its_secrets():
    text = repr(LOGIN)
    for secret in ("access-1", "refresh-1", "client-1", "someone@example.com"):
        assert secret not in text


async def test_memory_store():
    store = MemoryTokenStore()
    assert await store.load() is None
    await store.save(LOGIN)
    assert await store.load() == LOGIN
    await store.clear()
    assert await store.load() is None


async def test_file_store_round_trip(tmp_path):
    store = FileTokenStore(tmp_path / "aquarea" / "tokens.json")
    assert await store.load() is None
    await store.save(LOGIN)
    assert await FileTokenStore(store.path).load() == LOGIN


async def test_file_only_you_can_read(tmp_path):
    store = FileTokenStore(tmp_path / "aquarea" / "tokens.json")
    await store.save(LOGIN)
    assert stat.S_IMODE(store.path.stat().st_mode) == 0o600
    assert stat.S_IMODE(store.path.parent.stat().st_mode) == 0o700


async def test_saving_again_replaces_and_leaves_nothing_behind(tmp_path):
    store = FileTokenStore(tmp_path / "tokens.json")
    await store.save(LOGIN)
    newer = StoredLogin(LOGIN.account, Tokens("access-2", "refresh-2", EXPIRES, ""))
    await store.save(newer)
    assert await store.load() == newer
    assert [p.name for p in tmp_path.iterdir()] == ["tokens.json"]


async def test_file_store_clear(tmp_path):
    store = FileTokenStore(tmp_path / "tokens.json")
    await store.save(LOGIN)
    await store.clear()
    assert not store.path.exists()
    await store.clear()  # nothing to clear is fine


@pytest.mark.parametrize("text", ["", "{", "[]", json.dumps({"format": 99})])
async def test_a_broken_file_counts_as_no_login(tmp_path, text):
    path = tmp_path / "tokens.json"
    path.write_text(text)
    assert await FileTokenStore(path).load() is None


def test_default_path(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    assert default_path() == tmp_path / "aquarea-client" / "tokens.json"
    monkeypatch.delenv("XDG_CONFIG_HOME")
    monkeypatch.setenv("HOME", str(tmp_path))
    assert default_path() == tmp_path / ".config" / "aquarea-client" / "tokens.json"
