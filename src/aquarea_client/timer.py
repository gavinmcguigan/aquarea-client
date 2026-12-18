"""A unit's weekly timer: up to six changes a day, each from its start time on.

The week starts on Monday. A change sets the mode and each zone's on/off and
targets, and on a unit with a tank its on/off and temperature. Whether a
zone's heating target is a shift of the compensation curve or a water
temperature depends on how the unit is set up (see status.Zone.on_curve).
"""

from dataclasses import dataclass, field
from datetime import time
from enum import IntEnum
from typing import Any

from aquarea_client.devices import Device
from aquarea_client.errors import InvalidAnswer, InvalidWeek
from aquarea_client.session import Session

DAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
SLOTS_A_DAY = 6
TANK_UNSET = 99  # a change that leaves the tank's temperature as it is
ZONE_IDS = (1, 2)


class TimerMode(IntEnum):
    """A change's mode (numbered as in requests, not as in a status)."""

    OFF = 0
    HEAT = 2
    COOL = 3
    AUTO = 8


@dataclass(frozen=True, slots=True)
class SlotZone:
    """What a change sets for one zone."""

    id: int
    on: bool
    heat: int | None  # a shift of the curve, or °C, as the zone is set up
    cool: int | None  # °C


@dataclass(frozen=True, slots=True)
class Slot:
    """One change: from start on, until the next."""

    start: time
    mode: TimerMode | None  # None: a number this library doesn't know (see raw)
    zones: tuple[SlotZone, ...]
    tank_on: bool | None  # None: the unit has no tank
    tank_temperature: int | None  # °C; None leaves it as it is
    raw: dict[str, Any] = field(default_factory=dict, repr=False, compare=False)


@dataclass(frozen=True, slots=True)
class ZoneRange:
    id: int
    heat: tuple[int, int] | None
    cool: tuple[int, int] | None


@dataclass(frozen=True, slots=True)
class Ranges:
    """The values a unit's timer takes, as the cloud gives them."""

    zones: tuple[ZoneRange, ...]
    tank: tuple[int, int] | None


@dataclass(frozen=True, slots=True)
class Week:
    on: bool  # whether the unit follows its timer
    days: tuple[tuple[Slot, ...], ...]  # Monday first; each day's changes in order
    ranges: Ranges | None  # None in a favourite, which has no ranges
    raw: dict[str, Any] = field(repr=False, compare=False)


WEEKLY_TIMER_SAVE_API = "/remote/v1/api/data/weeklyTimer"


def weekly_timer_api(device_id: str) -> str:
    return f"/remote/v1/api/data/weeklyTimer?gwid={device_id}"


def _int(raw: dict[str, Any], key: str) -> int | None:
    value = raw.get(key)
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _range(raw: dict[str, Any], low: str, high: str) -> tuple[int, int] | None:
    bottom, top = _int(raw, low), _int(raw, high)
    return (bottom, top) if bottom is not None and top is not None else None


def _start(raw: dict[str, Any]) -> time:
    text = raw.get("startTime")
    try:
        hours, minutes = str(text).split(":")
        return time(int(hours), int(minutes))
    except ValueError:
        raise InvalidAnswer(
            "weekly timer", f"a start time it can't read: {text!r}"
        ) from None


def parse_slot(raw: dict[str, Any]) -> Slot:
    mode = _int(raw, "mode")
    try:
        timer_mode = TimerMode(mode) if mode is not None else None
    except ValueError:
        timer_mode = None
    zones = tuple(
        SlotZone(
            id=zone_id,
            on=_int(raw, f"zone{zone_id}OnOff") == 1,
            heat=_int(raw, f"zone{zone_id}Heat"),
            cool=_int(raw, f"zone{zone_id}Cool"),
        )
        for zone_id in ZONE_IDS
        if f"zone{zone_id}OnOff" in raw
    )
    has_tank = "tankOnOff" in raw
    tank_temperature = _int(raw, "tankTemperature")
    return Slot(
        start=_start(raw),
        mode=timer_mode,
        zones=zones,
        tank_on=_int(raw, "tankOnOff") == 1 if has_tank else None,
        tank_temperature=None if tank_temperature == TANK_UNSET else tank_temperature,
        raw=raw,
    )


