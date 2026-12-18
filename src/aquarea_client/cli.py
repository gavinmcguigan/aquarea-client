"""The aquarea command.

    aquarea login            log in, from the stored tokens if they're still good
    aquarea logout           forget the stored tokens
    aquarea devices          the account's Aquarea units
    aquarea status [UNIT]    what each unit (or one, by name or id) is doing now
    aquarea consumption [UNIT] [WHEN]
                             electricity used: a day's hours (2026-12-17, the
                             default today), a month's days (2026-12) or a
                             year's months (2026)
    aquarea timer show [UNIT] [--json]
                             each unit's weekly timer (--json: as a file for set)
    aquarea timer set UNIT FILE [--on | --off] [--yes]
                             save a weekly timer from a file, after showing what
                             changes and asking
    aquarea set UNIT [--on | --off] [--mode heat|cool|auto]
    aquarea set UNIT [--zone N] [--heat V] [--cool V]
    aquarea set UNIT [--tank on|off] [--tank-temperature T] [--force on|off]
                             change what a unit does now, after showing it and
                             asking (--yes doesn't ask); one of the three a time

The email comes from --email or $AQUAREA_EMAIL. The password, asked only
when signing in needs it, from $AQUAREA_PASSWORD, or typed in.
"""

import argparse
import asyncio
import getpass
import json
import os
import re
import sys
from collections.abc import Awaitable, Callable, Sequence
from datetime import date, datetime
from pathlib import Path

from aquarea_client.consumption import Usage, day_usage, month_usage, year_usage
from aquarea_client.control import set_tank, set_zone, switch
from aquarea_client.devices import Device, list_devices
from aquarea_client.errors import AquareaError, InvalidSetting, InvalidWeek
from aquarea_client.session import LoggedIn, Session
from aquarea_client.status import Direction, Mode, Status, Zone, get_status
from aquarea_client.store import FileTokenStore, default_path
from aquarea_client.timer import (
    DAYS,
    Slot,
    TimerMode,
    Week,
    days_to_json,
    get_week,
    parse_days,
    save_week,
)

HOW = {
    LoggedIn.STORED: "with the stored tokens",
    LoggedIn.REFRESHED: "with refreshed tokens",
    LoggedIn.SIGNED_IN: "with the password",
}


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="aquarea",
        description="Panasonic Aquarea heat pumps through Panasonic's cloud.",
    )
    p.add_argument(
        "--store",
        type=Path,
        default=None,
        help=f"where the login is kept (default {default_path()})",
    )
    commands = p.add_subparsers(dest="command", required=True)
    commands.add_parser("logout", help="forget the stored tokens")
    logged_in = [
        commands.add_parser("login", help="log in and count the Aquarea units"),
        commands.add_parser("devices", help="the account's Aquarea units"),
    ]
    status = commands.add_parser("status", help="what the units are doing now")
    status.add_argument("unit", nargs="?", help="one unit, by its name or id")
    logged_in.append(status)
    consumption = commands.add_parser("consumption", help="electricity used")
    consumption.add_argument("unit", nargs="?", help="one unit, by its name or id")
    consumption.add_argument(
        "when", nargs="?", help="2026-12-17 (hours), 2026-12 (days) or 2026 (months)"
    )
    logged_in.append(consumption)
    timer = commands.add_parser("timer", help="the weekly timers")
    timer_commands = timer.add_subparsers(dest="timer_command", required=True)
    show = timer_commands.add_parser("show", help="each unit's weekly timer")
    show.add_argument("unit", nargs="?", help="one unit, by its name or id")
    show.add_argument("--json", action="store_true", help="as a file for timer set")
    logged_in.append(show)
    save = timer_commands.add_parser("set", help="save a weekly timer from a file")
    save.add_argument("unit", help="the unit, by its name or id")
    save.add_argument("file", type=Path, help="the week, as timer show --json gives it")
    on_off = save.add_mutually_exclusive_group()
    on_off.add_argument("--on", action="store_true", help="the unit follows its timer")
    on_off.add_argument("--off", action="store_true", help="the unit ignores its timer")
    save.add_argument("--yes", action="store_true", help="don't ask")
    logged_in.append(save)
    change = commands.add_parser("set", help="change what a unit does now")
    change.add_argument("unit", help="the unit, by its name or id")
    power = change.add_mutually_exclusive_group()
    power.add_argument("--on", action="store_true", help="the zones on")
    power.add_argument("--off", action="store_true", help="the zones off")
    change.add_argument("--mode", choices=["heat", "cool", "auto"], help="with --on")
    change.add_argument("--zone", type=int, help="which zone (default: its only one)")
    change.add_argument("--heat", type=int, help="the zone's heating: shift or °C")
    change.add_argument("--cool", type=int, help="the zone's cooling, °C")
    change.add_argument("--tank", choices=["on", "off"], help="the tank on or off")
    change.add_argument("--tank-temperature", type=int, help="the tank's target, °C")
    change.add_argument("--force", choices=["on", "off"], help="heat the tank now")
    change.add_argument("--yes", action="store_true", help="don't ask")
    logged_in.append(change)
    for command in logged_in:
        command.add_argument("--email", help="the Panasonic ID email ($AQUAREA_EMAIL)")
    return p


