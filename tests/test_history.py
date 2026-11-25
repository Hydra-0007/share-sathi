"""Downloading price history and NSE's lists, against a fake server."""

from __future__ import annotations

import asyncio
from datetime import date, timedelta

import httpx
import pytest

from sharesathi import history
from sharesathi.nse_client import NseError
from sharesathi.strategy import Action, Candle

from .fake_nse import FakeHistory

TODAY = date(2026, 11, 25)


def daily(first: date, last: date, price: float = 100.0) -> list[Candle]:
    rows, day = [], first
    while day <= last:
        if day.weekday() < 5:
            rows.append(Candle(day, price, price, price, price, 10.0))
            price += 1
        day += timedelta(days=1)
    return rows


def run(fake: FakeHistory, make):
    async def go():
        async with fake.http() as http:
            return await make(fake.client(http))

    return asyncio.run(go())


def test_long_history_comes_in_three_month_pieces():
    fake = FakeHistory(TODAY)
    fake.stocks["TCS"] = daily(date(2021, 11, 26), TODAY)

    candles = run(fake, lambda c: history.stock_candles(c, "TCS", date(2022, 1, 1), {}))

    assert candles[0].day == date(2022, 1, 3)  # the first weekday from `since`
    assert candles[-1].day == TODAY
    assert len(candles) == len([c for c in fake.stocks["TCS"] if c.day >= date(2022, 1, 1)])
    calls = [args for name, args in fake.calls if name == "get_stock_history"]
    assert all(args["months"] == 3 for args in calls)
    assert len(calls) == 20  # about 5 years, 3 months at a time


def test_a_renamed_share_is_joined_from_its_old_symbol():
    fake = FakeHistory(TODAY)
    fake.stocks["ZOMATO"] = daily(date(2024, 1, 1), date(2025, 4, 8), price=150)
    fake.stocks["ETERNAL"] = daily(date(2025, 4, 9), TODAY, price=1000)
    renames = {"ETERNAL": [("ZOMATO", date(2025, 4, 9))]}

    candles = run(fake, lambda c: history.stock_candles(c, "ETERNAL", date(2024, 6, 3), renames))

    days = [c.day for c in candles]
    assert days == sorted(set(days))
    assert days[0] == date(2024, 6, 3)
    assert candles[-1].day == TODAY
    before = next(c for c in candles if c.day == date(2025, 4, 8))
    after = next(c for c in candles if c.day == date(2025, 4, 9))
    assert before.close < 1000 <= after.close  # one from each symbol
    zomato_calls = [args for name, args in fake.calls if args.get("symbol") == "ZOMATO"]
    assert zomato_calls[0]["endDate"] == "2025-04-08"  # the old symbol only up to the rename


def test_only_the_share_itself_counts():
    def row(day: str, series: str, close: float) -> dict[str, object]:
        return {"date": day, "series": series, "open": close, "high": close, "low": close, "close": close}

    rows = [
        row("2026-11-25", "BE", 1),
        row("2026-11-25", "EQ", 2),  # EQ wins over BE on the same day
        row("2026-11-24", "EQ", 0),  # no price
        row("2022-12-29", "N3", 28.75),  # BRITANNIA's bond, filed under the share's symbol
        row("2023-08-09", "W3", 594.15),  # HDFCBANK's warrant
        row("2023-08-10", "BE", 1700),
    ]
    assert [(c.day.isoformat(), c.close) for c in history._stock_rows(rows)] == [
        ("2026-11-25", 2),
        ("2023-08-10", 1700),
    ]


def test_corporate_actions():
    fake = FakeHistory(TODAY)
    fake.actions["HDFCBANK"] = [
        Action(date(2025, 8, 26), "BONUS", "Bonus 1:1", 0.5),
        Action(date(2026, 6, 19), "DIVIDEND", "Dividend - Rs 13 Per Share", 1.0),
    ]
    actions = run(fake, lambda c: history.corporate_actions(c, "HDFCBANK", date(2021, 11, 26), TODAY))
    assert actions == fake.actions["HDFCBANK"]

    fake.action_warning = "list may be incomplete"
    assert len(run(fake, lambda c: history.corporate_actions(c, "HDFCBANK", date(2021, 1, 1), TODAY))) == 2

    fake.action_error = "lookup failed"  # an error is not "no actions"
    with pytest.raises(NseError, match="lookup failed"):
        run(fake, lambda c: history.corporate_actions(c, "HDFCBANK", date(2021, 1, 1), TODAY))


def _csv_http(text: str) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(200, text=text)))


def test_nifty_100_list_and_symbol_changes():
    members_csv = "Company Name,Industry,Symbol,Series,ISIN Code\n" + "".join(
        f"Company {n} Ltd.,Sector {n % 3},SYM{n},EQ,INE{n:09d}\n" for n in range(100)
    )
    changes_csv = (
        "NAME OF THE COMPANY,OLD SYMBOL,NEW SYMBOL,EFFECTIVE DATE\n"
        "ETERNAL LIMITED,ZOMATO,ETERNAL,09-APR-2025\n"
        "Tata Motors Passenger Vehicles Limited,TATAMOTORS,TMPV,24-OCT-2025\n"
        "Broken row,OLD,,01-JAN-2020\n"
    )

    async def go():
        async with _csv_http(members_csv) as http:
            members = await history.index_members(http, "https://x.test/n100.csv")
        async with _csv_http(changes_csv) as http:
            renames = await history.symbol_changes(http, "https://x.test/changes.csv")
        return members, renames

    members, renames = asyncio.run(go())
    assert len(members) == 100
    assert members["SYM4"] == "Sector 1"
    assert renames == {
        "ETERNAL": [("ZOMATO", date(2025, 4, 9))],
        "TMPV": [("TATAMOTORS", date(2025, 10, 24))],
    }
    assert history.renames_from_json(history.renames_to_json(renames)) == renames


def test_a_short_nifty_list_is_an_error():
    async def go():
        async with _csv_http("Company Name,Industry,Symbol\nA,B,C\n") as http:
            await history.index_members(http, "https://x.test/n100.csv")

    with pytest.raises(NseError, match="only 1"):
        asyncio.run(go())
