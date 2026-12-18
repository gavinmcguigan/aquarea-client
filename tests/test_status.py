import pytest
from fake_cloud import FakeCloud, start
from fake_panasonic_id import EMAIL
from test_session import stored

from aquarea_client import ApiError, InvalidAnswer
from aquarea_client.session import Session
from aquarea_client.status import (
    Direction,
    Fault,
    Mode,
    device_status_api,
    get_status,
    parse_status,
)
from examples import example

MAIN = "B000000001"


def status(**changes):
    answer = example("status_main.json")
    answer["status"].update(changes)
    return parse_status(MAIN, answer)


def test_a_real_status():
    s = parse_status(MAIN, example("status_main.json"))
    assert s.device_id == MAIN
    assert s.live
    assert s.mode is Mode.HEAT
    assert s.direction is Direction.ZONES
    assert s.outdoor_temperature == 12
    assert s.pump_on
    assert s.quiet_mode == 1
    assert not (s.defrosting or s.force_hot_water or s.force_heater or s.holiday)
    assert s.powerful == 0
    assert s.faults == ()
    assert s.raw["serviceType"] == "STD_ADP-TAW1"


@pytest.mark.parametrize(
    ("value", "mode"),
    [
        (0, Mode.OFF),
        (99, Mode.OFF),
        (1, Mode.HEAT),
        (2, Mode.COOL),
        (3, Mode.AUTO_HEAT),
        (4, Mode.AUTO_COOL),
        (7, None),
        (None, None),
    ],
)
def test_modes(value, mode):
    assert status(operationMode=value).mode is mode


def test_heating_the_tank():
    assert status(direction=2).direction is Direction.TANK
    assert status(direction=0).direction is Direction.IDLE
    assert status(direction=9).direction is None


def test_no_outdoor_reading():
    assert status(outdoorNow=126).outdoor_temperature is None
    assert status(outdoorNow=None).outdoor_temperature is None
    assert status(outdoorNow=-3).outdoor_temperature == -3


def test_the_flags():
    s = status(
        deiceStatus=1, pumpDuty=0, forceDHW=1, forceHeater=1, holidayTimer=1, powerful=2
    )
    assert s.defrosting and s.force_hot_water and s.force_heater and s.holiday
    assert not s.pump_on
    assert s.powerful == 2


def test_faults():
    s = status(
        faultStatus=[
            {"errorCode": "H76", "errorMessage": "Indoor-control panel communication"},
            None,
        ]
    )
    assert s.faults == (Fault("H76", "Indoor-control panel communication"),)


def test_odd_values_not_trusted():
    s = status(quietMode="2", pumpDuty=True, powerful=None)
    assert (s.quiet_mode, s.pump_on, s.powerful) == (0, False, 0)


@pytest.mark.parametrize("answer", [None, {}, {"status": []}])
def test_not_a_status(answer):
    with pytest.raises(InvalidAnswer):
        parse_status(MAIN, answer)


async def fetch(fake, **kwargs):
    server, base = await start(fake)
    try:
        async with Session(
            EMAIL, None, store=stored(), auth_base=base, cloud_base=base
        ) as session:
            return await get_status(session, MAIN, **kwargs)
    finally:
        await server.close()


LIVE = device_status_api(MAIN, live=True)
STORED = device_status_api(MAIN, live=False)


def test_the_requests():
    assert LIVE == "/remote/v1/api/devices?gwid=B000000001&deviceDirect=1"
    assert STORED == "/remote/v1/api/devices?gwid=B000000001&deviceDirect=0"


async def test_live():
    fake = FakeCloud(transfers={LIVE: (200, example("status_main.json"))})
    s = await fetch(fake)
    assert s.live
    assert [t["apiName"] for t in fake.transfer_seen] == [LIVE]


async def test_stored_when_live_fails():
    fake = FakeCloud(
        transfers={
            LIVE: (400, {"code": 4008, "message": "no answer from the adaptor"}),
            STORED: (200, example("status_main.json")),
        }
    )
    s = await fetch(fake)
    assert not s.live
    assert [t["apiName"] for t in fake.transfer_seen] == [LIVE, STORED]


async def test_no_stored_when_asked_not_to():
    fake = FakeCloud(transfers={LIVE: (400, {"code": 4008, "message": "x"})})
    with pytest.raises(ApiError):
        await fetch(fake, stored_if_live_fails=False)


def test_a_real_zone_on_its_curve():
    (zone,) = parse_status(MAIN, example("status_main.json")).zones
    assert (zone.id, zone.name, zone.on, zone.temperature) == (1, "zone1", True, 32)
    assert zone.on_curve
    assert (zone.heat_target, zone.heat_range) == (2, (-5, 5))
    assert (zone.cool_target, zone.cool_range) == (7, (5, 20))
    assert (zone.eco_heat, zone.eco_cool) == (-5, 5)
    assert (zone.comfort_heat, zone.comfort_cool) == (5, -5)
    assert zone.raw["zoneSensor"] == 0


def test_the_other_units_zone_named_otherwise():
    (zone,) = parse_status("B000000002", example("status_secondary.json")).zones
    assert (zone.id, zone.name) == (1, "zone2")


def test_a_zone_heating_direct():
    answer = example("status_main.json")
    answer["status"]["zoneStatus"][0].update(heatMin=20, heatMax=55, heatSet=40)
    (zone,) = parse_status(MAIN, answer).zones
    assert not zone.on_curve
    assert (zone.heat_target, zone.heat_range) == (40, (20, 55))


def test_a_zone_off_without_a_reading():
    answer = example("status_main.json")
    answer["status"]["zoneStatus"][0].update(operationStatus=0, temperatureNow=126)
    del answer["status"]["zoneStatus"][0]["heatMax"]
    (zone,) = parse_status(MAIN, answer).zones
    assert not zone.on
    assert zone.temperature is None
    assert zone.heat_range is None and not zone.on_curve


def test_odd_zones_passed_over():
    s = status(zoneStatus=[None, {"zoneName": "no id"}, {"zoneId": 2}])
    assert [z.id for z in s.zones] == [2]
    assert status(zoneStatus=None).zones == ()


def test_a_real_tank():
    tank = parse_status(MAIN, example("status_main.json")).tank
    assert (tank.on, tank.temperature, tank.target, tank.range) == (
        True,
        49,
        48,
        (40, 65),
    )


def test_no_tank():
    assert parse_status("B000000002", example("status_secondary.json")).tank is None
    assert status(tankStatus={}).tank is None
    assert status(tankStatus=None).tank is None


def test_a_tank_off_without_a_reading():
    tank = status(tankStatus={"operationStatus": 0, "temperatureNow": 126}).tank
    assert not tank.on
    assert tank.temperature is None
    assert tank.target is None and tank.range is None
