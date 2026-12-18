# aquarea-client

An async Python client for Panasonic Aquarea air-to-water heat pumps, through Panasonic's cloud (the
Comfort Cloud app's API): status, consumption, control, and the weekly timer (read and save), which
other clients don't cover.

> Not affiliated with or endorsed by Panasonic. Aquarea and Comfort Cloud are trademarks of
> Panasonic Corporation. Panasonic doesn't document this API; it was worked out from the app and
> may change without notice.

Status: early.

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