def ask_password() -> str:
    password = os.environ.get("AQUAREA_PASSWORD")
    if password:
        return password
    if not sys.stdin.isatty():
        return ""
    return getpass.getpass("Panasonic ID password: ")


class UsageError(Exception):
    """Something wrong with what was asked, said as it is."""


# The commands that need a login

type Command = Callable[[argparse.Namespace, Session, LoggedIn], Awaitable[None]]


async def login(args: argparse.Namespace, session: Session, how: LoggedIn) -> None:
    count = len(await list_devices(session))
    units = "1 Aquarea unit" if count == 1 else f"{count} Aquarea units"
    print(f"Logged in {HOW[how]}: {units}.")


async def devices(args: argparse.Namespace, session: Session, how: LoggedIn) -> None:
    units = await list_devices(session)
    width = max((len(unit.name) for unit in units), default=0)
    for unit in units:
        tank = "tank" if unit.has_tank else "no tank"
        zones = ", ".join(str(zone) for zone in unit.zone_ids) or "none"
        print(f"{unit.name:<{width}}  {unit.id}  {tank}, zones {zones}")


async def status(args: argparse.Namespace, session: Session, how: LoggedIn) -> None:
    units = pick(await list_devices(session), args.unit)
    for n, unit in enumerate(units):
        if n:
            print()
        print_status(unit, await get_status(session, unit.id))


def pick(units: list[Device], wanted: str | None) -> list[Device]:
    """All the units, or the one named (by name, any case, or id)."""
    if wanted is None:
        return units
    found = [
        u for u in units if wanted in (u.id, u.name) or wanted.lower() == u.name.lower()
    ]
    if not found:
        names = ", ".join(u.name or u.id for u in units)
        raise UsageError(f"no unit {wanted!r}; there's {names}")
    return found


async def consumption(
    args: argparse.Namespace, session: Session, how: LoggedIn
) -> None:
    unit_arg, when_arg = args.unit, args.when
    if when_arg is None and unit_arg is not None and _period(unit_arg) is not None:
        unit_arg, when_arg = None, unit_arg  # aquarea consumption 2026-12
    today = datetime.now().astimezone().date()
    period = _period(when_arg) if when_arg else ("day", today)
    if period is None:
        raise UsageError(
            f"{when_arg!r} isn't a day (2026-12-17), month (2026-12) or year (2026)"
        )
    kind, when = period
    units = pick(await list_devices(session), unit_arg)
    for n, unit in enumerate(units):
        if n:
            print()
        if kind == "day":
            rows = await day_usage(session, unit.id, when)
            title, first = f"{when:%-d %b %Y}, by the hour", "Hour"
            label = "{:%H:%M}"
        elif kind == "month":
            rows = await month_usage(session, unit.id, when)
            title, first, label = f"{when:%B %Y}, by the day", "Day", "{:%a %-d}"
        else:
            rows = (await year_usage(session, unit.id, when)).months
            title, first, label = f"{when:%Y}, by the month", "Month", "{:%b %Y}"
        print(f"{unit.name or unit.id}, {title}")
        print_usage(rows, first, label)


def _period(text: str) -> tuple[str, date] | None:
    """('day', the day), ('month', its first day) or ('year', its December)."""
    for kind, form, pattern in (
        ("day", "%Y-%m-%d", r"\d{4}-\d{2}-\d{2}"),
        ("month", "%Y-%m", r"\d{4}-\d{2}"),
        ("year", "%Y", r"\d{4}"),
    ):
        if re.fullmatch(pattern, text):
            try:
                when = datetime.strptime(text, form).date()  # noqa: DTZ007 - a date
            except ValueError:
                return None
            return kind, when.replace(month=12) if kind == "year" else when
    return None


