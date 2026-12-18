"""A unit's status: what it's doing now, as the cloud reports it.

The status is asked of the unit's adaptor directly ("live"). If that fails,
the cloud still has the last status the adaptor sent, possibly out of date;
get_status falls back to it and says so (Status.live).
"""

import logging
from dataclasses import dataclass, field
from enum import IntEnum
from typing import Any

from aquarea_client.errors import AquareaError, InvalidAnswer
from aquarea_client.session import Session

logger = logging.getLogger(__name__)

NO_READING = 126  # what the cloud sends for a temperature it hasn't got
MODE_OFF = 99  # what the cloud sends as the mode of a unit that's off


class Mode(IntEnum):
    """The mode selected on the unit (in a status; requests number them otherwise)."""

    OFF = 0
    HEAT = 1
    COOL = 2
    AUTO_HEAT = 3  # auto, heating now
    AUTO_COOL = 4  # auto, cooling now


class Direction(IntEnum):
    """Where the unit's water is going now."""

    IDLE = 0
    ZONES = 1  # heating or cooling the zones
    TANK = 2  # heating the hot water tank


@dataclass(frozen=True, slots=True)
class Fault:
    code: str
    message: str


@dataclass(frozen=True, slots=True)
class Zone:
    """One heating or cooling zone of a unit.

    Heating is set one of two ways, as the unit is set up: on its compensation
    curve, heat_target is a shift of the curve (-5 to +5), and heat_range says
    so; heating direct, it's the water temperature in °C (e.g. 20 to 55).
    """

    id: int
    name: str  # the cloud's ("zone1"), not one given in the app
    on: bool
    temperature: int | None  # °C now; None without a reading
    heat_target: int | None
    heat_range: tuple[int, int] | None
    cool_target: int | None
    cool_range: tuple[int, int] | None
    eco_heat: int | None  # the shifts the eco and comfort buttons make
    eco_cool: int | None
    comfort_heat: int | None
    comfort_cool: int | None
    raw: dict[str, Any] = field(repr=False, compare=False)

    @property
    def on_curve(self) -> bool:
        """Whether heating follows the compensation curve (heat_target a shift)."""
        return self.heat_range is not None and self.heat_range[0] < 0


@dataclass(frozen=True, slots=True)
class Tank:
    """A unit's hot water tank."""

    on: bool
    temperature: int | None  # °C now; None without a reading
    target: int | None  # °C
    range: tuple[int, int] | None  # the targets it takes
    raw: dict[str, Any] = field(repr=False, compare=False)


@dataclass(frozen=True, slots=True)
class Status:
    device_id: str
    live: bool  # False: the cloud's stored copy, the live read having failed
    mode: Mode | None  # None: a number this library doesn't know (see raw)
    direction: Direction | None
    outdoor_temperature: int | None  # °C; None without a reading
    defrosting: bool
    pump_on: bool
    quiet_mode: int  # 0 off, 1 to 3 quieter
    powerful: int  # 0 off, else how long it's been asked to run harder
    force_hot_water: bool  # the tank heated now, whatever the schedule
    force_heater: bool  # the backup heater forced on
    holiday: bool  # the holiday timer on
    faults: tuple[Fault, ...]
    zones: tuple[Zone, ...]
    tank: Tank | None  # None: the unit has no tank
    raw: dict[str, Any] = field(repr=False, compare=False)


def device_status_api(device_id: str, live: bool) -> str:
    # deviceDirect=1 asks the unit's adaptor now; 0 returns what the cloud stored
    return f"/remote/v1/api/devices?gwid={device_id}&deviceDirect={1 if live else 0}"


def _int(raw: dict[str, Any], key: str) -> int | None:
    value = raw.get(key)
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _temperature(raw: dict[str, Any], key: str) -> int | None:
    value = _int(raw, key)
    return None if value == NO_READING else value


def _enum[E: IntEnum](kind: type[E], value: int | None) -> E | None:
    try:
        return kind(value) if value is not None else None
    except ValueError:
        return None


