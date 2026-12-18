import aiohttp
import pytest
from fake_panasonic_id import (
    CODE,
    CSRF,
    EMAIL,
    LOGIN_STATE,
    PASSWORD,
    RESUME_STATE,
    FakePanasonicId,
    as_json,
    start,
)

from aquarea_client import InvalidAnswer, LoginRefused, RequestFailed
from aquarea_client.constants import APP_CLIENT_ID, APP_REDIRECT_URI
from aquarea_client.pkce import Pkce
from aquarea_client.signin import sign_in


async def run(fake: FakePanasonicId, pkce: Pkce | None = None):
    server = await start(fake)
    try:
        async with aiohttp.ClientSession() as session:
            base = str(server.make_url("/"))
            return await sign_in(session, EMAIL, PASSWORD, pkce=pkce, auth_base=base)
    finally:
        await server.close()


def paths(fake: FakePanasonicId) -> list[str]:
    return [path for _, path, _ in fake.seen]


async def test_signs_in_and_returns_the_code_and_verifier():
    fake = FakePanasonicId()
    pkce = Pkce()
    result = await run(fake, pkce)
    assert result.code == CODE
    assert result.verifier == pkce.verifier
    assert paths(fake) == [
        "/authorize",
        "/login",
        "/usernamepassword/login",
        "/login/callback",
        "/authorize/resume",
    ]


async def test_authorize_sends_the_challenge_not_the_verifier():
    fake = FakePanasonicId()
    pkce = Pkce()
    await run(fake, pkce)
    _, _, query = fake.seen[0]
    assert query["code_challenge"] == pkce.challenge
    assert query["code_challenge_method"] == "S256"
    assert query["state"] == pkce.state
    assert query["client_id"] == APP_CLIENT_ID
    assert query["redirect_uri"] == APP_REDIRECT_URI
    assert pkce.verifier not in str(fake.seen)


async def test_password_step_sends_the_login_state_and_csrf():
    fake = FakePanasonicId()
    await run(fake)
    _, _, body = fake.seen[2]
    assert body["username"] == EMAIL
    assert body["password"] == PASSWORD
    assert body["state"] == LOGIN_STATE
    assert body["_csrf"] == CSRF
    assert body["connection"] == "PanasonicID-Authentication"


async def test_callback_gets_the_hidden_fields_back():
    fake = FakePanasonicId()
    await run(fake)
    _, _, form = fake.seen[3]
    assert form == {"wa": "wsignin1.0", "wresult": "made-up-result", "wctx": '{"a":1}'}
    _, _, query = fake.seen[4]
    assert query == {"state": RESUME_STATE}


async def test_still_signed_in_goes_straight_to_the_code():
    fake = FakePanasonicId(signed_in=True)
    result = await run(fake)
    assert result.code == CODE
    assert paths(fake) == ["/authorize"]


async def test_wrong_password_refused_with_panasonics_words():
    body = as_json(
        {"code": "invalid_user_password", "description": "Wrong email or password."}
    )
    fake = FakePanasonicId(refuse_with=(401, body))
    with pytest.raises(LoginRefused, match="Wrong email or password"):
        await run(fake)
    assert "/login/callback" not in paths(fake)


async def test_refused_without_words():
    fake = FakePanasonicId(refuse_with=(400, "<html>no</html>"))
    with pytest.raises(LoginRefused, match="refused the email or password"):
        await run(fake)


async def test_too_many_attempts():
    fake = FakePanasonicId(refuse_with=(429, ""))
    with pytest.raises(LoginRefused, match="too many"):
        await run(fake)


async def test_password_step_failing_otherwise():
    fake = FakePanasonicId(refuse_with=(503, "down"))
    with pytest.raises(RequestFailed) as error:
        await run(fake)
    assert (error.value.what, error.value.status) == ("password", 503)


async def test_authorize_failing():
    fake = FakePanasonicId(authorize_status=500)
    with pytest.raises(RequestFailed) as error:
        await run(fake)
    assert (error.value.what, error.value.status) == ("authorize", 500)


async def test_no_csrf_cookie():
    fake = FakePanasonicId(no_csrf=True)
    with pytest.raises(InvalidAnswer, match="_csrf"):
        await run(fake)
    assert "/usernamepassword/login" not in paths(fake)


async def test_never_posts_the_result_to_another_host():
    fake = FakePanasonicId(callback_action="https://example.com/login/callback")
    with pytest.raises(InvalidAnswer, match="somewhere else"):
        await run(fake)
    assert "/login/callback" not in paths(fake)


async def test_a_code_for_another_sign_in_refused():
    fake = FakePanasonicId(wrong_state=True)
    with pytest.raises(InvalidAnswer, match="state"):
        await run(fake)


async def test_sign_in_never_shows_its_secrets():
    result = await run(FakePanasonicId())
    assert CODE not in repr(result)
    assert result.verifier not in repr(result)
