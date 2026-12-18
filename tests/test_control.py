import json

import pytest
from aiohttp import web
from fake_cloud import FakeCloud, start
from fake_panasonic_id import EMAIL
from test_session import stored

from aquarea_client import InvalidAnswer, InvalidSetting
from aquarea_client.control import (
    DEVICES_API,
    Operation,
    ZoneUpdate,
    operation_body,
    operation_now,
    switch,
    update_operation,
)
from aquarea_client.session import Session
from aquarea_client.status import parse_status
from aquarea_client.timer import TimerMode
from examples import example

MAIN = parse_status("B000000001", example("status_main.json"))
SECONDARY = parse_status("B000000002", example("status_secondary.json"))


def status_with(base="status_main.json", device="B000000001", **changes):
    answer = example(base)
    answer["status"].update(changes)
    return parse_status(device, answer)


class ControlCloud(FakeCloud):
    def __init__(self, answer=None):
        super().__init__()
        self.answer = answer if answer is not None else {"result": 0}

    async def transfer(self, request: web.Request) -> web.Response:
        body = await request.json()
        self.transfer_seen.append(body)
        return web.Response(text=json.dumps(self.answer))

    def sent(self) -> list[dict]:
        assert all(t["apiName"] == DEVICES_API for t in self.transfer_seen)
        assert all(t["requestMethod"] == "POST" for t in self.transfer_seen)
        return [t["bodyParam"] for t in self.transfer_seen]


async def control(fake, action, *args, **kwargs):
    server, base = await start(fake)
    try:
        async with Session(
            EMAIL, None, store=stored(), auth_base=base, cloud_base=base
        ) as session:
            await action(session, *args, **kwargs)
    finally:
        await server.close()


def test_the_operation_now():
    assert operation_now(MAIN) == Operation(
        mode=TimerMode.HEAT, on=True, zones=(ZoneUpdate(1, True),), tank_on=True
    )
    assert operation_now(SECONDARY).tank_on is None


def test_auto_and_off_as_requests_number_them():
    assert operation_now(status_with(operationMode=3)).mode is TimerMode.AUTO
    assert operation_now(status_with(operationMode=4)).mode is TimerMode.AUTO
    assert operation_now(status_with(operationMode=99)).mode is TimerMode.OFF
    with pytest.raises(InvalidSetting):
        operation_now(status_with(operationMode=7))


def test_the_operation_body():
    operation = Operation(
        TimerMode.COOL, True, (ZoneUpdate(1, True, heat=None, cool=18),), False
    )
    assert operation_body("B1", operation) == {
        "gwid": "B1",
        "operationMode": 3,
        "operationStatus": 1,
        "zoneStatus": [{"zoneId": 1, "operationStatus": 1, "coolSet": 18}],
        "tankStatus": {"operationStatus": 0},
    }
    no_tank = Operation(TimerMode.HEAT, False, (ZoneUpdate(1, False),), None)
    assert "tankStatus" not in operation_body("B2", no_tank)


async def test_switch_off_keeps_the_tank():
    fake = ControlCloud()
    await control(fake, switch, MAIN, on=False)
    assert fake.sent() == [
        {
            "gwid": "B000000001",
            "operationMode": 0,
            "operationStatus": 0,
            "zoneStatus": [{"zoneId": 1, "operationStatus": 0}],
            "tankStatus": {"operationStatus": 1},
        }
    ]


async def test_switch_on_in_its_mode_or_another():
    fake = ControlCloud()
    await control(fake, switch, SECONDARY, on=True)
    await control(fake, switch, SECONDARY, on=True, mode=TimerMode.COOL)
    first, second = fake.sent()
    assert (first["operationMode"], first["operationStatus"]) == (2, 1)
    assert (second["operationMode"], second["operationStatus"]) == (3, 1)
    assert first["zoneStatus"] == [{"zoneId": 1, "operationStatus": 1}]
    assert "tankStatus" not in first


async def test_switching_on_a_unit_thats_off_needs_a_mode():
    off = status_with(operationMode=99)
    fake = ControlCloud()
    with pytest.raises(InvalidSetting, match="which mode"):
        await control(fake, switch, off, on=True)
    with pytest.raises(InvalidSetting, match="for switching on"):
        await control(fake, switch, MAIN, on=False, mode=TimerMode.HEAT)
    assert fake.transfer_seen == []


async def test_an_operation_for_zones_or_a_tank_the_unit_hasnt_got():
    fake = ControlCloud()
    with pytest.raises(InvalidSetting, match="zones"):
        await control(
            fake,
            update_operation,
            MAIN,
            Operation(TimerMode.HEAT, True, (ZoneUpdate(2, True),), True),
        )
    with pytest.raises(InvalidSetting, match="no tank"):
        await control(
            fake,
            update_operation,
            SECONDARY,
            Operation(TimerMode.HEAT, True, (ZoneUpdate(1, True),), True),
        )
    assert fake.transfer_seen == []


async def test_a_change_the_cloud_refuses():
    with pytest.raises(InvalidAnswer, match="not done"):
        await control(ControlCloud({"result": 1}), switch, MAIN, on=False)
    await control(ControlCloud({}), switch, MAIN, on=False)  # no result: fine


