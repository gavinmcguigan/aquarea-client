import functools

import pytest
from fake_cloud import FakeCloud, start
from fake_panasonic_id import EMAIL, PASSWORD

from aquarea_client import cli
from aquarea_client.session import Session
from aquarea_client.store import FileTokenStore


async def aquarea(argv, fake, capsys):
    server, base = await start(fake)
    try:
        args = cli.parser().parse_args(argv)
        make = functools.partial(Session, auth_base=base, cloud_base=base)
        code = await cli.run(args, make)
    finally:
        await server.close()
    out, err = capsys.readouterr()
    return code, out, err


@pytest.fixture
def env(monkeypatch):
    monkeypatch.setenv("AQUAREA_EMAIL", EMAIL)
    monkeypatch.setenv("AQUAREA_PASSWORD", PASSWORD)
    return monkeypatch


async def test_login_twice_the_second_from_the_store(env, tmp_path, capsys):
    store = str(tmp_path / "tokens.json")
    fake = FakeCloud()
    code, out, _ = await aquarea(["--store", store, "login"], fake, capsys)
    assert (code, out) == (0, "Logged in with the password: 2 Aquarea units.\n")
    env.delenv("AQUAREA_PASSWORD")
    code, out, _ = await aquarea(["--store", store, "login"], fake, capsys)
    assert (code, out) == (0, "Logged in with the stored tokens: 2 Aquarea units.\n")


async def test_login_never_prints_a_secret(env, tmp_path, capsys):
    _, out, err = await aquarea(
        ["--store", str(tmp_path / "t.json"), "login"], FakeCloud(), capsys
    )
    for secret in (EMAIL, PASSWORD, "access-1", "refresh-1", "client-1"):
        assert secret not in out + err


async def test_logout_forgets_the_tokens(env, tmp_path, capsys):
    store = tmp_path / "tokens.json"
    await aquarea(["--store", str(store), "login"], FakeCloud(), capsys)
    assert store.exists()
    code, out, _ = await aquarea(["--store", str(store), "logout"], FakeCloud(), capsys)
    assert (code, out) == (0, "Logged out: the stored tokens are gone.\n")
    assert not store.exists()
    assert await FileTokenStore(store).load() is None


async def test_login_without_an_email(env, tmp_path, capsys):
    env.delenv("AQUAREA_EMAIL")
    code, _, err = await aquarea(
        ["--store", str(tmp_path / "t.json"), "login"], FakeCloud(), capsys
    )
    assert code == 2
    assert "AQUAREA_EMAIL" in err


async def test_login_needing_a_password_it_hasnt_got(env, tmp_path, capsys):
    env.delenv("AQUAREA_PASSWORD")
    env.setattr("sys.stdin.isatty", lambda: False)
    code, _, err = await aquarea(
        ["--store", str(tmp_path / "t.json"), "login"], FakeCloud(), capsys
    )
    assert code == 1
    assert "PasswordNeeded" in err


async def test_login_email_from_the_option(env, tmp_path, capsys):
    env.delenv("AQUAREA_EMAIL")
    argv = ["--store", str(tmp_path / "t.json"), "login", "--email", EMAIL]
    code, _, _ = await aquarea(argv, FakeCloud(), capsys)
    assert code == 0


async def test_devices_one_line_each(env, tmp_path, capsys):
    argv = ["--store", str(tmp_path / "t.json"), "devices"]
    code, out, _ = await aquarea(argv, FakeCloud(), capsys)
    assert code == 0
    assert out == (
        "Secondary  B000000002  no tank, zones 1\n"
        "Main       B000000001  tank, zones 1\n"
    )


def with_status() -> FakeCloud:
    from aquarea_client.status import device_status_api
    from examples import example

    return FakeCloud(
        transfers={
            device_status_api("B000000001", live=True): (
                200,
                example("status_main.json"),
            ),
            device_status_api("B000000002", live=True): (
                200,
                example("status_secondary.json"),
            ),
        }
    )


