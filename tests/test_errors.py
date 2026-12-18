import pytest

from aquarea_client import (
    ApiError,
    AppVersionTooOld,
    AquareaError,
    InvalidAnswer,
    LoginRefused,
    RequestFailed,
    TokenExpired,
)


def test_token_expired_from_its_code():
    error = ApiError.from_answer({"code": 4100, "message": "Token expires"})
    assert type(error) is TokenExpired
    assert error.code == 4100
    assert str(error) == "code 4100: Token expires"


def test_app_version_too_old_from_its_code():
    assert (
        type(ApiError.from_answer({"code": 4106, "message": "x"})) is AppVersionTooOld
    )


def test_any_other_code_a_plain_api_error():
    error = ApiError.from_answer({"code": 4008, "message": "Invalid request"})
    assert type(error) is ApiError
    assert (error.code, error.message) == (4008, "Invalid request")


def test_a_code_without_message():
    error = ApiError.from_answer({"code": 4100})
    assert error.message == ""
    assert str(error) == "code 4100"


@pytest.mark.parametrize(
    "answer",
    [
        None,
        [],
        "4100",
        {},
        {"result": 0},
        {"code": "4100"},
        {"code": True},
        {"code": None},
    ],
)
def test_no_error_in_an_ordinary_answer(answer):
    assert ApiError.from_answer(answer) is None


def test_a_message_that_isnt_text_ignored():
    assert ApiError.from_answer({"code": 4100, "message": {"x": 1}}).message == ""


def test_every_error_an_aquarea_error():
    for error in (
        RequestFailed("login", 500, "oops"),
        InvalidAnswer("login", "not JSON"),
        LoginRefused("wrong password"),
        ApiError(1),
        TokenExpired(4100),
        AppVersionTooOld(4106),
    ):
        assert isinstance(error, AquareaError)


def test_request_failed_says_what_and_shortens_the_body():
    error = RequestFailed("weekly timer", 502, "x" * 500)
    assert error.status == 502
    assert str(error) == "weekly timer: HTTP 502: " + "x" * 200
    assert str(RequestFailed("login", 403)) == "login: HTTP 403"