def print_usage(rows: list[Usage], first: str, label: str) -> None:
    header = (first, "Heat", "Cool", "Tank", "Total", "Outdoor")
    table = [
        (
            label.format(row.start),
            f"{row.heat_kwh:.2f}",
            f"{row.cool_kwh:.2f}",
            f"{row.tank_kwh:.2f}",
            f"{row.total_kwh:.2f}",
            ""
            if row.outdoor_temperature is None
            else f"{row.outdoor_temperature:.1f} °C",
        )
        for row in rows
    ]
    total = (
        "Total",
        f"{sum(r.heat_kwh for r in rows):.2f}",
        f"{sum(r.cool_kwh for r in rows):.2f}",
        f"{sum(r.tank_kwh for r in rows):.2f}",
        f"{sum(r.total_kwh for r in rows):.2f}",
        "kWh",
    )
    lines = [header, *table, total]
    widths = [max(len(line[i]) for line in lines) for i in range(len(header))]
    for line in lines:
        cells = [line[0].ljust(widths[0])] + [
            cell.rjust(width)
            for cell, width in zip(line[1:5], widths[1:5], strict=True)
        ]
        print(("  ".join(cells) + "  " + line[5]).rstrip())


async def timer(args: argparse.Namespace, session: Session, how: LoggedIn) -> None:
    if args.timer_command == "set":
        await timer_set(args, session)
        return
    units = pick(await list_devices(session), args.unit)
    if args.json:
        weeks = {u.name or u.id: await get_week(session, u.id) for u in units}
        files = {name: week_file(week) for name, week in weeks.items()}
        print(json.dumps(next(iter(files.values())) if args.unit else files, indent=2))
        return
    for n, unit in enumerate(units):
        if n:
            print()
        week = await get_week(session, unit.id)
        print(f"{unit.name or unit.id}: timer {'on' if week.on else 'off'}")
        for line in week_lines(week):
            print(line)


def week_file(week: Week) -> dict:
    """A week as timer set reads it: the cloud's own form."""
    return {"operation": 1 if week.on else 0, "timer": days_to_json(week.days)}


def read_week_file(path: Path) -> tuple[bool, tuple[tuple[Slot, ...], ...]]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except OSError as error:
        raise UsageError(f"can't read {path}: {error.strerror}") from None
    except ValueError as error:
        raise UsageError(f"{path} isn't JSON: {error}") from None
    if not isinstance(data, dict) or "timer" not in data:
        raise UsageError(f"{path} has no timer: write it as timer show --json gives it")
    try:
        days = parse_days(data["timer"])
    except AquareaError as error:
        raise UsageError(f"{path}: {error}") from None
    return data.get("operation") == 1, days


async def timer_set(args: argparse.Namespace, session: Session) -> None:
    (unit,) = pick(await list_devices(session), args.unit)[:1]
    on, days = read_week_file(args.file)
    on = True if args.on else False if args.off else on
    current = await get_week(session, unit.id)
    new = Week(on=on, days=days, ranges=current.ranges, raw={})
    changes = week_changes(current, new)
    name = unit.name or unit.id
    if not changes:
        print(f"{name}: nothing to change.")
        return
    print(f"{name}: what would change")
    for line in changes:
        print(line)
    if not args.yes and not confirm(f"Save this to {name}?"):
        print("Nothing was saved.")
        return
    try:
        await save_week(session, unit, days, on=on)
    except InvalidWeek as error:
        raise UsageError(
            "the week doesn't fit the unit; nothing was saved:\n  "
            + "\n  ".join(error.problems)
        ) from None
    print(f"Saved, and read back the same: {name}'s timer is {'on' if on else 'off'}.")


def week_changes(old: Week, new: Week) -> list[str]:
    lines = []
    if old.on != new.on:
        lines.append(
            f"  timer {'on' if old.on else 'off'} -> {'on' if new.on else 'off'}"
        )
    for day, before, after in zip(DAYS, old.days, new.days, strict=True):
        if before == after:
            continue
        lines.append(f"  {day}")
        lines += [f"    - {slot_line(slot, old)}" for slot in before] or [
            "    - no changes"
        ]
        lines += [f"    + {slot_line(slot, new)}" for slot in after] or [
            "    + no changes"
        ]
    return lines


def confirm(question: str) -> bool:
    if not sys.stdin.isatty():
        raise UsageError("not asked (no terminal); add --yes to save without asking")
    return input(f"{question} [y/N] ").strip().lower() in ("y", "yes")


TIMER_MODES = {
    TimerMode.OFF: "off",
    TimerMode.HEAT: "heat",
    TimerMode.COOL: "cool",
    TimerMode.AUTO: "auto",
}


