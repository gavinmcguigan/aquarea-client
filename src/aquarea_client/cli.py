"""The aquarea command.

    aquarea login     log in, from the stored tokens if they're still good
    aquarea logout    forget the stored tokens
    aquarea devices   the account's Aquarea units

The email comes from --email or $AQUAREA_EMAIL. The password, asked only
when signing in needs it, from $AQUAREA_PASSWORD, or typed in.
"""

import argparse
import asyncio
import getpass
import os
import sys
from collections.abc import Callable, Sequence
from pathlib import Path

from aquarea_client.devices import Device, list_devices
from aquarea_client.errors import AquareaError
from aquarea_client.session import LoggedIn, Session
from aquarea_client.store import FileTokenStore, default_path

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
    login = commands.add_parser("login", help="log in and count the Aquarea units")
    commands.add_parser("logout", help="forget the stored tokens")
    devices = commands.add_parser("devices", help="the account's Aquarea units")
    for command in (login, devices):
        command.add_argument("--email", help="the Panasonic ID email ($AQUAREA_EMAIL)")
    return p


def ask_password() -> str:
    password = os.environ.get("AQUAREA_PASSWORD")
    if password:
        return password
    if not sys.stdin.isatty():
        return ""
    return getpass.getpass("Panasonic ID password: ")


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
            units = await list_devices(session)
    except AquareaError as error:
        print(f"aquarea: {type(error).__name__}: {error}", file=sys.stderr)
        return 1
    if args.command == "devices":
        print_devices(units)
        return 0
    count = len(units)
    units_text = "1 Aquarea unit" if count == 1 else f"{count} Aquarea units"
    print(f"Logged in {HOW[how]}: {units_text}.")
    return 0


def print_devices(units: list[Device]) -> None:
    """One line per unit: its name, id, tank and zones."""
    width = max((len(unit.name) for unit in units), default=0)
    for unit in units:
        tank = "tank" if unit.has_tank else "no tank"
        zones = ", ".join(str(zone) for zone in unit.zone_ids) or "none"
        print(f"{unit.name:<{width}}  {unit.id}  {tank}, zones {zones}")


def main(argv: Sequence[str] | None = None) -> int:
    return asyncio.run(run(parser().parse_args(argv)))


if __name__ == "__main__":
    raise SystemExit(main())