async def test_status_of_every_unit(env, tmp_path, capsys):
    argv = ["--store", str(tmp_path / "t.json"), "status"]
    code, out, _ = await aquarea(argv, with_status(), capsys)
    assert code == 0
    assert out == (
        "Secondary\n"
        "  Mode     heat, water to the zones\n"
        "  Outdoor  12 °C\n"
        "  Zone 1   on, 33 °C, heating +2 on the curve\n"
        "  Also     pump on, quiet 1\n"
        "  Faults   none\n"
        "\n"
        "Main\n"
        "  Mode     heat, water to the zones\n"
        "  Outdoor  12 °C\n"
        "  Zone 1   on, 32 °C, heating +2 on the curve\n"
        "  Tank     on, 49 °C, target 48 °C\n"
        "  Also     pump on, quiet 1\n"
        "  Faults   none\n"
    )


@pytest.mark.parametrize("unit", ["main", "Main", "B000000001"])
async def test_status_of_one_unit(env, tmp_path, capsys, unit):
    argv = ["--store", str(tmp_path / "t.json"), "status", unit]
    code, out, _ = await aquarea(argv, with_status(), capsys)
    assert code == 0
    assert out.splitlines()[0] == "Main"
    assert "Secondary" not in out


async def test_status_of_no_such_unit(env, tmp_path, capsys):
    argv = ["--store", str(tmp_path / "t.json"), "status", "attic"]
    code, _, err = await aquarea(argv, with_status(), capsys)
    assert code == 2
    assert err == "aquarea: no unit 'attic'; there's Secondary, Main\n"


def test_a_zone_shows_the_targets_its_mode_uses():
    from aquarea_client.cli import zone_line
    from aquarea_client.status import Mode, parse_status
    from examples import example

    (zone,) = parse_status("B1", example("status_main.json")).zones
    assert zone_line(zone, Mode.HEAT) == "on, 32 °C, heating +2 on the curve"
    assert zone_line(zone, Mode.COOL) == "on, 32 °C, cooling to 7 °C"
    both = "on, 32 °C, heating +2 on the curve, cooling to 7 °C"
    assert zone_line(zone, Mode.AUTO_HEAT) == both
    assert zone_line(zone, None) == both


def with_consumption(answer: dict) -> FakeCloud:
    from aquarea_client.consumption import CONSUMPTION_API

    return FakeCloud(transfers={CONSUMPTION_API: (200, answer)})


async def test_consumption_of_a_day(env, tmp_path, capsys):
    answer = {
        "historyDataList": [
            {"dataTime": "20261217 00", "heatConsumption": 0.061, "outdoorTemp": 10.25},
            {"dataTime": "20261217 01", "tankConsumption": 1.2, "outdoorTemp": 9.75},
            {"dataTime": "20261217 02"},
        ]
    }
    argv = ["--store", str(tmp_path / "t.json"), "consumption", "main", "2026-12-17"]
    code, out, _ = await aquarea(argv, with_consumption(answer), capsys)
    assert code == 0
    assert out == (
        "Main, 17 Dec 2026, by the hour\n"
        "Hour   Heat  Cool  Tank  Total  Outdoor\n"
        "00:00  0.06  0.00  0.00   0.06  10.2 °C\n"
        "01:00  0.00  0.00  1.20   1.20  9.8 °C\n"
        "02:00  0.00  0.00  0.00   0.00\n"
        "Total  0.06  0.00  1.20   1.26  kWh\n"
    )


async def test_consumption_of_a_month_for_every_unit(env, tmp_path, capsys):
    from examples import example

    fake = with_consumption(example("consumption_month_main.json"))
    argv = ["--store", str(tmp_path / "t.json"), "consumption", "2026-12"]
    code, out, _ = await aquarea(argv, fake, capsys)
    assert code == 0
    assert "Secondary, December 2026, by the day" in out
    assert "Main, December 2026, by the day" in out
    assert "Tue 1   10.88  0.00   1.26  12.15  10.0 °C" in out
    assert [t["bodyParam"]["date"] for t in fake.transfer_seen] == ["20261201"] * 2


async def test_consumption_of_a_year(env, tmp_path, capsys):
    from examples import example

    fake = with_consumption(example("consumption_year_main.json"))
    argv = ["--store", str(tmp_path / "t.json"), "consumption", "main", "2026"]
    code, out, _ = await aquarea(argv, fake, capsys)
    assert code == 0
    assert out.splitlines()[0] == "Main, 2026, by the month"
    assert fake.transfer_seen[0]["bodyParam"]["date"] == "20261201"


