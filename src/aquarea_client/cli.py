"""The aquarea command.

    aquarea login     log in, from the stored tokens if they're still good
    aquarea logout    forget the stored tokens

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
    login.add_argument("--email", help="the Panasonic ID email ($AQUAREA_EMAIL)")
    commands.add_parser("logout", help="forget the stored tokens")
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
            count = len(await session.aquarea_devices())
    except AquareaError as error:
        print(f"aquarea: {type(error).__name__}: {error}", file=sys.stderr)
        return 1
    units = "1 Aquarea unit" if count == 1 else f"{count} Aquarea units"
    print(f"Logged in {HOW[how]}: {units}.")
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    return asyncio.run(run(parser().parse_args(argv)))


if __name__ == "__main__":
    raise SystemExit(main())
