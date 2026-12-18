"""What can go wrong, as exceptions that all derive from AquareaError."""

from typing import Any

from aquarea_client.constants import CODE_APP_VERSION_TOO_OLD, CODE_TOKEN_EXPIRED


class AquareaError(Exception):
    """Anything that went wrong talking to Panasonic's cloud."""


class RequestFailed(AquareaError):
    """An answer that isn't what was expected.

    An HTTP status without one of the cloud's codes.
    """

    def __init__(self, what: str, status: int, body: str = "") -> None:
        self.what = what
        self.status = status
        self.body = body
        said = f": {body[:200]}" if body else ""
        super().__init__(f"{what}: HTTP {status}{said}")


class InvalidAnswer(AquareaError):
    """An answer that couldn't be read: not JSON, or missing what it should."""

    def __init__(self, what: str, detail: str) -> None:
        self.what = what
        self.detail = detail
        super().__init__(f"{what}: {detail}")


class LoginRefused(AquareaError):
    """Panasonic ID turned the sign-in down, usually a wrong email or password."""


class PasswordNeeded(AquareaError):
    """Signing in needs the password, and none was given."""


class RefreshRefused(AquareaError):
    """Panasonic ID wouldn't refresh the tokens; sign in again with the password."""


class InvalidWeek(AquareaError, ValueError):
    """A weekly timer that can't be sent as it is; problems says why, each."""

    def __init__(self, problems: list[str]) -> None:
        self.problems = problems
        super().__init__("; ".join(problems))


class InvalidSetting(AquareaError, ValueError):
    """A setting the unit doesn't take (out of its range, say); nothing was sent."""


class ApiError(AquareaError):
    """The cloud answered with one of its error codes."""

    def __init__(self, code: int, message: str = "") -> None:
        self.code = code
        self.message = message
        super().__init__(f"code {code}" + (f": {message}" if message else ""))

    @classmethod
    def from_answer(cls, answer: Any) -> ApiError | None:
        """The error an answer holds, as its own class; None if it holds none.

        An error answer looks like {"code": 4100, "message": "Token expires"}.
        """
        if not isinstance(answer, dict):
            return None
        code = answer.get("code")
        if isinstance(code, bool) or not isinstance(code, int):
            return None
        message = answer.get("message")
        message = message if isinstance(message, str) else ""
        kind = _KINDS.get(code, ApiError)
        return kind(code, message)


class TokenExpired(ApiError):
    """The access token has run out (code 4100); refresh it and retry once."""


class AppVersionTooOld(ApiError):
    """The cloud wants a newer app version than APP_VERSION (code 4106)."""


_KINDS: dict[int, type[ApiError]] = {
    CODE_TOKEN_EXPIRED: TokenExpired,
    CODE_APP_VERSION_TOO_OLD: AppVersionTooOld,
}