async def test_consumption_today_by_default(env, tmp_path, capsys):
    from datetime import datetime

    fake = with_consumption({"historyDataList": []})
    argv = ["--store", str(tmp_path / "t.json"), "consumption", "main"]
    code, _, _ = await aquarea(argv, fake, capsys)
    assert code == 0
    today = datetime.now().astimezone().strftime("%Y%m%d")
    assert fake.transfer_seen[0]["bodyParam"]["date"] == today


@pytest.mark.parametrize("when", ["yesterday", "2026-13", "2026-02-30", "26"])
async def test_consumption_of_no_such_period(env, tmp_path, capsys, when):
    argv = ["--store", str(tmp_path / "t.json"), "consumption", "main", when]
    code, _, err = await aquarea(argv, with_consumption({}), capsys)
    assert code == 2
    assert "isn't a day" in err or "no unit" in err


def with_timers(main: dict | None = None) -> FakeCloud:
    from aquarea_client.timer import weekly_timer_api
    from examples import example

    return FakeCloud(
        transfers={
            weekly_timer_api("B000000001"): (
                200,
                main or example("weekly_timer_main.json"),
            ),
            weekly_timer_api("B000000002"): (
                200,
                example("weekly_timer_secondary.json"),
            ),
        }
    )


async def test_timer_show(env, tmp_path, capsys):
    argv = ["--store", str(tmp_path / "t.json"), "timer", "show"]
    code, out, _ = await aquarea(argv, with_timers(), capsys)
    assert code == 0
    assert out == (
        "Secondary: timer off\n"
        "  Monday to Sunday\n"
        "    11:00  heat, zone 1 on +2\n"
        "    16:00  heat, zone 1 on +0\n"
        "\n"
        "Main: timer off\n"
        "  Monday to Sunday\n"
        "    11:00  heat, zone 1 on +2, tank off\n"
        "    13:30  heat, zone 1 on +2, tank on 46 °C\n"
        "    16:00  heat, zone 1 on +0, tank off\n"
    )


async def test_timer_show_days_apart_and_water_temperatures(env, tmp_path, capsys):
    from examples import example

    main = example("weekly_timer_main.json")
    main["weeklyTimer"]["operation"] = 1
    days = main["weeklyTimer"]["timer"]
    days[5]["patternList"] = [{}] * 6  # Saturday: nothing
    days[6]["patternList"][0]["zone1OnOff"] = 0  # Sunday: the zone off at 11
    main["status"]["zoneStatus"][0].update(heatMin=20, heatMax=55)
    for day in days[:5]:
        day["patternList"][0]["zone1Heat"] = 35
    argv = ["--store", str(tmp_path / "t.json"), "timer", "show", "main"]
    code, out, _ = await aquarea(argv, with_timers(main), capsys)
    assert code == 0
    assert out == (
        "Main: timer on\n"
        "  Monday to Friday\n"
        "    11:00  heat, zone 1 on 35 °C, tank off\n"
        "    13:30  heat, zone 1 on 2 °C, tank on 46 °C\n"
        "    16:00  heat, zone 1 on 0 °C, tank off\n"
        "  Saturday\n"
        "    no changes\n"
        "  Sunday\n"
        "    11:00  heat, zone 1 off, tank off\n"
        "    13:30  heat, zone 1 on 2 °C, tank on 46 °C\n"
        "    16:00  heat, zone 1 on 0 °C, tank off\n"
    )


async def test_timer_show_json_for_one_unit(env, tmp_path, capsys):
    import json

    from examples import example

    argv = ["--store", str(tmp_path / "t.json"), "timer", "show", "main", "--json"]
    code, out, _ = await aquarea(argv, with_timers(), capsys)
    assert code == 0
    timer = example("weekly_timer_main.json")["weeklyTimer"]
    assert json.loads(out) == {"operation": timer["operation"], "timer": timer["timer"]}


def week_file(tmp_path, change=None, operation=0):
    import json

    from examples import example

    timer = example("weekly_timer_main.json")["weeklyTimer"]["timer"]
    if change:
        change(timer)
    path = tmp_path / "week.json"
    path.write_text(json.dumps({"operation": operation, "timer": timer}))
    return str(path)


