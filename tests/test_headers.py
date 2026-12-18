import hashlib
from datetime import UTC, datetime, timedelta, timezone

from aquarea_client.constants import APP_VERSION
from aquarea_client.headers import api_key, cloud_headers, timestamp

CET_WINTER = timezone(timedelta(hours=1))
NOW = datetime(2026, 12, 18, 15, 4, 5, 987654, tzinfo=CET_WINTER)


def test_timestamp_is_the_local_wall_time_to_the_second():
    assert timestamp(NOW) == "2026-12-18 15:04:05"


def test_timestamp_defaults_to_now():
    before = datetime.now().astimezone().strftime("%Y-%m-%d %H:%M:%S")
    stamp = timestamp()
    after = datetime.now().astimezone().strftime("%Y-%m-%d %H:%M:%S")
    assert before <= stamp <= after


# Worked out once with aioaquarea's own function, which the cloud accepts
def test_api_key_as_aioaquarea_makes_it():
    assert api_key("2026-12-18 15:04:05", "token-abc") == (
        "52a49fe20cfc1acc5410b1c16f07cd7ff7648e52c6ad8d8aab95455f7549cfed3b9"
    )
    assert api_key("2026-01-01 00:00:00", "x") == (
        "00246bdb9cfc9964d6cbd2394cf4f9d3c20da613fa6bfcf890b3698d5aebf2852c9"
    )


def test_api_key_is_the_hash_with_cfc_after_nine_characters():
    millis = int(datetime(2026, 1, 1, tzinfo=UTC).timestamp() * 1000)
    text = f"Comfort Cloud521325fb2dd486bf4831b47644317fca{millis}Bearer x"
    digest = hashlib.sha256(text.encode()).hexdigest()
    key = api_key("2026-01-01 00:00:00", "x")
    assert len(key) == 67
    assert key == digest[:9] + "cfc" + digest[9:]


def test_api_key_changes_with_the_time_and_the_token():
    one = api_key("2026-01-01 00:00:00", "x")
    assert api_key("2026-01-01 00:00:01", "x") != one
    assert api_key("2026-01-01 00:00:00", "y") != one


def test_cloud_headers():
    headers = cloud_headers("token-abc", client_id="client-1", now=NOW)
    assert headers == {
        "accept": "application/json; charset=utf-8",
        "content-type": "application/json",
        "user-agent": "G-RAC",
        "x-app-name": "Comfort Cloud",
        "x-app-timestamp": "2026-12-18 15:04:05",
        "x-app-type": "1",
        "x-app-version": APP_VERSION,
        "x-cfc-api-key": api_key("2026-12-18 15:04:05", "token-abc"),
        "x-user-authorization-v2": "Bearer token-abc",
        "x-client-id": "client-1",
    }


def test_cloud_headers_without_a_client_id():
    assert "x-client-id" not in cloud_headers("token-abc", now=NOW)
    assert "x-client-id" not in cloud_headers("token-abc", client_id="", now=NOW)
