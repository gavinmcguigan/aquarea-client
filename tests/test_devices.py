import pytest
from fake_cloud import FakeCloud, start
from fake_panasonic_id import EMAIL
from test_session import stored

from aquarea_client import InvalidAnswer
from aquarea_client.devices import Device, list_devices, parse_devices
from aquarea_client.session import Session
from examples import example


def test_a_real_device_list():
    main, secondary = sorted(
        parse_devices(example("device_group.json")), key=lambda d: d.id
    )
    assert (main.id, main.name, main.has_tank, main.zone_ids) == (
        "B000000001",
        "Main",
        True,
        (1,),
    )
    # Its name ends in a space in the app; the tank says it all, not dhwFlg
    assert (secondary.name, secondary.has_tank, secondary.zone_ids) == (
        "Secondary",
        False,
        (1,),
    )
    assert main.raw["tankStatus"]["temperatureNow"] == 49


def test_only_aquarea_units():
    answer = {
        "groupList": [
            {"deviceList": [{"deviceGuid": "ac", "deviceType": "1"}]},
            {"deviceIdList": [{"deviceGuid": "B1", "deviceType": "2"}]},
        ]
    }
    assert [d.id for d in parse_devices(answer)] == ["B1"]


def test_odd_entries_passed_over():
    answer = {"groupList": [None, {"deviceList": None}, {"deviceList": [None, 5]}]}
    assert parse_devices(answer) == []


def test_a_unit_with_nothing_but_its_id():
    (device,) = parse_devices(
        {"groupList": [{"deviceList": [{"deviceGuid": "B1", "deviceType": "2"}]}]}
    )
    assert device == Device("B1", "", False, (), raw={})


@pytest.mark.parametrize("answer", [None, {}, {"groupList": "x"}])
def test_not_a_device_list(answer):
    with pytest.raises(InvalidAnswer, match="groupList"):
        parse_devices(answer)


def test_a_unit_without_an_id():
    answer = {"groupList": [{"deviceList": [{"deviceType": "2"}]}]}
    with pytest.raises(InvalidAnswer, match="without an id"):
        parse_devices(answer)


def test_raw_not_shown_or_compared():
    a = Device("B1", "Main", True, (1,), raw={"x": 1})
    b = Device("B1", "Main", True, (1,), raw={"x": 2})
    assert a == b
    assert "raw" not in repr(a)


async def test_list_devices_asks_the_cloud():
    server, base = await start(FakeCloud())
    try:
        async with Session(
            EMAIL, None, store=stored(), auth_base=base, cloud_base=base
        ) as session:
            devices = await list_devices(session)
    finally:
        await server.close()
    assert [d.id for d in devices] == ["B000000002", "B000000001"]
