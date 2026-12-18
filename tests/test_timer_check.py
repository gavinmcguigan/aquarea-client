from dataclasses import replace
from datetime import time

import pytest

from aquarea_client import InvalidWeek
from aquarea_client.timer import (
    Slot,
    SlotZone,
    TimerMode,
    check_days,
    parse_week,
)
from examples import example

MAIN = parse_week(example("weekly_timer_main.json"))
SECONDARY = parse_week(example("weekly_timer_secondary.json"))


def check(days, week=MAIN, has_tank=True):
    check_days(days, week.ranges, zone_ids=(1,), has_tank=has_tank)


def problems(days, week=MAIN, has_tank=True) -> list[str]:
    with pytest.raises(InvalidWeek) as error:
        check(days, week, has_tank)
    return error.value.problems


def slot(start=time(8), heat=2, tank_on=False, tank_temperature=None, **changes):
    made = Slot(
        start=start,
        mode=TimerMode.HEAT,
        zones=(SlotZone(1, True, heat, 7),),
        tank_on=tank_on,
        tank_temperature=tank_temperature,
    )
    return replace(made, **changes)


def week_of(*slots):
    return (tuple(slots),) * 7


def test_the_real_weeks_pass():
    check(MAIN.days)
    check(SECONDARY.days, SECONDARY, has_tank=False)


def test_a_week_by_hand_passes():
    check(week_of(slot(time(6), 5, True, 65), slot(time(22, 59), -5)))


def test_seven_days():
    assert problems(MAIN.days[:6]) == ["a week has seven days, not 6"]


def test_at_most_six_changes():
    day = tuple(slot(time(h)) for h in range(7))
    assert problems((day,) + MAIN.days[1:]) == ["Monday: 7 changes, at most 6"]


def test_in_order_and_no_repeats():
    assert problems(week_of(slot(time(9)), slot(time(8))))[0] == (
        "Monday: the start times aren't in order, or repeat"
    )
    assert len(problems(week_of(slot(time(9)), slot(time(9))))) == 7


def test_outside_the_ranges():
    found = problems(
        week_of(
            slot(time(8), heat=6, tank_on=True, tank_temperature=70),
            slot(time(9), zones=(SlotZone(1, True, 0, 21),)),
        )
    )
    assert found[:3] == [
        "Monday 08:00: zone 1 heating 6, outside -5 to 5",
        "Monday 08:00: tank 70 °C, outside 40 to 65",
        "Monday 09:00: zone 1 cooling 21, outside 5 to 20",
    ]


def test_the_tank_as_the_unit_has_one():
    assert (
        problems(week_of(slot(tank_on=None)))[0]
        == "Monday 08:00: says nothing of the tank"
    )
    found = problems(week_of(slot(tank_on=True)), SECONDARY, has_tank=False)
    assert found[0] == "Monday 08:00: sets a tank the unit hasn't got"
    check(week_of(slot(tank_on=None)), SECONDARY, has_tank=False)


def test_the_units_zones():
    two = (SlotZone(1, True, 0, 7), SlotZone(2, True, 0, 7))
    assert problems(week_of(slot(zones=two)))[0] == (
        "Monday 08:00: needs zones 1, each once, in order"
    )
    assert problems(week_of(slot(zones=())))[0].endswith(
        "needs zones 1, each once, in order"
    )


def test_a_mode_and_whole_minutes():
    assert problems(week_of(slot(mode=None)))[0] == "Monday 08:00: no mode"
    assert problems(week_of(slot(start=time(8, 0, 30))))[0] == (
        "Monday 08:00: to the minute, no seconds"
    )


def test_every_problem_at_once_in_the_message():
    with pytest.raises(InvalidWeek) as error:
        check(week_of(slot(heat=9)))
    assert len(error.value.problems) == 7
    assert str(error.value).startswith(
        "Monday 08:00: zone 1 heating 9, outside -5 to 5; Tuesday"
    )
    assert isinstance(error.value, ValueError)
