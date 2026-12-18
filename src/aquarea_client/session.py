"""A logged-in session with Comfort Cloud: the login kept, renewed and used.

    async with Session(email, password, store=FileTokenStore()) as session:
        how = await session.login()
        devices = await session.aquarea_devices()

A login starts from the store. Expired tokens are refreshed; only when there
are none, or Panasonic ID refuses the refresh, does it sign in with the
password. Every new login is saved back to the store.
"""

import asyncio
from collections.abc import Callable
from enum import StrEnum
from typing import Any, Self

import aiohttp

from aquarea_client.constants import (
    AUTH_BASE,
    CLOUD_BASE,
    CLOUD_DEVICE_GROUPS_PATH,
    CLOUD_TRANSFER_PATH,
)
from aquarea_client.errors import (
    ApiError,
    InvalidAnswer,
    PasswordNeeded,
    RefreshRefused,
    RequestFailed,
)
from aquarea_client.headers import cloud_headers
from aquarea_client.signin import sign_in
from aquarea_client.store import MemoryTokenStore, StoredLogin, TokenStore
from aquarea_client.tokens import exchange_code, refresh, retry_once_on_expired

AQUAREA_DEVICE_TYPE = "2"


class LoggedIn(StrEnum):
    """How a login came about."""

    STORED = "stored"  # the stored tokens were still good
    REFRESHED = "refreshed"  # the stored tokens were refreshed
    SIGNED_IN = "signed in"  # signed in with the password