def parse_days(raw: Any) -> tuple[tuple[Slot, ...], ...]:
    """The seven days of a timer: unused slots ({}) left out."""
    if not isinstance(raw, list) or len(raw) != len(DAYS):
        raise InvalidAnswer("weekly timer", "not seven days")
    days = []
    for day in raw:
        slots = day.get("patternList") if isinstance(day, dict) else None
        if not isinstance(slots, list):
            raise InvalidAnswer("weekly timer", "a day without its patternList")
        used = [slot for slot in slots if isinstance(slot, dict) and slot]
        days.append(tuple(parse_slot(slot) for slot in used))
    return tuple(days)


def _zone_range(raw: dict[str, Any]) -> ZoneRange:
    return ZoneRange(
        id=raw["zoneId"],
        heat=_range(raw, "heatMin", "heatMax"),
        cool=_range(raw, "coolMin", "coolMax"),
    )


def _ranges(raw: Any) -> Ranges | None:
    if not isinstance(raw, dict):
        return None
    zones = raw.get("zoneStatus")
    zones = zones if isinstance(zones, list) else []
    tank = raw.get("tankStatus")
    return Ranges(
        zones=tuple(
            _zone_range(zone)
            for zone in zones
            if isinstance(zone, dict) and isinstance(zone.get("zoneId"), int)
        ),
        tank=_range(tank, "heatMin", "heatMax") if isinstance(tank, dict) else None,
    )


def parse_week(answer: Any) -> Week:
    """A weekly timer answer (see examples/weekly_timer_main.json)."""
    raw = answer.get("weeklyTimer") if isinstance(answer, dict) else None
    if not isinstance(raw, dict):
        raise InvalidAnswer("weekly timer", "no weeklyTimer")
    return Week(
        on=_int(raw, "operation") == 1,
        days=parse_days(raw.get("timer")),
        ranges=_ranges(answer.get("status")),
        raw=raw,
    )


async def get_week(session: Session, device_id: str) -> Week:
    """A unit's weekly timer, and the values it takes."""
    return parse_week(await session.transfer(weekly_timer_api(device_id)))


@dataclass(frozen=True, slots=True)
class Favourite:
    """A weekly timer saved under a name, to be put back later."""

    name: str
    days: tuple[tuple[Slot, ...], ...]  # Monday first
    raw: dict[str, Any] = field(repr=False, compare=False)


def favourites_api(device_id: str) -> str:
    return f"/remote/v1/api/data/weeklyTimer/favoriteTimer?gwid={device_id}"


def parse_favourites(answer: Any) -> list[Favourite]:
    """A favourites answer (see examples/favorite_timer_secondary.json)."""
    raw = answer.get("favoriteTimerList") if isinstance(answer, dict) else None
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise InvalidAnswer("favourite timers", "favoriteTimerList isn't a list")
    favourites = []
    for favourite in raw:
        if not isinstance(favourite, dict):
            continue
        name = favourite.get("name")
        favourites.append(
            Favourite(
                name=name if isinstance(name, str) else "",
                days=parse_days(favourite.get("weeklyTimerList")),
                raw=favourite,
            )
        )
    return favourites


async def get_favourites(session: Session, device_id: str) -> list[Favourite]:
    """A unit's saved weekly timers."""
    return parse_favourites(await session.transfer(favourites_api(device_id)))


def check_days(
    days: tuple[tuple[Slot, ...], ...],
    ranges: Ranges,
    *,
    zone_ids: tuple[int, ...],
    has_tank: bool,
) -> None:
    """Raise InvalidWeek, naming every problem, unless days can be sent as they
    are to a unit with these zones, tank and ranges (from get_week)."""
    problems: list[str] = []
    if len(days) != len(DAYS):
        raise InvalidWeek([f"a week has seven days, not {len(days)}"])
    zone_ranges = {zone.id: zone for zone in ranges.zones}
    for day_name, slots in zip(DAYS, days, strict=True):
        if len(slots) > SLOTS_A_DAY:
            problems.append(f"{day_name}: {len(slots)} changes, at most {SLOTS_A_DAY}")
        starts = [slot.start for slot in slots]
        if starts != sorted(set(starts)):
            problems.append(f"{day_name}: the start times aren't in order, or repeat")
        for slot in slots:
            where = f"{day_name} {slot.start:%H:%M}"
            problems += _slot_problems(
                slot, where, zone_ranges, zone_ids, has_tank, ranges
            )
    if problems:
        raise InvalidWeek(problems)


