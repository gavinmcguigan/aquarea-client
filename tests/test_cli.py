import functools

import pytest
from fake_cloud import FakeCloud, start
from fake_panasonic_id import EMAIL, PASSWORD

from aquarea_client import cli
from aquarea_client.session import Session
from aquarea_client.store import FileTokenStore


async def aquarea(argv, fake, capsys):
    server, base = await start(fake)
    try:
        args = cli.parser().parse_args(argv)
        make = functools.partial(Session, auth_base=base, cloud_base=base)
        code = await cli.run(args, make)
    finally:
        await server.close()
    out, err = capsys.readouterr()
    return code, out, err


@pytest.fixture
def env(monkeypatch):
    monkeypatch.setenv("AQUAREA_EMAIL", EMAIL)
    monkeypatch.setenv("AQUAREA_PASSWORD", PASSWORD)
    return monkeypatch


async def test_login_twice_the_second_from_the_store(env, tmp_path, capsys):
    store = str(tmp_path / "tokens.json")
    fake = FakeCloud()
    code, out, _ = await aquarea(["--store", store, "login"], fake, capsys)
    assert (code, out) == (0, "Logged in with the password: 2 Aquarea units.\n")
    env.delenv("AQUAREA_PASSWORD")
    code, out, _ = await aquarea(["--store", store, "login"], fake, capsys)
    assert (code, out) == (0, "Logged in with the stored tokens: 2 Aquarea units.\n")


async def test_login_never_prints_a_secret(env, tmp_path, capsys):
    _, out, err = await aquarea(
        ["--store", str(tmp_path / "t.json"), "login"], FakeCloud(), capsys
    )
    for secret in (EMAIL, PASSWORD, "access-1", "refresh-1", "client-1"):
        assert secret not in out + err


async def test_logout_forgets_the_tokens(env, tmp_path, capsys):
    store = tmp_path / "tokens.json"
    await aquarea(["--store", str(store), "login"], FakeCloud(), capsys)
    assert store.exists()
    code, out, _ = await aquarea(["--store", str(store), "logout"], FakeCloud(), capsys)
    assert (code, out) == (0, "Logged out: the stored tokens are gone.\n")
    assert not store.exists()
    assert await FileTokenStore(store).load() is None


async def test_login_without_an_email(env, tmp_path, capsys):
    env.delenv("AQUAREA_EMAIL")
    code, _, err = await aquarea(
        ["--store", str(tmp_path / "t.json"), "login"], FakeCloud(), capsys
    )
    assert code == 2
    assert "AQUAREA_EMAIL" in err


async def test_login_needing_a_password_it_hasnt_got(env, tmp_path, capsys):
    env.delenv("AQUAREA_PASSWORD")
    env.setattr("sys.stdin.isatty", lambda: False)
    code, _, err = await aquarea(
        ["--store", str(tmp_path / "t.json"), "login"], FakeCloud(), capsys
    )
    assert code == 1
    assert "PasswordNeeded" in err


async def test_login_email_from_the_option(env, tmp_path, capsys):
    env.delenv("AQUAREA_EMAIL")
    argv = ["--store", str(tmp_path / "t.json"), "login", "--email", EMAIL]
    code, _, _ = await aquarea(argv, FakeCloud(), capsys)
    assert code == 0


async def test_devices_one_line_each(env, tmp_path, capsys):
    argv = ["--store", str(tmp_path / "t.json"), "devices"]
    code, out, _ = await aquarea(argv, FakeCloud(), capsys)
    assert code == 0
    assert out == (
        "Secondary  B000000002  no tank, zones 1\n"
        "Main       B000000001  tank, zones 1\n"
    )
