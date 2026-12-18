"""How much electricity a unit used, and on what: heating, cooling, the tank.

The cloud keeps it by the hour. A day's request gives its hours, a month's
its days, a year's its months. Periods still to come are there too, with
nothing used and no outdoor temperature.
"""

from dataclasses import dataclass, field
from datetime import date, datetime, time, tzinfo
from typing import Any

from aquarea_client.errors import InvalidAnswer
from aquarea_client.session import Session

CONSUMPTION_API = "/remote/v1/api/consumption"
# The request's dataMode
DAY_MODE = 0  # a day, by the hour
MONTH_MODE = 1  # a month, by the day
YEAR_MODE = 2  # twelve months, by the month


@dataclass(frozen=True, slots=True)
class Usage:
    """One period's electricity, in kWh."""

    start: datetime | date  # an hour's start (local time), or a day's or month's
    heat_kwh: float
    cool_kwh: float
    tank_kwh: float
    outdoor_temperature: float | None  # its average, °C; None if not recorded
    raw: dict[str, Any] = field(repr=False, compare=False)

    @property
    def total_kwh(self) -> float:
        return self.heat_kwh + self.cool_kwh + self.tank_kwh


def os_timezone(day: date, tz: tzinfo | None = None) -> str:
    """The UTC offset on that day, as the cloud wants it: "+01:00", "+02:00".

    tz is the place's time zone; None, this computer's.
    """
    noon = (
        datetime.combine(day, time(12), tz)
        if tz
        else datetime.combine(day, time(12)).astimezone()
    )
    offset = noon.utcoffset()
    minutes = int(offset.total_seconds() // 60) if offset else 0
    sign = "+" if minutes >= 0 else "-"
    return f"{sign}{abs(minutes) // 60:02d}:{abs(minutes) % 60:02d}"


def _kwh(raw: dict[str, Any], key: str) -> float:
    value = raw.get(key)
    return (
        float(value)
        if isinstance(value, int | float) and not isinstance(value, bool)
        else 0.0
    )


def _outdoor(raw: dict[str, Any]) -> float | None:
    value = raw.get("outdoorTemp")
    return (
        float(value)
        if isinstance(value, int | float) and not isinstance(value, bool)
        else None
    )


def _entries(answer: Any, key: str = "historyDataList") -> list[dict[str, Any]]:
    if not isinstance(answer, dict):
        raise InvalidAnswer("consumption", "not a JSON object")
    entries = answer.get(key)
    if entries is None:
        return []
    if not isinstance(entries, list):
        raise InvalidAnswer("consumption", f"{key} isn't a list")
    return [entry for entry in entries if isinstance(entry, dict)]


def _usage(raw: dict[str, Any], start: datetime | date) -> Usage:
    return Usage(
        start=start,
        heat_kwh=_kwh(raw, "heatConsumption"),
        cool_kwh=_kwh(raw, "coolConsumption"),
        tank_kwh=_kwh(raw, "tankConsumption"),
        outdoor_temperature=_outdoor(raw),
        raw=raw,
    )


def _when(raw: dict[str, Any], form: str) -> datetime:
    text = raw.get("dataTime")
    try:
        return datetime.strptime(str(text), form)  # noqa: DTZ007 - local, zone added by the caller
    except ValueError:
        raise InvalidAnswer("consumption", f"a time it can't read: {text!r}") from None


def parse_hours(answer: Any, tz: tzinfo | None = None) -> list[Usage]:
    """A day's answer (see examples/consumption_day_main.json): its hours,
    each starting at local time in tz (None: this computer's zone)."""
    hours = []
    for raw in _entries(answer):
        start = _when(raw, "%Y%m%d %H")
        start = start.replace(tzinfo=tz) if tz else start.astimezone()
        hours.append(_usage(raw, start))
    return hours


def parse_days(answer: Any) -> list[Usage]:
    """A month's answer (see examples/consumption_month_main.json): its days."""
    return [_usage(raw, _when(raw, "%Y%m%d").date()) for raw in _entries(answer)]


@dataclass(frozen=True, slots=True)
class Year:
    """Twelve months, and the same twelve a year before, each by its first day."""

    months: list[Usage]
    year_before: list[Usage]


def parse_months(answer: Any) -> Year:
    """A year's answer (see examples/consumption_year_main.json)."""

    def months(key: str) -> list[Usage]:
        return [_usage(raw, _when(raw, "%Y%m").date()) for raw in _entries(answer, key)]

    return Year(months("historyDataList"), months("lastYearHistoryDataList"))


async def _ask(
    session: Session, device_id: str, mode: int, day: date, tz: tzinfo | None
) -> Any:
    return await session.transfer(
        CONSUMPTION_API,
        "POST",
        {
            "gwid": device_id,
            "dataMode": mode,
            # As YYYYMMDD: the cloud refuses YYYY-MM-DD
            "date": day.strftime("%Y%m%d"),
            "osTimezone": os_timezone(day, tz),
        },
    )


async def day_usage(
    session: Session, device_id: str, day: date, tz: tzinfo | None = None
) -> list[Usage]:
    """A unit's electricity on one day, hour by hour (local time in tz; None,
    this computer's zone)."""
    return parse_hours(await _ask(session, device_id, DAY_MODE, day, tz), tz)


async def month_usage(
    session: Session, device_id: str, month: date, tz: tzinfo | None = None
) -> list[Usage]:
    """A unit's electricity in the month month falls in, day by day."""
    first = month.replace(day=1)
    return parse_days(await _ask(session, device_id, MONTH_MODE, first, tz))


async def year_usage(
    session: Session, device_id: str, last_month: date, tz: tzinfo | None = None
) -> Year:
    """A unit's electricity in the twelve months ending with the one last_month
    falls in, month by month, and in the twelve before them."""
    first = last_month.replace(day=1)
    return parse_months(await _ask(session, device_id, YEAR_MODE, first, tz))
