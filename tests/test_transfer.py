import pytest
from fake_cloud import FakeCloud, start
from fake_panasonic_id import EMAIL
from test_session import stored

from aquarea_client import ApiError, RequestFailed, TokenExpired
from aquarea_client.session import Session

TIMER = "/remote/v1/api/data/weeklyTimer?gwid=B000000001"


async def transferring(fake, *args, **kwargs):
    server, base = await start(fake)
    try:
        async with Session(
            EMAIL, None, store=stored(), auth_base=base, cloud_base=base
        ) as session:
            return await session.transfer(*args, **kwargs)
    finally:
        await server.close()


async def test_a_get_names_the_request_in_the_body():
    fake = FakeCloud(transfers={TIMER: (200, {"weeklyTimer": {"operation": 0}})})
    answer = await transferring(fake, TIMER)
    assert answer == {"weeklyTimer": {"operation": 0}}
    assert fake.transfer_seen == [{"apiName": TIMER, "requestMethod": "GET"}]


async def test_a_post_sends_its_body():
    api = "/remote/v1/api/data/weeklyTimer"
    fake = FakeCloud(transfers={api: (200, {"result": 0})})
    answer = await transferring(fake, api, "POST", {"gwid": "B000000001"})
    assert answer == {"result": 0}
    assert fake.transfer_seen == [
        {"apiName": api, "requestMethod": "POST", "bodyParam": {"gwid": "B000000001"}}
    ]


async def test_the_clouds_error_code_raised():
    answer = {"code": 4008, "message": "Invalid request"}
    fake = FakeCloud(transfers={TIMER: (400, answer)})
    with pytest.raises(ApiError) as error:
        await transferring(fake, TIMER)
    assert (error.value.code, error.value.message) == (4008, "Invalid request")


async def test_a_refusal_without_a_code():
    answer = {"message": "Missing Authentication Token"}
    fake = FakeCloud(transfers={TIMER: (403, answer)})
    with pytest.raises(RequestFailed) as error:
        await transferring(fake, TIMER)
    assert error.value.status == 403


async def test_token_expired_comes_from_the_transfer_too():
    fake = FakeCloud(
        transfers={TIMER: (401, {"code": 4100, "message": "Token expires"})}
    )
    with pytest.raises(TokenExpired):
        await transferring(fake, TIMER)
    assert len(fake.transfer_seen) == 2  # renewed and tried once more


async def test_only_get_or_post():
    with pytest.raises(ValueError, match="GET or POST"):
        await transferring(FakeCloud(), TIMER, "DELETE")
