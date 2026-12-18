"""A unit's system settings: how it's set up, as the cloud has it."""

from dataclasses import dataclass, field
from typing import Any

from aquarea_client.errors import InvalidAnswer
from aquarea_client.session import Session


@dataclass(frozen=True, slots=True)
class SystemZone:
    id: int
    name: str  # the cloud's ("zone1")


@dataclass(frozen=True, slots=True)
class System:
    firmware: str
    name: str  # as named in the app, without spaces around it
    zones: tuple[SystemZone, ...]  # the zones set up
    cool_mode: int | None  # as the cloud numbers it: 2 seen on units that cool
    eco_heat: int | None  # the shifts the eco and comfort buttons make
    eco_cool: int | None
    comfort_heat: int | None
    comfort_cool: int | None
    raw: dict[str, Any] = field(repr=False, compare=False)


def system_api(device_id: str) -> str:
    return f"/remote/v1/api/setup/system?gwid={device_id}"


def _int(raw: dict[str, Any], key: str) -> int | None:
    value = raw.get(key)
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _text(raw: dict[str, Any], key: str) -> str:
    value = raw.get(key)
    return value.strip() if isinstance(value, str) else ""


def parse_system(answer: Any) -> System:
    """A system settings answer (see examples/setup_system_main.json)."""
    if not isinstance(answer, dict):
        raise InvalidAnswer("system", "not a JSON object")
    zones = tuple(
        SystemZone(zone_id, _text(answer, f"zone{zone_id}Name") or f"zone{zone_id}")
        for zone_id in (1, 2)
        if answer.get(f"zone{zone_id}Flg") is True
    )
    return System(
        firmware=_text(answer, "firmwareVersion"),
        name=_text(answer, "a2wName"),
        zones=zones,
        cool_mode=_int(answer, "coolMode"),
        eco_heat=_int(answer, "ecoHeat"),
        eco_cool=_int(answer, "ecoCool"),
        comfort_heat=_int(answer, "comfortHeat"),
        comfort_cool=_int(answer, "comfortCool"),
        raw=answer,
    )


async def get_system(session: Session, device_id: str) -> System:
    """A unit's system settings."""
    return parse_system(await session.transfer(system_api(device_id)))