def _faults(raw: Any) -> tuple[Fault, ...]:
    if not isinstance(raw, list):
        return ()
    return tuple(
        Fault(str(fault.get("errorCode", "")), str(fault.get("errorMessage", "")))
        for fault in raw
        if isinstance(fault, dict)
    )


def _range(raw: dict[str, Any], low: str, high: str) -> tuple[int, int] | None:
    bottom, top = _int(raw, low), _int(raw, high)
    return (bottom, top) if bottom is not None and top is not None else None


def _zone(raw: dict[str, Any]) -> Zone | None:
    zone_id = _int(raw, "zoneId")
    if zone_id is None:
        return None
    name = raw.get("zoneName")
    return Zone(
        id=zone_id,
        name=name if isinstance(name, str) else "",
        on=_int(raw, "operationStatus") == 1,
        temperature=_temperature(raw, "temperatureNow"),
        heat_target=_int(raw, "heatSet"),
        heat_range=_range(raw, "heatMin", "heatMax"),
        cool_target=_int(raw, "coolSet"),
        cool_range=_range(raw, "coolMin", "coolMax"),
        eco_heat=_int(raw, "ecoHeat"),
        eco_cool=_int(raw, "ecoCool"),
        comfort_heat=_int(raw, "comfortHeat"),
        comfort_cool=_int(raw, "comfortCool"),
        raw=raw,
    )


def _zones(raw: Any) -> tuple[Zone, ...]:
    if not isinstance(raw, list):
        return ()
    zones = (_zone(zone) for zone in raw if isinstance(zone, dict))
    return tuple(zone for zone in zones if zone is not None)


def _tank(raw: Any) -> Tank | None:
    # A unit without a tank has no tankStatus, or an empty one
    if not isinstance(raw, dict) or not raw:
        return None
    return Tank(
        on=_int(raw, "operationStatus") == 1,
        temperature=_temperature(raw, "temperatureNow"),
        target=_int(raw, "heatSet"),
        range=_range(raw, "heatMin", "heatMax"),
        raw=raw,
    )


def parse_status(device_id: str, answer: Any, *, live: bool = True) -> Status:
    """A status answer (see examples/status_main.json) as a Status."""
    raw = answer.get("status") if isinstance(answer, dict) else None
    if not isinstance(raw, dict):
        raise InvalidAnswer("status", "no status")
    mode = _int(raw, "operationMode")
    return Status(
        device_id=device_id,
        live=live,
        mode=Mode.OFF if mode == MODE_OFF else _enum(Mode, mode),
        direction=_enum(Direction, _int(raw, "direction")),
        outdoor_temperature=_temperature(raw, "outdoorNow"),
        defrosting=_int(raw, "deiceStatus") == 1,
        pump_on=_int(raw, "pumpDuty") == 1,
        quiet_mode=_int(raw, "quietMode") or 0,
        powerful=_int(raw, "powerful") or 0,
        force_hot_water=_int(raw, "forceDHW") == 1,
        force_heater=_int(raw, "forceHeater") == 1,
        holiday=_int(raw, "holidayTimer") == 1,
        faults=_faults(raw.get("faultStatus")),
        zones=_zones(raw.get("zoneStatus")),
        tank=_tank(raw.get("tankStatus")),
        raw=raw,
    )


async def get_status(
    session: Session, device_id: str, *, stored_if_live_fails: bool = True
) -> Status:
    """A unit's status, live from its adaptor; the cloud's stored copy if that
    fails (unless stored_if_live_fails is False)."""
    try:
        answer = await session.transfer(device_status_api(device_id, live=True))
        return parse_status(device_id, answer, live=True)
    except AquareaError as error:
        if not stored_if_live_fails:
            raise
        logger.warning("The live status failed (%s); using the stored one", error)
    answer = await session.transfer(device_status_api(device_id, live=False))
    return parse_status(device_id, answer, live=False)
