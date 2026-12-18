"""A small stand-in for Panasonic ID, answering in the shapes a real sign-in
gave (statuses, redirects, cookie and field names; every value made up)."""

import json
from dataclasses import dataclass, field
from urllib.parse import urlencode

from aiohttp import web
from aiohttp.test_utils import TestServer

from aquarea_client.constants import APP_REDIRECT_URI

EMAIL = "someone@example.com"
PASSWORD = "secret"
CODE = "made-up-authorisation-code"
LOGIN_STATE = "made-up-login-state"
RESUME_STATE = "made-up-resume-state"
CSRF = "made-up-csrf"


@dataclass
class FakePanasonicId:
    # Change these to make it misbehave
    signed_in: bool = False  # /authorize goes straight to the app
    refuse_with: tuple[int, str] | None = None  # the password step's status, body
    callback_action: str | None = None  # where the form posts; None: its own
    wrong_state: bool = False  # /authorize/resume hands back another state
    no_csrf: bool = False
    authorize_status: int = 302
    seen: list[tuple[str, str, dict]] = field(default_factory=list)
    app_state: str = ""

    def app(self) -> web.Application:
        app = web.Application()
        app.router.add_get("/authorize", self.authorize)
        app.router.add_get("/login", self.login)
        app.router.add_post("/usernamepassword/login", self.password)
        app.router.add_post("/login/callback", self.callback)
        app.router.add_get("/authorize/resume", self.resume)
        return app

    def to_app(self) -> str:
        state = "someone-else" if self.wrong_state else self.app_state
        return f"{APP_REDIRECT_URI}?{urlencode({'code': CODE, 'state': state})}"

    async def authorize(self, request: web.Request) -> web.Response:
        self.seen.append(("GET", "/authorize", dict(request.query)))
        self.app_state = request.query.get("state", "")
        if self.authorize_status != 302:
            return web.Response(status=self.authorize_status, text="oops")
        if self.signed_in:
            location = self.to_app()
        else:
            location = "/login?" + urlencode({"state": LOGIN_STATE, "client": "x"})
        response = web.Response(status=302, headers={"location": location})
        response.set_cookie("auth0", "a")
        return response

    async def login(self, request: web.Request) -> web.Response:
        self.seen.append(("GET", "/login", dict(request.query)))
        response = web.Response(
            text="<html>the login page</html>", content_type="text/html"
        )
        if not self.no_csrf:
            response.set_cookie("_csrf", CSRF)
        return response

    async def password(self, request: web.Request) -> web.Response:
        body = await request.json()
        self.seen.append(("POST", "/usernamepassword/login", body))
        if self.refuse_with:
            status, text = self.refuse_with
            return web.Response(status=status, text=text)
        action = self.callback_action or f"{request.url.origin()}/login/callback"
        html = (
            f'<html><form method="post" name="hiddenform" action="{action}">'
            '<input type="hidden" name="wa" value="wsignin1.0">'
            '<input type="hidden" name="wresult" value="made-up-result">'
            '<input type="hidden" name="wctx" value="{&#34;a&#34;:1}">'
            '<noscript><input type="submit" value="Continue"></noscript>'
            "</form></html>"
        )
        return web.Response(text=html, content_type="text/html")

    async def callback(self, request: web.Request) -> web.Response:
        self.seen.append(("POST", "/login/callback", dict(await request.post())))
        location = "/authorize/resume?" + urlencode({"state": RESUME_STATE})
        return web.Response(status=302, headers={"location": location})

    async def resume(self, request: web.Request) -> web.Response:
        self.seen.append(("GET", "/authorize/resume", dict(request.query)))
        return web.Response(status=302, headers={"location": self.to_app()})


async def start(fake: FakePanasonicId) -> TestServer:
    server = TestServer(fake.app())
    await server.start_server()
    return server


def as_json(text: dict) -> str:
    return json.dumps(text)
