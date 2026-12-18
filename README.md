# aquarea-client

An async Python client for Panasonic Aquarea air-to-water heat pumps, through Panasonic's cloud (the
Comfort Cloud app's API): status, consumption, control, and the weekly timer (read and save), which
other clients don't cover.

> Not affiliated with or endorsed by Panasonic. Aquarea and Comfort Cloud are trademarks of
> Panasonic Corporation. Panasonic doesn't document this API; it was worked out from the app and
> may change without notice.

Status: early.

## Your login

You need the Panasonic ID (email and password) you use in the Comfort Cloud app; the
units must already be added to that account in the app.

The command line reads it from the environment: `AQUAREA_EMAIL` (or `--email`) and
`AQUAREA_PASSWORD` (or it asks for it, only when it has to sign in). To keep them in a
file, write a `.env`:

```sh
AQUAREA_EMAIL=you@example.com
AQUAREA_PASSWORD=your-password
```

and load it into your shell before running `aquarea`:

```console
$ set -a; . ./.env; set +a
```

Keep it out of version control (`.env` is in this repo's `.gitignore`) and readable only
by you (`chmod 600 .env`). After the first sign-in the password isn't needed again until
Panasonic ID refuses to refresh the stored login.

The library itself reads no environment or file: pass the email and password (or a
function returning the password) to `Session`.

## Logging in

```python
from aquarea_client.devices import list_devices
from aquarea_client.session import Session
from aquarea_client.store import FileTokenStore

async with Session(email, password, store=FileTokenStore()) as session:
    await session.login()
    devices = await list_devices(session)
```

A login starts from the store. Expired tokens are refreshed; the password is
used only when there are none, or Panasonic ID refuses the refresh. The
password may be a function, asked only then. `FileTokenStore` keeps the login
in `~/.config/aquarea-client/tokens.json`, readable only by you; any object
with `load`, `save` and `clear` can stand in for it.

## Command line

```console
$ export AQUAREA_EMAIL=you@example.com
$ aquarea login
Panasonic ID password:
Logged in with the password: 2 Aquarea units.
$ aquarea login
Logged in with the stored tokens: 2 Aquarea units.
$ aquarea devices
Secondary  B000000002  no tank, zones 1
Main       B000000001  tank, zones 1
$ aquarea status main
Main
  Mode     heat, water to the zones
  Outdoor  12 °C
  Zone 1   on, 32 °C, heating +2 on the curve
  Tank     on, 49 °C, target 48 °C
  Also     pump on, quiet 1
  Faults   none
$ aquarea consumption main 2026-12
Main, December 2026, by the day
Day      Heat  Cool   Tank  Total  Outdoor
Tue 1   10.88  0.00   1.26  12.15  10.0 °C
...
$ aquarea timer show main
Main: timer off
  Monday to Sunday
    11:00  heat, zone 1 on +2, tank off
    13:30  heat, zone 1 on +2, tank on 46 °C
    16:00  heat, zone 1 on +0, tank off
$ aquarea logout
Logged out: the stored tokens are gone.
```

`aquarea timer show main --json > week.json` writes a unit's week to a file;
`aquarea timer set main week.json` saves it back, after showing what would
change and asking (`--yes` doesn't ask; `--on` or `--off` says whether the unit
follows it). The week is checked against the values the unit takes first, and
read back after.

`aquarea set` changes what a unit does now, one thing a time, after showing it
and asking: the unit (`--on`, `--off`, `--mode heat|cool|auto`), a zone
(`--heat`, a shift or °C as the zone is set up; `--cool`), or the tank
(`--tank on|off`, `--tank-temperature`, `--force on|off`). Values are checked
against the unit's own ranges first; nothing is sent if one doesn't fit.

`aquarea consumption` takes a day (`2026-12-17`, its hours; today by default), a
month (`2026-12`, its days) or a year (`2026`, its months). `--store PATH` keeps
the login somewhere else.

## What's known about the API

Every request goes through one route, `POST https://accsmart.panasonic.com/remote/v1/app/common/transfer`,
naming the real request in its body:

```json
{"apiName": "/remote/v1/api/data/weeklyTimer?gwid=<device id>", "requestMethod": "GET"}
```

| Request | Method | What |
| --- | --- | --- |
| `/remote/v1/api/devices?gwid=&deviceDirect=1` | GET | a unit's live status (`0`: the cloud's stored one) |
| `/remote/v1/api/consumption` | POST | consumption by hour, day or month |
| `/remote/v1/api/data/weeklyTimer?gwid=` | GET | the weekly timer, and the ranges its values may take |
| `/remote/v1/api/data/weeklyTimer` | POST | save the weekly timer (the whole week) |
| `/remote/v1/api/data/weeklyTimer/favoriteTimer?gwid=` | GET | saved weekly timers |
| `/remote/v1/api/setup/system?gwid=` | GET | firmware, zones, eco/comfort offsets |

The weekly timer: `operation` 0 (off) or 1 (on); `timer` is 7 days, **Monday first**, each a
`patternList` of 6 slots (unused ones `{}`). A slot: `startTime` ("HH:MM"), `mode` (2 heat),
`zone1OnOff`, `zone1Heat` (the shift, or a water temperature, as the zone is set up), `zone1Cool`;
a unit with a tank also `tankOnOff` and `tankTemperature` (99: not set). Saving answers
`{"result": 0}`. See `examples/` for real answers.

Sterilisation (legionella) isn't in the cloud at all: it's set on the unit's remote.
