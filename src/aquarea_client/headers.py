"""The headers Comfort Cloud wants on every request, as the Android app sends them."""

import hashlib
from datetime import UTC, datetime

from aquarea_client.constants import (
    APP_KEY,
    APP_NAME,
    APP_TYPE,
    APP_VERSION,
    CLOUD_USER_AGENT,
)

TIMESTAMP_FORMAT = "%Y-%m-%d %H:%M:%S"


def timestamp(now: datetime | None = None) -> str:
    """The request's time, as the app writes it: local wall time, to the second."""
    now = now if now is not None else datetime.now().astimezone()
    return now.strftime(TIMESTAMP_FORMAT)


def api_key(stamp: str, access_token: str) -> str:
    """The x-cfc-api-key signature for a request sent at stamp with access_token.

    SHA-256 of the app's name, its fixed key, the timestamp in milliseconds
    (the wall time read as UTC) and "Bearer " + the token, in hex, with "cfc"
    put in after the ninth character.
    """
    wall = datetime.strptime(stamp, TIMESTAMP_FORMAT).replace(tzinfo=UTC)
    millis = str(int(wall.timestamp() * 1000))
    text = APP_NAME + APP_KEY + millis + "Bearer " + access_token
    digest = hashlib.sha256(text.encode()).hexdigest()
    return digest[:9] + "cfc" + digest[9:]


def cloud_headers(
    access_token: str,
    client_id: str | None = None,
    now: datetime | None = None,
) -> dict[str, str]:
    """Every header for one request to Comfort Cloud.

    client_id is the one /auth/v2/login gives; that request itself goes without.
    """
    stamp = timestamp(now)
    headers = {
        "accept": "application/json; charset=utf-8",
        "content-type": "application/json",
        "user-agent": CLOUD_USER_AGENT,
        "x-app-name": APP_NAME,
        "x-app-timestamp": stamp,
        "x-app-type": APP_TYPE,
        "x-app-version": APP_VERSION,
        "x-cfc-api-key": api_key(stamp, access_token),
        "x-user-authorization-v2": "Bearer " + access_token,
    }
    if client_id:
        headers["x-client-id"] = client_id
    return headers
