"""Signing in to Panasonic ID, the first half of the login: email and password in,
an authorisation code out.

The steps, as the Android app's sign-in library takes them:

1. GET /authorize with the PKCE challenge. Panasonic ID redirects to /login,
   or, if the session's cookies are still signed in, straight to the app with
   a code.
2. GET /login, which sets the _csrf cookie.
3. POST /usernamepassword/login with the email and password. The answer is a
   page with a form of hidden fields (wa, wresult, wctx) to post back.
4. POST that form to /login/callback, which redirects to /authorize/resume.
5. GET /authorize/resume, which redirects to the app's address with the code
   and the state we started with.

The code is then swapped for tokens, with the PKCE verifier (see tokens.py).
"""

import json
from dataclasses import dataclass
from html.parser import HTMLParser
from urllib.parse import parse_qs, urljoin, urlsplit

import aiohttp

from aquarea_client.constants import (
    APP_AUDIENCE,
    APP_CLIENT_ID,
    APP_REDIRECT_URI,
    APP_SCOPE,
    AUTH0_CLIENT,
    AUTH_API_USER_AGENT,
    AUTH_BASE,
    AUTH_BROWSER_USER_AGENT,
)
from aquarea_client.errors import InvalidAnswer, LoginRefused, RequestFailed
from aquarea_client.pkce import Pkce

TENANT = "pdpauthglb-a1"
CONNECTION = "PanasonicID-Authentication"
# Statuses with which the password step turns a sign-in down
REFUSED = {400, 401, 403, 429}


@dataclass(frozen=True, slots=True)
class SignIn:
    """What a sign-in gives: the authorisation code and the verifier to swap it."""

    code: str
    verifier: str

    def __repr__(self) -> str:
        return "SignIn(code=…, verifier=…)"


class _HiddenForm(HTMLParser):
    """The first form's action and its hidden fields."""

    def __init__(self) -> None:
        super().__init__()
        self.action: str | None = None
        self.fields: dict[str, str] = {}

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        a = dict(attrs)
        if tag == "form" and self.action is None:
            self.action = a.get("action") or ""
        elif tag == "input" and a.get("type") == "hidden" and a.get("name"):
            self.fields[a["name"] or ""] = a.get("value") or ""


def _query(url: str, name: str) -> str | None:
    values = parse_qs(urlsplit(url).query).get(name)
    return values[0] if values else None


async def _expect(response: aiohttp.ClientResponse, step: str, status: int) -> str:
    body = await response.text()
    if response.status != status:
        raise RequestFailed(step, response.status, body)
    return body


def _location(response: aiohttp.ClientResponse, step: str) -> str:
    location = response.headers.get("location")
    if not location:
        raise InvalidAnswer(step, "a redirect without a location")
    return location


def _code(location: str, pkce: Pkce, step: str) -> SignIn:
    if _query(location, "state") != pkce.state:
        raise InvalidAnswer(step, "the state that came back isn't the one sent")
    code = _query(location, "code")
    if not code:
        raise InvalidAnswer(step, "the redirect to the app holds no code")
    return SignIn(code=code, verifier=pkce.verifier)


def _refusal(status: int, body: str) -> LoginRefused:
    if status == 429:
        return LoginRefused("too many sign-in attempts; wait before trying again")
    try:
        answer = json.loads(body)
    except ValueError:
        answer = None
    if isinstance(answer, dict):
        for key in ("description", "message", "error"):
            if isinstance(answer.get(key), str) and answer[key]:
                return LoginRefused(answer[key])
    return LoginRefused("Panasonic ID refused the email or password")


async def sign_in(
    session: aiohttp.ClientSession,
    email: str,
    password: str,
    *,
    pkce: Pkce | None = None,
    auth_base: str = AUTH_BASE,
) -> SignIn:
    """Sign in to Panasonic ID and return the authorisation code.

    session keeps Panasonic ID's cookies between the steps; a fresh one asks
    for the password every time. auth_base is only changed by the tests.
    """
    pkce = pkce or Pkce()
    base = auth_base.rstrip("/")

    # 1. Authorize
    async with session.get(
        f"{base}/authorize",
        params={
            "scope": APP_SCOPE,
            "audience": APP_AUDIENCE,
            "protocol": "oauth2",
            "response_type": "code",
            "code_challenge": pkce.challenge,
            "code_challenge_method": "S256",
            "auth0Client": AUTH0_CLIENT,
            "client_id": APP_CLIENT_ID,
            "redirect_uri": APP_REDIRECT_URI,
            "state": pkce.state,
        },
        headers={"user-agent": AUTH_API_USER_AGENT},
        allow_redirects=False,
    ) as response:
        await _expect(response, "authorize", 302)
        location = _location(response, "authorize")
    if location.startswith(APP_REDIRECT_URI):
        return _code(location, pkce, "authorize")  # still signed in
    login_state = _query(location, "state")
    if not login_state:
        raise InvalidAnswer("authorize", "the login redirect holds no state")

    # 2. The login page, for its _csrf cookie
    async with session.get(urljoin(base + "/", location), allow_redirects=False) as r:
        await _expect(r, "login page", 200)
        csrf = r.cookies.get("_csrf")
    if csrf is None or not csrf.value:
        raise InvalidAnswer("login page", "no _csrf cookie")

    # 3. The email and password
    async with session.post(
        f"{base}/usernamepassword/login",
        json={
            "client_id": APP_CLIENT_ID,
            "redirect_uri": APP_REDIRECT_URI,
            "tenant": TENANT,
            "response_type": "code",
            "scope": APP_SCOPE,
            "audience": APP_AUDIENCE,
            "_csrf": csrf.value,
            "state": login_state,
            "_intstate": "deprecated",
            "username": email,
            "password": password,
            "lang": "en",
            "connection": CONNECTION,
        },
        headers={"Auth0-Client": AUTH0_CLIENT, "user-agent": AUTH_API_USER_AGENT},
        allow_redirects=False,
    ) as response:
        body = await response.text()
        if response.status in REFUSED:
            raise _refusal(response.status, body)
        if response.status != 200:
            raise RequestFailed("password", response.status, body)
    form = _HiddenForm()
    form.feed(body)
    if not form.fields:
        raise InvalidAnswer("password", "no form to post back")
    action = urljoin(base + "/", form.action or "/login/callback")
    if urlsplit(action).netloc != urlsplit(base).netloc:
        # The form holds the signed-in result: only ever back to Panasonic ID
        raise InvalidAnswer("password", "the form posts somewhere else")

    # 4. The callback
    async with session.post(
        action,
        data=form.fields,
        headers={
            "content-type": "application/x-www-form-urlencoded",
            "user-agent": AUTH_BROWSER_USER_AGENT,
        },
        allow_redirects=False,
    ) as response:
        await _expect(response, "callback", 302)
        location = _location(response, "callback")

    # 5. Resume, which hands the code to the app
    async with session.get(
        urljoin(base + "/", location), allow_redirects=False
    ) as response:
        await _expect(response, "resume", 302)
        location = _location(response, "resume")
    if not location.startswith(APP_REDIRECT_URI):
        raise InvalidAnswer("resume", "the last redirect isn't to the app")
    return _code(location, pkce, "resume")