async def test_a_zones_heating_shift():
    from aquarea_client.control import set_zone

    fake = ControlCloud()
    await control(fake, set_zone, MAIN, 1, heat=-3)
    assert fake.sent() == [
        {
            "gwid": "B000000001",
            "operationMode": 2,
            "operationStatus": 1,
            "zoneStatus": [{"zoneId": 1, "operationStatus": 1, "heatSet": -3}],
            "tankStatus": {"operationStatus": 1},
        }
    ]


async def test_a_zone_off_switches_the_unit_off_too():
    from aquarea_client.control import set_zone

    fake = ControlCloud()
    await control(fake, set_zone, SECONDARY, 1, on=False)
    (sent,) = fake.sent()
    assert sent["operationStatus"] == 0
    assert sent["zoneStatus"] == [{"zoneId": 1, "operationStatus": 0}]


async def test_a_zones_cooling_and_water_temperature():
    from aquarea_client.control import set_zone

    answer = example("status_main.json")
    answer["status"]["zoneStatus"][0].update(heatMin=20, heatMax=55)
    direct = parse_status("B000000001", answer)
    fake = ControlCloud()
    await control(fake, set_zone, direct, 1, heat=40, cool=18)
    (sent,) = fake.sent()
    assert sent["zoneStatus"] == [
        {"zoneId": 1, "operationStatus": 1, "heatSet": 40, "coolSet": 18}
    ]


@pytest.mark.parametrize(
    ("kwargs", "says"),
    [
        ({"heat": 6}, "heating 6: it takes -5 to 5"),
        ({"cool": 25}, "cooling 25: it takes 5 to 20"),
        ({}, "nothing to change"),
    ],
)
async def test_a_zone_setting_it_doesnt_take(kwargs, says):
    from aquarea_client.control import set_zone

    fake = ControlCloud()
    with pytest.raises(InvalidSetting, match=says):
        await control(fake, set_zone, MAIN, 1, **kwargs)
    assert fake.transfer_seen == []


async def test_no_such_zone_or_range():
    from aquarea_client.control import set_zone

    fake = ControlCloud()
    with pytest.raises(InvalidSetting, match="no zone 2"):
        await control(fake, set_zone, MAIN, 2, heat=1)
    answer = example("status_main.json")
    del answer["status"]["zoneStatus"][0]["heatMin"]
    with pytest.raises(InvalidSetting, match="no heating range"):
        await control(fake, set_zone, parse_status("B1", answer), 1, heat=1)
    assert fake.transfer_seen == []


async def test_a_zone_on_while_the_unit_is_off():
    from aquarea_client.control import set_zone

    off = status_with(operationMode=99)
    fake = ControlCloud()
    with pytest.raises(InvalidSetting, match="switch it on"):
        await control(fake, set_zone, off, 1, on=True)
    assert fake.transfer_seen == []


async def test_the_tank_off():
    from aquarea_client.control import set_tank

    fake = ControlCloud()
    await control(fake, set_tank, MAIN, on=False)
    assert fake.sent() == [
        {
            "gwid": "B000000001",
            "operationMode": 2,
            "operationStatus": 1,
            "zoneStatus": [{"zoneId": 1, "operationStatus": 1}],
            "tankStatus": {"operationStatus": 0},
        }
    ]


async def test_the_tanks_temperature_alone():
    from aquarea_client.control import set_tank

    fake = ControlCloud()
    await control(fake, set_tank, MAIN, temperature=55)
    assert fake.sent() == [{"gwid": "B000000001", "tankStatus": {"heatSet": 55}}]


async def test_on_temperature_and_force_in_that_order():
    from aquarea_client.control import set_tank

    fake = ControlCloud()
    await control(fake, set_tank, MAIN, on=True, temperature=50, force=True)
    sent = fake.sent()
    assert sent[0]["tankStatus"] == {"operationStatus": 1}
    assert sent[1:] == [
        {"gwid": "B000000001", "tankStatus": {"heatSet": 50}},
        {"gwid": "B000000001", "forceDHW": 1},
    ]


async def test_forcing_kept_through_an_operation_update():
    from aquarea_client.control import set_tank

    forced = status_with(forceDHW=1)
    fake = ControlCloud()
    await control(fake, set_tank, forced, on=True)
    assert fake.sent()[-1] == {"gwid": "B000000001", "forceDHW": 1}
    fake = ControlCloud()
    await control(fake, set_tank, forced, temperature=50)  # no update: nothing to keep
    assert fake.sent() == [{"gwid": "B000000001", "tankStatus": {"heatSet": 50}}]


async def test_forcing_ended():
    from aquarea_client.control import set_tank

    fake = ControlCloud()
    await control(fake, set_tank, status_with(forceDHW=1), force=False)
    assert fake.sent() == [{"gwid": "B000000001", "forceDHW": 0}]


@pytest.mark.parametrize(
    ("status", "kwargs", "says"),
    [
        (SECONDARY, {"on": True}, "no tank"),
        (MAIN, {"temperature": 70}, "tank 70 °C: it takes 40 to 65"),
        (MAIN, {"temperature": 39}, "it takes 40 to 65"),
        (MAIN, {}, "nothing to change"),
    ],
)
async def test_a_tank_setting_it_doesnt_take(status, kwargs, says):
    from aquarea_client.control import set_tank

    fake = ControlCloud()
    with pytest.raises(InvalidSetting, match=says):
        await control(fake, set_tank, status, **kwargs)
    assert fake.transfer_seen == []
