"""Where a login is kept between runs, so the password is needed only when the
refresh token has run out.

A store is anything with load, save and clear (TokenStore). The library has
two: FileTokenStore, a JSON file only you can read, and MemoryTokenStore, for
tests and for programs that keep the login themselves.
"""

import asyncio
import json
import os
import tempfile
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Protocol

from aquarea_client.tokens import Tokens

FORMAT = 1


@dataclass(frozen=True, slots=True)
class StoredLogin:
    """What's kept: whose login it is, its tokens, and Comfort Cloud's client id."""

    account: str  # the email, lower case: a login for another account is ignored
    tokens: Tokens
    client_id: str | None = None

    def to_json(self) -> dict[str, Any]:
        return {
            "format": FORMAT,
            "account": self.account,
            "access_token": self.tokens.access_token,
            "refresh_token": self.tokens.refresh_token,
            "expires_at": self.tokens.expires_at.isoformat(),
            "scope": self.tokens.scope,
            "client_id": self.client_id,
        }

    @classmethod
    def from_json(cls, data: Any) -> StoredLogin | None:
        """The login data holds; None if it's not one this version can read."""
        if not isinstance(data, dict) or data.get("format") != FORMAT:
            return None
        try:
            expires_at = datetime.fromisoformat(data["expires_at"])
            texts = [data[k] for k in ("account", "access_token", "refresh_token")]
        except KeyError, TypeError, ValueError:
            return None
        if expires_at.tzinfo is None or not all(
            isinstance(t, str) and t for t in texts
        ):
            return None
        scope, client_id = data.get("scope"), data.get("client_id")
        return cls(
            account=data["account"],
            tokens=Tokens(
                access_token=data["access_token"],
                refresh_token=data["refresh_token"],
                expires_at=expires_at,
                scope=scope if isinstance(scope, str) else "",
            ),
            client_id=client_id if isinstance(client_id, str) and client_id else None,
        )

    def __repr__(self) -> str:
        return f"StoredLogin(account=…, tokens={self.tokens!r}, client_id=…)"


class TokenStore(Protocol):
    async def load(self) -> StoredLogin | None: ...
    async def save(self, login: StoredLogin) -> None: ...
    async def clear(self) -> None: ...


class MemoryTokenStore:
    """Keeps the login in memory, for as long as the program runs."""

    def __init__(self, login: StoredLogin | None = None) -> None:
        self.login = login

    async def load(self) -> StoredLogin | None:
        return self.login

    async def save(self, login: StoredLogin) -> None:
        self.login = login

    async def clear(self) -> None:
        self.login = None


def default_path() -> Path:
    """~/.config/aquarea-client/tokens.json, or under $XDG_CONFIG_HOME if set."""
    config = os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config"
    return Path(config) / "aquarea-client" / "tokens.json"


class FileTokenStore:
    """Keeps the login in a JSON file that only you can read or write (0600),
    in a folder only you can open (0700). A file that can't be read counts as
    no login: the next login signs in with the password and writes it anew."""

    def __init__(self, path: Path | str | None = None) -> None:
        self.path = Path(path) if path is not None else default_path()

    async def load(self) -> StoredLogin | None:
        return await asyncio.to_thread(self._load)

    async def save(self, login: StoredLogin) -> None:
        await asyncio.to_thread(self._save, login)

    async def clear(self) -> None:
        await asyncio.to_thread(self.path.unlink, missing_ok=True)

    def _load(self) -> StoredLogin | None:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except OSError, ValueError:
            return None
        return StoredLogin.from_json(data)

    def _save(self, login: StoredLogin) -> None:
        folder = self.path.parent
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        # Written to a file of its own first, then put in place in one step:
        # a crash half way never leaves half a login behind
        fd, temp = tempfile.mkstemp(dir=folder, prefix=".tokens-", suffix=".json")
        try:
            os.fchmod(fd, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as file:
                json.dump(login.to_json(), file, indent=2)
                file.write("\n")
            os.replace(temp, self.path)
        except BaseException:
            Path(temp).unlink(missing_ok=True)
            raise
