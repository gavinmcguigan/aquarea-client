from datetime import time

import pytest
from fake_cloud import FakeCloud, start
from fake_panasonic_id import EMAIL
from test_session import stored

from aquarea_client import InvalidAnswer
from aquarea_client.session import Session
from aquarea_client.timer import (
    Ranges,
    SlotZone,
    TimerMode,
    ZoneRange,
    get_week,
    parse_slot,
    parse_week,
    weekly_timer_api,
)
from examples import example


def test_a_real_week_with_a_tank():
    week = parse_week(example("weekly_timer_main.json"))
    assert not week.on
    assert len(week.days) == 7
    first, tank, last = week.days[0]
    assert first.start == time(11, 0)
    assert first.mode is TimerMode.HEAT
    assert first.zones == (SlotZone(1, True, 2, 7),)
    assert (first.tank_on, first.tank_temperature) == (False, None)  # 99: as it is
    assert (tank.start, tank.tank_on, tank.tank_temperature) == (time(13, 30), True, 46)
    assert (last.start, last.zones[0].heat) == (time(16, 0), 0)


def test_a_real_week_without_a_tank():
    week = parse_week(example("weekly_timer_secondary.json"))
    first = week.days[0][0]
    assert first.tank_on is None and first.tank_temperature is None
    assert [s.start for s in week.days[0]] == [time(11, 0), time(16, 0)]


def test_the_ranges():
    week = parse_week(example("weekly_timer_main.json"))
    assert week.ranges == Ranges(
        zones=(ZoneRange(1, (-5, 5), (5, 20)), ZoneRange(2, (-5, 5), (-5, 5))),
        tank=(40, 65),
    )


def test_two_zones_and_other_modes():
    slot = parse_slot(
        {
            "startTime": "06:05",
            "mode": 3,
            "zone1OnOff": 0,
            "zone2OnOff": 1,
            "zone2Cool": 18,
        }
    )
    assert slot.start == time(6, 5)
    assert slot.mode is TimerMode.COOL
    assert slot.zones == (SlotZone(1, False, None, None), SlotZone(2, True, None, 18))
    assert parse_slot({"startTime": "00:00", "mode": 5}).mode is None


@pytest.mark.parametrize("start", [None, "25:00", "noon", "1130"])
def test_a_start_time_it_cant_read(start):
    with pytest.raises(InvalidAnswer, match="start time"):
        parse_slot({"startTime": start, "mode": 2})


@pytest.mark.parametrize(
    ("answer", "says"),
    [
        (None, "no weeklyTimer"),
        ({"weeklyTimer": {"timer": []}}, "seven days"),
        ({"weeklyTimer": {"timer": [{}] * 7}}, "patternList"),
    ],
)
def test_not_a_week(answer, says):
    with pytest.raises(InvalidAnswer, match=says):
        parse_week(answer)


def test_a_week_on_with_empty_days_and_no_ranges():
    week = parse_week(
        {"weeklyTimer": {"operation": 1, "timer": [{"patternList": [{}] * 6}] * 7}}
    )
    assert week.on
    assert week.days == ((),) * 7
    assert week.ranges is None


async def test_get_week_asks_for_the_units_timer():
    api = weekly_timer_api("B000000001")
    assert api == "/remote/v1/api/data/weeklyTimer?gwid=B000000001"
    fake = FakeCloud(transfers={api: (200, example("weekly_timer_main.json"))})
    server, base = await start(fake)
    try:
        async with Session(
            EMAIL, None, store=stored(), auth_base=base, cloud_base=base
        ) as session:
            week = await get_week(session, "B000000001")
    finally:
        await server.close()
    assert len(week.days[0]) == 3
    assert fake.transfer_seen == [{"apiName": api, "requestMethod": "GET"}]


def test_real_favourites():
    from aquarea_client.timer import parse_favourites

    (favourite,) = parse_favourites(example("favorite_timer_secondary.json"))
    assert favourite.name == "Schedule 1"
    assert len(favourite.days) == 7
    first = favourite.days[0][0]
    # Saved when the zone heated direct: water temperatures, not shifts
    assert (first.start, first.zones[0].heat) == (time(0, 0), 35)


def test_no_favourites():
    from aquarea_client.timer import parse_favourites

    assert parse_favourites({"favoriteTimerList": []}) == []
    assert parse_favourites({}) == []
    assert parse_favourites({"favoriteTimerList": [None]}) == []
    with pytest.raises(InvalidAnswer):
        parse_favourites({"favoriteTimerList": {}})
    with pytest.raises(InvalidAnswer, match="seven days"):
        parse_favourites({"favoriteTimerList": [{"name": "x", "weeklyTimerList": []}]})


async def test_get_favourites_asks_for_them():
    from aquarea_client.timer import favourites_api, get_favourites

    api = favourites_api("B000000002")
    assert api == "/remote/v1/api/data/weeklyTimer/favoriteTimer?gwid=B000000002"
    fake = FakeCloud(transfers={api: (200, example("favorite_timer_secondary.json"))})
    server, base = await start(fake)
    try:
        async with Session(
            EMAIL, None, store=stored(), auth_base=base, cloud_base=base
        ) as session:
            favourites = await get_favourites(session, "B000000002")
    finally:
        await server.close()
    assert [f.name for f in favourites] == ["Schedule 1"]