class Session:
    def __init__(
        self,
        email: str,
        password: str | Callable[[], str] | None = None,
        *,
        store: TokenStore | None = None,
        http: aiohttp.ClientSession | None = None,
        auth_base: str = AUTH_BASE,
        cloud_base: str = CLOUD_BASE,
    ) -> None:
        """password may be a function, asked only if signing in needs it.
        auth_base and cloud_base are only changed by the tests."""
        self._account = email.strip().lower()
        self._email = email.strip()
        self._password = password
        self.store: TokenStore = store if store is not None else MemoryTokenStore()
        self._http = http
        self._own_http = http is None
        self._auth_base = auth_base.rstrip("/")
        self._cloud_base = cloud_base.rstrip("/")
        self._login: StoredLogin | None = None
        self._lock = asyncio.Lock()

    async def __aenter__(self) -> Self:
        if self._http is None:
            self._http = aiohttp.ClientSession()
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self.close()

    async def close(self) -> None:
        if self._own_http and self._http is not None:
            await self._http.close()
            self._http = None

    @property
    def http(self) -> aiohttp.ClientSession:
        if self._http is None:
            raise RuntimeError("use the session with 'async with'")
        return self._http

    def __repr__(self) -> str:
        return f"Session(logged_in={self._login is not None})"

    # The login

    async def login(self) -> LoggedIn:
        """Log in, from the store if it can; returns how."""
        async with self._lock:
            stored = await self.store.load()
            if stored is not None and stored.account != self._account:
                stored = None  # another account's
            how = LoggedIn.STORED
            if stored is not None and stored.tokens.expired():
                try:
                    tokens = await refresh(
                        self.http, stored.tokens, auth_base=self._auth_base
                    )
                except RefreshRefused:
                    stored = None
                else:
                    stored = StoredLogin(self._account, tokens, stored.client_id)
                    how = LoggedIn.REFRESHED
            if stored is None:
                stored = await self._sign_in()
                how = LoggedIn.SIGNED_IN
            changed = how != LoggedIn.STORED
            if stored.client_id is None:
                stored = StoredLogin(
                    self._account, stored.tokens, await self._client_id(stored)
                )
                changed = True
            if changed:
                await self.store.save(stored)
            self._login = stored
            return how

    async def _sign_in(self) -> StoredLogin:
        password = self._password() if callable(self._password) else self._password
        if not password:
            raise PasswordNeeded("signing in to Panasonic ID needs the password")
        result = await sign_in(
            self.http, self._email, password, auth_base=self._auth_base
        )
        tokens = await exchange_code(self.http, result, auth_base=self._auth_base)
        return StoredLogin(self._account, tokens)

    async def _client_id(self, login: StoredLogin) -> str:
        """Comfort Cloud's id for this login, which every later request carries."""
        answer = await self._send(
            "POST", "/auth/v2/login", {"language": 0}, login, client_id=False
        )
        client_id = answer.get("clientId") if isinstance(answer, dict) else None
        if not isinstance(client_id, str) or not client_id:
            raise InvalidAnswer("client id", "no clientId")
        return client_id

    async def _renew(self) -> None:
        """New tokens after the cloud said they'd run out (code 4100)."""
        async with self._lock:
            login = self._login
            if login is None:
                raise RuntimeError("not logged in")
            try:
                tokens = await refresh(
                    self.http, login.tokens, auth_base=self._auth_base
                )
                login = StoredLogin(self._account, tokens, login.client_id)
            except RefreshRefused:
                login = await self._sign_in()
                login = StoredLogin(
                    self._account, login.tokens, await self._client_id(login)
                )
            await self.store.save(login)
            self._login = login

    # Requests

    async def request(self, method: str, path: str, body: Any = None) -> Any:
        """One request to Comfort Cloud, logged in; its JSON answer.

        Logs in first if needed and renews tokens about to run out. If the
        cloud still says the token has run out, renews and retries once.
        """
        if self._login is None or self._login.tokens.expired():
            await self.login()

        async def send() -> Any:
            assert self._login is not None
            return await self._send(method, path, body, self._login)

        return await retry_once_on_expired(send, self._renew)

    async def _send(
        self,
        method: str,
        path: str,
        body: Any,
        login: StoredLogin,
        *,
        client_id: bool = True,
    ) -> Any:
        headers = cloud_headers(
            login.tokens.access_token, login.client_id if client_id else None
        )
        async with self.http.request(
            method,
            f"{self._cloud_base}/{path.lstrip('/')}",
            json=body,
            headers=headers,
            allow_redirects=False,
        ) as response:
            text = await response.text()
            try:
                answer = await response.json(content_type=None)
            except ValueError:
                answer = None
            if response.status != 200:
                raise ApiError.from_answer(answer) or RequestFailed(
                    path, response.status, text
                )
        if answer is None:
            raise InvalidAnswer(path, "not JSON")
        return answer

    async def transfer(
        self, api_name: str, method: str = "GET", body: dict[str, Any] | None = None
    ) -> Any:
        """One Aquarea request, by its real name, through the cloud's transfer route.

        api_name is the request's path with its query, e.g.
        "/remote/v1/api/data/weeklyTimer?gwid=B000000001"; method its own
        method, GET or POST; body what a POST sends.
        """
        if method not in ("GET", "POST"):
            raise ValueError(f"method must be GET or POST, not {method!r}")
        payload: dict[str, Any] = {"apiName": api_name, "requestMethod": method}
        if body is not None:
            payload["bodyParam"] = body
        return await self.request("POST", CLOUD_TRANSFER_PATH, payload)

    async def aquarea_devices(self) -> list[dict[str, Any]]:
        """The account's Aquarea units, as the cloud lists them."""
        answer = await self.request("GET", CLOUD_DEVICE_GROUPS_PATH)
        groups = answer.get("groupList") if isinstance(answer, dict) else None
        if not isinstance(groups, list):
            raise InvalidAnswer(CLOUD_DEVICE_GROUPS_PATH, "no groupList")
        devices = []
        for group in groups:
            if not isinstance(group, dict):
                continue
            for device in group.get("deviceList") or group.get("deviceIdList") or []:
                if (
                    isinstance(device, dict)
                    and device.get("deviceType") == AQUAREA_DEVICE_TYPE
                ):
                    devices.append(device)
        return devices