def monday_at_ten(timer):
    timer[0]["patternList"][0]["startTime"] = "10:00"


async def test_timer_set_shows_saves_and_reads_back(env, tmp_path, capsys):
    from test_timer_save import TimerCloud

    fake = TimerCloud()
    path = week_file(tmp_path, monday_at_ten)
    argv = [
        "--store",
        str(tmp_path / "t.json"),
        "timer",
        "set",
        "main",
        path,
        "--on",
        "--yes",
    ]
    code, out, _ = await aquarea(argv, fake, capsys)
    assert code == 0
    assert out == (
        "Main: what would change\n"
        "  timer off -> on\n"
        "  Monday\n"
        "    - 11:00  heat, zone 1 on +2, tank off\n"
        "    - 13:30  heat, zone 1 on +2, tank on 46 °C\n"
        "    - 16:00  heat, zone 1 on +0, tank off\n"
        "    + 10:00  heat, zone 1 on +2, tank off\n"
        "    + 13:30  heat, zone 1 on +2, tank on 46 °C\n"
        "    + 16:00  heat, zone 1 on +0, tank off\n"
        "Saved, and read back the same: Main's timer is on.\n"
    )
    assert fake.timer["weeklyTimer"]["operation"] == 1


async def test_timer_set_with_nothing_to_change(env, tmp_path, capsys):
    from test_timer_save import TimerCloud

    fake = TimerCloud()
    argv = [
        "--store",
        str(tmp_path / "t.json"),
        "timer",
        "set",
        "main",
        week_file(tmp_path),
    ]
    code, out, _ = await aquarea(argv, fake, capsys)
    assert (code, out) == (0, "Main: nothing to change.\n")
    assert len(fake.transfer_seen) == 1  # read, nothing sent


async def test_timer_set_asks_and_a_no_saves_nothing(env, tmp_path, capsys):
    from test_timer_save import TimerCloud

    env.setattr("sys.stdin.isatty", lambda: True)
    env.setattr("builtins.input", lambda question: "n")
    fake = TimerCloud()
    argv = [
        "--store",
        str(tmp_path / "t.json"),
        "timer",
        "set",
        "main",
        week_file(tmp_path, monday_at_ten),
    ]
    code, out, _ = await aquarea(argv, fake, capsys)
    assert code == 0
    assert out.endswith("Nothing was saved.\n")
    assert len(fake.transfer_seen) == 1


async def test_timer_set_without_a_terminal_needs_yes(env, tmp_path, capsys):
    from test_timer_save import TimerCloud

    env.setattr("sys.stdin.isatty", lambda: False)
    fake = TimerCloud()
    argv = [
        "--store",
        str(tmp_path / "t.json"),
        "timer",
        "set",
        "main",
        week_file(tmp_path, monday_at_ten),
    ]
    code, _, err = await aquarea(argv, fake, capsys)
    assert code == 2
    assert "--yes" in err
    assert len(fake.transfer_seen) == 1


async def test_timer_set_a_week_that_doesnt_fit(env, tmp_path, capsys):
    from test_timer_save import TimerCloud

    def too_hot(timer):
        timer[2]["patternList"][1]["tankTemperature"] = 80

    fake = TimerCloud()
    argv = [
        "--store",
        str(tmp_path / "t.json"),
        "timer",
        "set",
        "main",
        week_file(tmp_path, too_hot),
        "--yes",
    ]
    code, _, err = await aquarea(argv, fake, capsys)
    assert code == 2
    assert err == (
        "aquarea: the week doesn't fit the unit; nothing was saved:\n"
        "  Wednesday 13:30: tank 80 °C, outside 40 to 65\n"
    )
    assert all(t["requestMethod"] == "GET" for t in fake.transfer_seen)


@pytest.mark.parametrize(
    ("content", "says"),
    [
        (None, "can't read"),
        ("{", "isn't JSON"),
        ("[]", "has no timer"),
        ('{"timer": []}', "seven days"),
    ],
)
async def test_timer_set_a_file_it_cant_use(env, tmp_path, capsys, content, says):
    from test_timer_save import TimerCloud

    path = tmp_path / "week.json"
    if content is not None:
        path.write_text(content)
    argv = [
        "--store",
        str(tmp_path / "t.json"),
        "timer",
        "set",
        "main",
        str(path),
        "--yes",
    ]
    code, _, err = await aquarea(argv, TimerCloud(), capsys)
    assert code == 2
    assert says in err


