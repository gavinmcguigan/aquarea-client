"""Changing what a unit does now: these reach the heat pump.

Each change starts from the unit's status, read just before (get_status), so
that what isn't being changed is sent as it is, and values are checked
against the unit's own ranges. Nothing is sent if a value doesn't fit
(InvalidSetting). The status read after may take a while to show a change.
"""

from dataclasses import dataclass
from typing import Any

from aquarea_client.errors import InvalidAnswer, InvalidSetting
from aquarea_client.session import Session
from aquarea_client.status import Mode, Status
from aquarea_client.timer import TimerMode

DEVICES_API = "/remote/v1/api/devices"

# A status's mode, as a request numbers it
REQUEST_MODES = {
    Mode.OFF: TimerMode.OFF,
    Mode.HEAT: TimerMode.HEAT,
    Mode.COOL: TimerMode.COOL,
    Mode.AUTO_HEAT: TimerMode.AUTO,
    Mode.AUTO_COOL: TimerMode.AUTO,
}


@dataclass(frozen=True, slots=True)
class ZoneUpdate:
    id: int
    on: bool
    heat: int | None = None  # None: as it is
    cool: int | None = None


@dataclass(frozen=True, slots=True)
class Operation:
    """What an operation update sets, all at once."""

    mode: TimerMode  # heat, cool or auto (OFF to switch the unit off)
    on: bool
    zones: tuple[ZoneUpdate, ...]
    tank_on: bool | None  # None: the unit has no tank


def operation_now(status: Status) -> Operation:
    """The unit's operation as its status has it, to change a part of."""
    if status.mode is None:
        raise InvalidSetting("the unit's mode isn't one this library knows")
    zones = tuple(ZoneUpdate(zone.id, zone.on) for zone in status.zones)
    return Operation(
        mode=REQUEST_MODES[status.mode],
        on=any(zone.on for zone in status.zones),
        zones=zones,
        tank_on=status.tank.on if status.tank else None,
    )


def operation_body(device_id: str, operation: Operation) -> dict[str, Any]:
    zones = []
    for zone in operation.zones:
        item: dict[str, Any] = {
            "zoneId": zone.id,
            "operationStatus": 1 if zone.on else 0,
        }
        if zone.heat is not None:
            item["heatSet"] = zone.heat
        if zone.cool is not None:
            item["coolSet"] = zone.cool
        zones.append(item)
    body: dict[str, Any] = {
        "gwid": device_id,
        "operationMode": int(operation.mode),
        "operationStatus": 1 if operation.on else 0,
        "zoneStatus": zones,
    }
    if operation.tank_on is not None:
        body["tankStatus"] = {"operationStatus": 1 if operation.tank_on else 0}
    return body


async def _send(session: Session, body: dict[str, Any]) -> None:
    answer = await session.transfer(DEVICES_API, "POST", body)
    if isinstance(answer, dict) and answer.get("result", 0) != 0:
        raise InvalidAnswer("change", f"not done: {answer!r}")


async def update_operation(
    session: Session, status: Status, operation: Operation
) -> None:
    """Send an operation: the mode, on/off, the zones, the tank's on/off."""
    known = {zone.id for zone in status.zones}
    if {zone.id for zone in operation.zones} - known:
        raise InvalidSetting(f"the unit's zones are {sorted(known)}")
    if operation.tank_on is not None and status.tank is None:
        raise InvalidSetting("the unit has no tank")
    await _send(session, operation_body(status.device_id, operation))


async def switch(
    session: Session, status: Status, *, on: bool, mode: TimerMode | None = None
) -> None:
    """The unit's zones on, in mode (heat, cool or auto; None, as it is), or
    off. The tank stays as it is.

    Off is sent as mode OFF, status off and each zone off.
    """
    now = operation_now(status)
    if on:
        mode = mode if mode is not None else now.mode
        if mode is TimerMode.OFF:
            raise InvalidSetting("the unit is off: say which mode to switch it on in")
    elif mode is not None:
        raise InvalidSetting("a mode is for switching on")
    else:
        mode = TimerMode.OFF
    zones = tuple(ZoneUpdate(zone.id, on) for zone in now.zones)
    await update_operation(
        session, status, Operation(mode=mode, on=on, zones=zones, tank_on=now.tank_on)
    )


async def set_zone(
    session: Session,
    status: Status,
    zone_id: int,
    *,
    on: bool | None = None,
    heat: int | None = None,
    cool: int | None = None,
) -> None:
    """A zone on or off, and its heating or cooling target (None: as it is).

    heat is a shift of the curve or a water temperature, as the zone is set
    up (status.Zone.on_curve); either way it must be in the zone's heat_range.
    Sent in an operation update, with the mode, the other zones and the tank
    as they are.
    """
    zone = next((z for z in status.zones if z.id == zone_id), None)
    if zone is None:
        raise InvalidSetting(f"the unit has no zone {zone_id}")
    for what, value, allowed in (
        ("heating", heat, zone.heat_range),
        ("cooling", cool, zone.cool_range),
    ):
        if value is None:
            continue
        if allowed is None:
            raise InvalidSetting(
                f"zone {zone_id} gives no {what} range to check {value}"
            )
        if not allowed[0] <= value <= allowed[1]:
            low, high = allowed
            raise InvalidSetting(
                f"zone {zone_id} {what} {value}: it takes {low} to {high}"
            )
    if on is None and heat is None and cool is None:
        raise InvalidSetting("nothing to change")
    now = operation_now(status)
    zones = tuple(
        ZoneUpdate(z.id, z.on if on is None else on, heat, cool)
        if z.id == zone_id
        else z
        for z in now.zones
    )
    if now.mode is TimerMode.OFF and any(z.on for z in zones):
        raise InvalidSetting("the unit is off: switch it on, in a mode, first")
    operation = Operation(
        mode=now.mode, on=any(z.on for z in zones), zones=zones, tank_on=now.tank_on
    )
    await update_operation(session, status, operation)


async def set_tank(
    session: Session,
    status: Status,
    *,
    on: bool | None = None,
    temperature: int | None = None,
    force: bool | None = None,
) -> None:
    """The tank on or off, its temperature, and forcing it to heat now (None:
    as it is), in that order.

    On/off goes in an operation update, with the mode and zones as they are
    (the cloud has no request for the tank's on/off alone); the temperature
    and forcing in requests of their own, forcing last. An operation update
    ends forcing, so if it was on and stays on it's sent again after.
    """
    tank = status.tank
    if tank is None:
        raise InvalidSetting("the unit has no tank")
    if temperature is not None:
        if tank.range is None:
            raise InvalidSetting(f"the tank gives no range to check {temperature} °C")
        low, high = tank.range
        if not low <= temperature <= high:
            raise InvalidSetting(f"tank {temperature} °C: it takes {low} to {high}")
    if on is None and temperature is None and force is None:
        raise InvalidSetting("nothing to change")
    forced = status.force_hot_water
    if on is not None:
        now = operation_now(status)
        operation = Operation(now.mode, now.on, now.zones, tank_on=on)
        await update_operation(session, status, operation)
    if temperature is not None:
        await _send(
            session, {"gwid": status.device_id, "tankStatus": {"heatSet": temperature}}
        )
    wanted = force if force is not None else forced
    if force is not None or (forced and on is not None):
        await _send(session, {"gwid": status.device_id, "forceDHW": 1 if wanted else 0})