def _slot_problems(
    slot: Slot,
    where: str,
    zone_ranges: dict[int, ZoneRange],
    zone_ids: tuple[int, ...],
    has_tank: bool,
    ranges: Ranges,
) -> list[str]:
    problems = []
    if slot.mode is None:
        problems.append(f"{where}: no mode")
    if slot.start.second or slot.start.microsecond:
        problems.append(f"{where}: to the minute, no seconds")
    if tuple(zone.id for zone in slot.zones) != zone_ids:
        names = ", ".join(str(z) for z in zone_ids)
        problems.append(f"{where}: needs zones {names}, each once, in order")
    for zone in slot.zones:
        limits = zone_ranges.get(zone.id)
        for what, value, allowed in (
            ("heating", zone.heat, limits.heat if limits else None),
            ("cooling", zone.cool, limits.cool if limits else None),
        ):
            if value is not None and allowed and not allowed[0] <= value <= allowed[1]:
                low, high = allowed
                problems.append(
                    f"{where}: zone {zone.id} {what} {value}, outside {low} to {high}"
                )
    if has_tank and slot.tank_on is None:
        problems.append(f"{where}: says nothing of the tank")
    if not has_tank and (slot.tank_on is not None or slot.tank_temperature is not None):
        problems.append(f"{where}: sets a tank the unit hasn't got")
    temperature = slot.tank_temperature
    if has_tank and temperature is not None and ranges.tank:
        low, high = ranges.tank
        if not low <= temperature <= high:
            problems.append(f"{where}: tank {temperature} °C, outside {low} to {high}")
    return problems


def slot_to_json(slot: Slot) -> dict[str, Any]:
    """A change as the cloud takes it; fields this library doesn't know kept
    from what was read."""
    out = dict(slot.raw)
    if slot.mode is not None:
        out["mode"] = int(slot.mode)
    out["startTime"] = f"{slot.start:%H:%M}"
    for zone in slot.zones:
        out[f"zone{zone.id}OnOff"] = 1 if zone.on else 0
        for key, value in (
            (f"zone{zone.id}Heat", zone.heat),
            (f"zone{zone.id}Cool", zone.cool),
        ):
            if value is not None:
                out[key] = value
    if slot.tank_on is not None:
        out["tankOnOff"] = 1 if slot.tank_on else 0
        temperature = slot.tank_temperature
        out["tankTemperature"] = TANK_UNSET if temperature is None else temperature
    return dict(sorted(out.items()))  # in the order the cloud sends them


def days_to_json(days: tuple[tuple[Slot, ...], ...]) -> list[dict[str, Any]]:
    """Seven days as the cloud takes them, each padded to six slots with {}."""
    return [
        {
            "patternList": [slot_to_json(s) for s in day]
            + [{}] * (SLOTS_A_DAY - len(day))
        }
        for day in days
    ]


async def save_week(
    session: Session,
    device: Device,
    days: tuple[tuple[Slot, ...], ...],
    *,
    on: bool,
) -> Week:
    """Save a unit's whole weekly timer, and whether it follows it; the week
    as read back.

    The unit's week is read first for the values it takes, days checked
    against them (InvalidWeek, nothing sent, if they don't fit), and the
    week read back after, to be sure the cloud kept what was sent.
    """
    current = await get_week(session, device.id)
    if current.ranges is None:
        raise InvalidAnswer("weekly timer", "no ranges to check the week against")
    check_days(days, current.ranges, zone_ids=device.zone_ids, has_tank=device.has_tank)
    answer = await session.transfer(
        WEEKLY_TIMER_SAVE_API,
        "POST",
        {
            "gwid": device.id,
            "weeklyTimer": {"operation": 1 if on else 0, "timer": days_to_json(days)},
        },
    )
    if not isinstance(answer, dict) or answer.get("result") != 0:
        raise InvalidAnswer("weekly timer save", f"not saved: {answer!r}")
    saved = await get_week(session, device.id)
    if saved.on != on or saved.days != days:
        raise InvalidAnswer(
            "weekly timer save", "the week read back isn't the one sent"
        )
    return saved
