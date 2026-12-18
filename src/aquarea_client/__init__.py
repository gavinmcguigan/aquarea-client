"""A client for Panasonic Aquarea heat pumps through Panasonic's cloud."""

from aquarea_client.errors import (
    ApiError,
    AppVersionTooOld,
    AquareaError,
    InvalidAnswer,
    InvalidSetting,
    InvalidWeek,
    LoginRefused,
    PasswordNeeded,
    RefreshRefused,
    RequestFailed,
    TokenExpired,
)

__all__ = [
    "ApiError",
    "AppVersionTooOld",
    "AquareaError",
    "InvalidAnswer",
    "InvalidSetting",
    "InvalidWeek",
    "LoginRefused",
    "PasswordNeeded",
    "RefreshRefused",
    "RequestFailed",
    "TokenExpired",
]
