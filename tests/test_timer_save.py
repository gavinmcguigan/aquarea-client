import copy
import json
from dataclasses import replace
from datetime import time

import pytest
from aiohttp import web
from fake_cloud import FakeCloud, start
from fake_panasonic_id import EMAIL
from test_session import stored

from aquarea_client import InvalidAnswer, InvalidWeek
from aquarea_client.devices import parse_devices
from aquarea_client.session import Session
from aquarea_client.timer import (
    WEEKLY_TIMER_SAVE_API,
    days_to_json,
    parse_week,
    save_week,
    slot_to_json,
    weekly_timer_api,
)
from examples import example

DEVICES = {d.id: d for d in parse_devices(example("device_group.json"))}
MAIN = DEVICES["B000000001"]
READ = weekly_timer_api(MAIN.id)


class TimerCloud(FakeCloud):
    """Keeps Main's weekly timer: a save changes what's read after."""

    def __init__(self, *, answer=None, keeps=True):
        super().__init__()
        self.timer = example("weekly_timer_main.json")
        self.answer = answer or {"result": 0}
        self.keeps = keeps

    async def transfer(self, request: web.Request) -> web.Response:
        body = await request.json()
        self.transfer_seen.append(body)
        if body["apiName"] == READ:
            return web.json_response(self.timer)
        if body["apiName"] == WEEKLY_TIMER_SAVE_API:
            if self.keeps:
                self.timer = copy.deepcopy(self.timer)
                self.timer["weeklyTimer"] = body["bodyParam"]["weeklyTimer"]
            return web.Response(text=json.dumps(self.answer))
        return web.json_response({"message": "?"}, status=404)


async def saving(fake, days, on):
    server, base = await start(fake)
    try:
        async with Session(
            EMAIL, None, store=stored(), auth_base=base, cloud_base=base
        ) as session:
            return await save_week(session, MAIN, days, on=on)
    finally:
        await server.close()


def test_a_week_read_goes_back_as_it_came():
    answer = example("weekly_timer_main.json")
    week = parse_week(answer)
    assert days_to_json(week.days) == answer["weeklyTimer"]["timer"]
    secondary = example("weekly_timer_secondary.json")
    assert days_to_json(parse_week(secondary).days) == secondary["weeklyTimer"]["timer"]


def test_a_change_by_hand_as_the_cloud_takes_it():
    week = parse_week(example("weekly_timer_main.json"))
    made = replace(week.days[0][1], raw={}, start=time(7, 5), tank_temperature=None)
    assert slot_to_json(made) == {
        "mode": 2,
        "startTime": "07:05",
        "tankOnOff": 1,
        "tankTemperature": 99,
        "zone1Cool": 7,
        "zone1Heat": 2,
        "zone1OnOff": 1,
    }


def test_fields_it_doesnt_know_kept():
    week = parse_week(example("weekly_timer_main.json"))
    slot = replace(week.days[0][0], raw={**week.days[0][0].raw, "newField": 3})
    assert slot_to_json(slot)["newField"] == 3


async def test_save_sends_the_whole_week_and_reads_it_back():
    week = parse_week(example("weekly_timer_main.json"))
    monday = (replace(week.days[0][0], start=time(10, 30)),) + week.days[0][1:]
    days = (monday,) + week.days[1:]
    fake = TimerCloud()
    saved = await saving(fake, days, on=True)
    assert saved.on and saved.days == days
    read, sent, read_back = fake.transfer_seen
    assert read["apiName"] == read_back["apiName"] == READ
    assert sent["apiName"] == WEEKLY_TIMER_SAVE_API
    assert sent["requestMethod"] == "POST"
    body = sent["bodyParam"]
    assert body["gwid"] == MAIN.id
    assert body["weeklyTimer"]["operation"] == 1
    assert body["weeklyTimer"]["timer"][0]["patternList"][0]["startTime"] == "10:30"
    assert len(body["weeklyTimer"]["timer"]) == 7
    assert all(len(day["patternList"]) == 6 for day in body["weeklyTimer"]["timer"])


async def test_a_bad_week_sends_nothing():
    week = parse_week(example("weekly_timer_main.json"))
    bad = (tuple(replace(s, tank_temperature=80) for s in week.days[0]),) + week.days[
        1:
    ]
    fake = TimerCloud()
    with pytest.raises(InvalidWeek):
        await saving(fake, bad, on=True)
    assert [t["apiName"] for t in fake.transfer_seen] == [READ]


async def test_a_save_the_cloud_refuses():
    week = parse_week(example("weekly_timer_main.json"))
    with pytest.raises(InvalidAnswer, match="not saved"):
        await saving(TimerCloud(answer={"result": 1}), week.days, on=False)


async def test_a_save_the_cloud_didnt_keep():
    week = parse_week(example("weekly_timer_main.json"))
    with pytest.raises(InvalidAnswer, match="read back"):
        await saving(TimerCloud(keeps=False), week.days, on=True)