def week_lines(week: Week) -> list[str]:
    """The week, days the same as the day before shown together."""
    lines: list[str] = []
    start = 0
    for end in range(1, len(DAYS) + 1):
        if end < len(DAYS) and week.days[end] == week.days[start]:
            continue
        days = DAYS[start] if end - 1 == start else f"{DAYS[start]} to {DAYS[end - 1]}"
        lines.append(f"  {days}")
        slots = week.days[start]
        lines += [f"    {slot_line(slot, week)}" for slot in slots] or [
            "    no changes"
        ]
        start = end
    return lines


def slot_line(slot: Slot, week: Week) -> str:
    unknown = f"mode {slot.raw.get('mode')}"
    parts = [TIMER_MODES[slot.mode] if slot.mode is not None else unknown]
    for zone in slot.zones:
        text = f"zone {zone.id} {'on' if zone.on else 'off'}"
        if (
            zone.on
            and slot.mode in (TimerMode.HEAT, TimerMode.AUTO)
            and zone.heat is not None
        ):
            text += " " + heat_text(zone.id, zone.heat, week)
        if (
            zone.on
            and slot.mode in (TimerMode.COOL, TimerMode.AUTO)
            and zone.cool is not None
        ):
            text += f" cool {zone.cool} °C"
        parts.append(text)
    if slot.tank_on is not None:
        tank = f"tank {'on' if slot.tank_on else 'off'}"
        if slot.tank_on and slot.tank_temperature is not None:
            tank += f" {slot.tank_temperature} °C"
        parts.append(tank)
    return f"{slot.start:%H:%M}  " + ", ".join(parts)


def heat_text(zone_id: int, value: int, week: Week) -> str:
    """A shift of the curve if the zone's heating range goes below 0, else °C."""
    ranges = week.ranges.zones if week.ranges else ()
    heat = next((r.heat for r in ranges if r.id == zone_id), None)
    return f"{value:+d}" if heat is not None and heat[0] < 0 else f"{value} °C"


REQUEST_MODES = {"heat": TimerMode.HEAT, "cool": TimerMode.COOL, "auto": TimerMode.AUTO}


async def set_command(
    args: argparse.Namespace, session: Session, how: LoggedIn
) -> None:
    """One change: the unit (on, off, mode), a zone, or the tank."""
    given = {
        "unit": args.on or args.off or args.mode is not None,
        "zone": any(v is not None for v in (args.zone, args.heat, args.cool)),
        "tank": any(
            v is not None for v in (args.tank, args.tank_temperature, args.force)
        ),
    }
    parts = [part for part, yes in given.items() if yes]
    if not parts:
        raise UsageError("nothing to change: see aquarea set --help")
    if len(parts) > 1:
        raise UsageError(
            "one at a time: the unit (--on, --off, --mode), a zone, the tank"
        )
    if args.mode is not None and not args.on:
        raise UsageError("--mode goes with --on")
    (unit,) = pick(await list_devices(session), args.unit)[:1]
    name = unit.name or unit.id
    status = await get_status(session, unit.id, stored_if_live_fails=False)
    what, send = CHANGES[parts[0]](args, session, status)
    print(f"{name}: {what}")
    if not args.yes and not confirm(f"Send this to {name}?"):
        print("Nothing was sent.")
        return
    try:
        await send()
    except InvalidSetting as error:
        raise UsageError(f"{error}; nothing was sent") from None
    print("Sent. The status may take a minute to show it.")


type Change = tuple[str, Callable[[], Awaitable[None]]]


def unit_change(args: argparse.Namespace, session: Session, status: Status) -> Change:
    if args.off:
        return "zones off", lambda: switch(session, status, on=False)
    mode = REQUEST_MODES.get(args.mode) if args.mode else None
    what = f"zones on, {args.mode}" if args.mode else "zones on, in its mode"
    return what, lambda: switch(session, status, on=True, mode=mode)


def zone_change(args: argparse.Namespace, session: Session, status: Status) -> Change:
    if args.zone is not None:
        zone_id = args.zone
    elif len(status.zones) == 1:
        zone_id = status.zones[0].id
    else:
        ids = ", ".join(str(z.id) for z in status.zones)
        raise UsageError(f"which zone? --zone {ids}")
    bits = []
    if args.heat is not None:
        bits.append(f"heating {args.heat}")
    if args.cool is not None:
        bits.append(f"cooling {args.cool} °C")
    what = f"zone {zone_id}: " + (", ".join(bits) or "nothing")
    return what, lambda: set_zone(
        session, status, zone_id, heat=args.heat, cool=args.cool
    )


