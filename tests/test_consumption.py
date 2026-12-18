from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest
from fake_cloud import FakeCloud, start
from fake_panasonic_id import EMAIL
from test_session import stored

from aquarea_client import InvalidAnswer
from aquarea_client.consumption import (
    CONSUMPTION_API,
    day_usage,
    os_timezone,
    parse_hours,
)
from aquarea_client.session import Session
from examples import example

BERLIN = ZoneInfo("Europe/Berlin")


def test_a_real_day():
    hours = parse_hours(example("consumption_day_main.json"), BERLIN)
    assert len(hours) == 24
    first = hours[0]
    assert first.start == datetime(2026, 12, 17, 0, tzinfo=BERLIN)
    assert (first.heat_kwh, first.cool_kwh, first.tank_kwh) == (0.061, 0.0, 0.0)
    assert first.outdoor_temperature == 10.25
    assert hours[-1].start == datetime(2026, 12, 17, 23, tzinfo=BERLIN)
    assert round(sum(h.total_kwh for h in hours), 3) == round(
        sum(
            e["heatConsumption"] + e["coolConsumption"] + e["tankConsumption"]
            for e in example("consumption_day_main.json")["historyDataList"]
        ),
        3,
    )


def test_an_hour_still_to_come():
    (hour,) = parse_hours(
        {"historyDataList": [{"dataTime": "20261218 23", "heatConsumption": 0}]}, BERLIN
    )
    assert hour.total_kwh == 0
    assert hour.outdoor_temperature is None


def test_hours_in_this_computers_zone_by_default():
    (hour,) = parse_hours({"historyDataList": [{"dataTime": "20261217 05"}]})
    assert hour.start.tzinfo is not None
    assert (hour.start.date(), hour.start.hour) == (date(2026, 12, 17), 5)


def test_odd_values_count_as_nothing():
    (hour,) = parse_hours(
        {
            "historyDataList": [
                {
                    "dataTime": "20261217 05",
                    "heatConsumption": "1",
                    "tankConsumption": None,
                    "outdoorTemp": True,
                }
            ]
        },
        BERLIN,
    )
    assert (hour.heat_kwh, hour.tank_kwh, hour.outdoor_temperature) == (0.0, 0.0, None)


def test_no_hours():
    assert parse_hours({}, BERLIN) == []
    assert parse_hours({"historyDataList": None}, BERLIN) == []


@pytest.mark.parametrize(
    ("answer", "says"),
    [
        (None, "not a JSON object"),
        ({"historyDataList": {}}, "isn't a list"),
        ({"historyDataList": [{"dataTime": "yesterday"}]}, "can't read"),
    ],
)
def test_unreadable(answer, says):
    with pytest.raises(InvalidAnswer, match=says):
        parse_hours(answer, BERLIN)


def test_os_timezone_follows_summer_time():
    assert os_timezone(date(2026, 12, 17), BERLIN) == "+01:00"
    assert os_timezone(date(2026, 7, 1), BERLIN) == "+02:00"
    assert os_timezone(date(2026, 7, 1), ZoneInfo("America/St_Johns")) == "-02:30"
    assert os_timezone(date(2026, 7, 1), ZoneInfo("UTC")) == "+00:00"


async def test_day_usage_asks_for_the_day():
    fake = FakeCloud(
        transfers={CONSUMPTION_API: (200, example("consumption_day_main.json"))}
    )
    server, base = await start(fake)
    try:
        async with Session(
            EMAIL, None, store=stored(), auth_base=base, cloud_base=base
        ) as session:
            hours = await day_usage(session, "B000000001", date(2026, 12, 17), BERLIN)
    finally:
        await server.close()
    assert len(hours) == 24
    assert fake.transfer_seen == [
        {
            "apiName": CONSUMPTION_API,
            "requestMethod": "POST",
            "bodyParam": {
                "gwid": "B000000001",
                "dataMode": 0,
                "date": "20261217",
                "osTimezone": "+01:00",
            },
        }
    ]


def test_a_real_month():
    from aquarea_client.consumption import parse_days

    days = parse_days(example("consumption_month_main.json"))
    assert len(days) == 31
    first = days[0]
    assert first.start == date(2026, 12, 1)
    assert (first.heat_kwh, first.tank_kwh) == (10.885, 1.261)
    assert first.outdoor_temperature == 10.03125
    # The last day still to come: nothing, and no outdoor temperature
    assert days[-1].start == date(2026, 12, 31)
    assert (days[-1].total_kwh, days[-1].outdoor_temperature) == (0, None)


def test_a_real_year():
    from aquarea_client.consumption import parse_months

    year = parse_months(example("consumption_year_main.json"))
    assert [m.start for m in year.months] == [
        date(2025, m, 1) for m in range(2, 13)
    ] + [date(2026, 1, 1)]
    assert year.months[0].heat_kwh == 302.867
    assert len(year.year_before) == 12
    assert year.year_before[0].start == date(2024, 2, 1)


def test_a_year_without_the_year_before():
    from aquarea_client.consumption import parse_months

    year = parse_months({"historyDataList": [{"dataTime": "202601"}]})
    assert [m.start for m in year.months] == [date(2026, 1, 1)]
    assert year.year_before == []


@pytest.mark.parametrize(
    ("asking", "mode", "when", "sent"),
    [
        ("month_usage", 1, date(2026, 12, 17), "20261201"),
        ("year_usage", 2, date(2026, 7, 15), "20260701"),
    ],
)
async def test_month_and_year_ask_from_the_first(asking, mode, when, sent):
    from aquarea_client import consumption

    fake = FakeCloud(transfers={CONSUMPTION_API: (200, {"historyDataList": []})})
    server, base = await start(fake)
    try:
        async with Session(
            EMAIL, None, store=stored(), auth_base=base, cloud_base=base
        ) as session:
            await getattr(consumption, asking)(session, "B000000001", when, BERLIN)
    finally:
        await server.close()
    body = fake.transfer_seen[0]["bodyParam"]
    assert (body["dataMode"], body["date"]) == (mode, sent)
    assert body["osTimezone"] == ("+01:00" if when.month == 12 else "+02:00")