class SetCloud(FakeCloud):
    """Answers a unit's status, and takes changes."""

    def __init__(self) -> None:
        super().__init__()

    async def transfer(self, request):
        import json as json_module

        from aiohttp import web

        from examples import example

        body = await request.json()
        self.transfer_seen.append(body)
        if body["requestMethod"] == "GET":
            name = (
                "status_main.json"
                if "B000000001" in body["apiName"]
                else "status_secondary.json"
            )
            return web.json_response(example(name))
        return web.Response(text=json_module.dumps({"result": 0}))

    def sent(self) -> list[dict]:
        return [
            t["bodyParam"] for t in self.transfer_seen if t["requestMethod"] == "POST"
        ]


async def setting(tmp_path, capsys, *args):
    fake = SetCloud()
    argv = ["--store", str(tmp_path / "t.json"), "set", *args]
    code, out, err = await aquarea(argv, fake, capsys)
    return code, out, err, fake


async def test_set_the_unit_off(env, tmp_path, capsys):
    code, out, _, fake = await setting(tmp_path, capsys, "secondary", "--off", "--yes")
    assert code == 0
    assert (
        out == "Secondary: zones off\nSent. The status may take a minute to show it.\n"
    )
    assert fake.sent() == [
        {
            "gwid": "B000000002",
            "operationMode": 0,
            "operationStatus": 0,
            "zoneStatus": [{"zoneId": 1, "operationStatus": 0}],
        }
    ]


async def test_set_the_unit_on_cooling(env, tmp_path, capsys):
    code, out, _, fake = await setting(
        tmp_path, capsys, "main", "--on", "--mode", "cool", "--yes"
    )
    assert code == 0
    assert out.startswith("Main: zones on, cool\n")
    assert fake.sent()[0]["operationMode"] == 3


async def test_set_a_zones_shift(env, tmp_path, capsys):
    code, out, _, fake = await setting(
        tmp_path, capsys, "main", "--heat", "-2", "--yes"
    )
    assert code == 0
    assert out.startswith("Main: zone 1: heating -2\n")
    assert fake.sent()[0]["zoneStatus"] == [
        {"zoneId": 1, "operationStatus": 1, "heatSet": -2}
    ]


async def test_set_the_tank(env, tmp_path, capsys):
    argv = ("main", "--tank-temperature", "50", "--force", "on", "--yes")
    code, out, _, fake = await setting(tmp_path, capsys, *argv)
    assert code == 0
    assert out.startswith("Main: tank to 50 °C, forcing on\n")
    assert fake.sent() == [
        {"gwid": "B000000001", "tankStatus": {"heatSet": 50}},
        {"gwid": "B000000001", "forceDHW": 1},
    ]


async def test_set_asks_and_a_no_sends_nothing(env, tmp_path, capsys):
    env.setattr("sys.stdin.isatty", lambda: True)
    env.setattr("builtins.input", lambda question: "")
    code, out, _, fake = await setting(tmp_path, capsys, "main", "--off")
    assert code == 0
    assert out.endswith("Nothing was sent.\n")
    assert fake.sent() == []


@pytest.mark.parametrize(
    ("args", "says"),
    [
        ((), "nothing to change"),
        (("--off", "--tank", "on"), "one at a time"),
        (("--mode", "heat"), "--mode goes with --on"),
        (("--heat", "9", "--yes"), "heating 9: it takes -5 to 5; nothing was sent"),
        (("--zone", "2", "--heat", "1", "--yes"), "no zone 2"),
    ],
)
async def test_set_refused(env, tmp_path, capsys, args, says):
    code, _, err, fake = await setting(tmp_path, capsys, "main", *args)
    assert code == 2
    assert says in err
    assert fake.sent() == []


async def test_set_a_tank_the_unit_hasnt_got(env, tmp_path, capsys):
    code, _, err, fake = await setting(
        tmp_path, capsys, "secondary", "--tank", "on", "--yes"
    )
    assert code == 2
    assert "no tank" in err
    assert fake.sent() == []
