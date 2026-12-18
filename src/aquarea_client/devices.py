"""The account's Aquarea units, as the cloud lists them."""

from dataclasses import dataclass, field
from typing import Any

from aquarea_client.constants import CLOUD_DEVICE_GROUPS_PATH
from aquarea_client.errors import InvalidAnswer
from aquarea_client.session import Session

AQUAREA_DEVICE_TYPE = "2"  # the list holds air conditioners too


@dataclass(frozen=True, slots=True)
class Device:
    """One Aquarea unit."""

    id: str  # the cloud's id for it ("gwid" in requests)
    name: str  # as named in the app, without spaces around it
    has_tank: bool  # whether it heats a hot water tank
    zone_ids: tuple[int, ...]  # the zones it uses
    raw: dict[str, Any] = field(repr=False, compare=False)


def parse_devices(answer: Any) -> list[Device]:
    """The Aquarea units in a /device/group answer (see examples/device_group.json)."""
    groups = answer.get("groupList") if isinstance(answer, dict) else None
    if not isinstance(groups, list):
        raise InvalidAnswer(CLOUD_DEVICE_GROUPS_PATH, "no groupList")
    return [
        _device(raw)
        for group in groups
        if isinstance(group, dict)
        for raw in group.get("deviceList") or group.get("deviceIdList") or []
        if isinstance(raw, dict) and raw.get("deviceType") == AQUAREA_DEVICE_TYPE
    ]


def _device(raw: dict[str, Any]) -> Device:
    device_id = raw.get("deviceGuid")
    if not isinstance(device_id, str) or not device_id:
        raise InvalidAnswer(CLOUD_DEVICE_GROUPS_PATH, "a unit without an id")
    name = raw.get("deviceName")
    return Device(
        id=device_id,
        name=name.strip() if isinstance(name, str) else "",
        # dhwFlg is false even for a unit with a tank: tankStatus says it
        has_tank=bool(raw.get("tankStatus")),
        zone_ids=_zone_ids(raw.get("zoneStatus")),
        raw=raw,
    )


def _zone_ids(zones: Any) -> tuple[int, ...]:
    """The zones in use; one that isn't is listed with its id alone."""
    if not isinstance(zones, list):
        return ()
    return tuple(
        zone["zoneId"]
        for zone in zones
        if isinstance(zone, dict)
        and isinstance(zone.get("zoneId"), int)
        and "operationStatus" in zone
    )


async def list_devices(session: Session) -> list[Device]:
    """The account's Aquarea units."""
    return parse_devices(await session.request("GET", CLOUD_DEVICE_GROUPS_PATH))
