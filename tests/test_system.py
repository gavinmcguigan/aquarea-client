import pytest
from fake_cloud import FakeCloud, start
from fake_panasonic_id import EMAIL
from test_session import stored

from aquarea_client import InvalidAnswer
from aquarea_client.session import Session
from aquarea_client.system import SystemZone, get_system, parse_system, system_api
from examples import example


def test_a_real_system():
    s = parse_system(example("setup_system_main.json"))
    assert (s.firmware, s.name) == ("04.13.01", "Main")
    assert s.zones == (SystemZone(1, "zone1"),)
    assert s.cool_mode == 2
    assert (s.eco_heat, s.eco_cool, s.comfort_heat, s.comfort_cool) == (-5, 5, 5, -5)
    assert s.raw["timezoneId"] == 26


def test_two_zones_one_unnamed():
    s = parse_system({"zone1Flg": True, "zone2Flg": True, "zone1Name": " Floor "})
    assert s.zones == (SystemZone(1, "Floor"), SystemZone(2, "zone2"))


def test_little_known():
    s = parse_system({"a2wName": "Secondary ", "coolMode": "2"})
    assert (s.name, s.firmware, s.zones, s.cool_mode, s.eco_heat) == (
        "Secondary",
        "",
        (),
        None,
        None,
    )


def test_not_a_system():
    with pytest.raises(InvalidAnswer):
        parse_system([])


async def test_get_system_asks_for_it():
    api = system_api("B000000001")
    assert api == "/remote/v1/api/setup/system?gwid=B000000001"
    fake = FakeCloud(transfers={api: (200, example("setup_system_main.json"))})
    server, base = await start(fake)
    try:
        async with Session(
            EMAIL, None, store=stored(), auth_base=base, cloud_base=base
        ) as session:
            s = await get_system(session, "B000000001")
    finally:
        await server.close()
    assert s.firmware == "04.13.01"