def tank_change(args: argparse.Namespace, session: Session, status: Status) -> Change:
    bits = []
    if args.tank is not None:
        bits.append(f"tank {args.tank}")
    if args.tank_temperature is not None:
        bits.append(f"tank to {args.tank_temperature} °C")
    if args.force is not None:
        bits.append(f"forcing {args.force}")
    on = None if args.tank is None else args.tank == "on"
    force = None if args.force is None else args.force == "on"
    return ", ".join(bits), lambda: set_tank(
        session, status, on=on, temperature=args.tank_temperature, force=force
    )


CHANGES = {"unit": unit_change, "zone": zone_change, "tank": tank_change}


MODES = {
    Mode.OFF: "off",
    Mode.HEAT: "heat",
    Mode.COOL: "cool",
    Mode.AUTO_HEAT: "auto (heating)",
    Mode.AUTO_COOL: "auto (cooling)",
}
DIRECTIONS = {
    Direction.IDLE: "idle",
    Direction.ZONES: "water to the zones",
    Direction.TANK: "heating the tank",
}


def degrees(value: int | None) -> str:
    return "no reading" if value is None else f"{value} °C"


HEATING = {Mode.HEAT, Mode.AUTO_HEAT, Mode.AUTO_COOL, Mode.OFF, None}
COOLING = {Mode.COOL, Mode.AUTO_HEAT, Mode.AUTO_COOL, Mode.OFF, None}


def zone_line(zone: Zone, mode: Mode | None) -> str:
    """The zone, with the targets its mode uses (both when off or auto)."""
    parts = ["on" if zone.on else "off", degrees(zone.temperature)]
    if zone.heat_target is not None and mode in HEATING:
        if zone.on_curve:
            parts.append(f"heating {zone.heat_target:+d} on the curve")
        else:
            parts.append(f"heating to {zone.heat_target} °C")
    if zone.cool_target is not None and mode in COOLING:
        parts.append(f"cooling to {zone.cool_target} °C")
    return ", ".join(parts)


def print_status(unit: Device, s: Status) -> None:
    rows: list[tuple[str, str]] = []
    unknown = f"unknown ({s.raw.get('operationMode')})"
    mode = MODES[s.mode] if s.mode is not None else unknown
    direction = DIRECTIONS[s.direction] if s.direction is not None else "unknown"
    rows.append(("Mode", f"{mode}, {direction}"))
    rows.append(("Outdoor", degrees(s.outdoor_temperature)))
    for zone in s.zones:
        rows.append((f"Zone {zone.id}", zone_line(zone, s.mode)))
    if s.tank is not None:
        tank = ["on" if s.tank.on else "off", degrees(s.tank.temperature)]
        if s.tank.target is not None:
            tank.append(f"target {s.tank.target} °C")
        rows.append(("Tank", ", ".join(tank)))
    extras = [f"pump {'on' if s.pump_on else 'off'}"]
    if s.quiet_mode:
        extras.append(f"quiet {s.quiet_mode}")
    for on, what in (
        (s.defrosting, "defrosting"),
        (s.force_hot_water, "hot water forced"),
        (s.force_heater, "heater forced"),
        (s.holiday, "holiday"),
        (bool(s.powerful), "powerful"),
    ):
        if on:
            extras.append(what)
    rows.append(("Also", ", ".join(extras)))
    faults = "; ".join(f"{f.code} {f.message}".strip() for f in s.faults) or "none"
    rows.append(("Faults", faults))
    print(
        f"{unit.name or unit.id}{'' if s.live else ' (stored, the live read failed)'}"
    )
    width = max(len(label) for label, _ in rows)
    for label, value in rows:
        print(f"  {label:<{width}}  {value}")


COMMANDS: dict[str, Command] = {
    "login": login,
    "devices": devices,
    "status": status,
    "consumption": consumption,
    "timer": timer,
    "set": set_command,
}


async def run(
    args: argparse.Namespace,
    make_session: Callable[..., Session] = Session,
) -> int:
    store = FileTokenStore(args.store)
    if args.command == "logout":
        await store.clear()
        print("Logged out: the stored tokens are gone.")
        return 0
    email = args.email or os.environ.get("AQUAREA_EMAIL")
    if not email:
        print("aquarea: no email; give --email or set AQUAREA_EMAIL", file=sys.stderr)
        return 2
    try:
        async with make_session(email, ask_password, store=store) as session:
            how = await session.login()
            await COMMANDS[args.command](args, session, how)
    except UsageError as error:
        print(f"aquarea: {error}", file=sys.stderr)
        return 2
    except AquareaError as error:
        print(f"aquarea: {type(error).__name__}: {error}", file=sys.stderr)
        return 1
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    return asyncio.run(run(parser().parse_args(argv)))


if __name__ == "__main__":
    raise SystemExit(main())
