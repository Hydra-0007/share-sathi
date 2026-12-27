"""The background job: history download, the weekly list, and paper trading, against a fake NSE."""

from __future__ import annotations

import asyncio
from datetime import date, datetime, timedelta

import pytest

from sharesathi.research import Research
from sharesathi.strategy import BENCHMARK, Candle

from .fake_nse import FakeHistory
from .helpers import ist

FIRST = date(2025, 1, 6)
LIST_DAY = date(2026, 11, 20)  # a Friday
RATES = {  # daily growth of each made-up price
    BENCHMARK: 0.0004,
    "FAST": 0.0025,
    "GOOD": 0.0015,
    "OK1": 0.0012,
    "OK2": 0.0010,
    "SLOW": 0.0001,  # rises less than NIFTY 50
    "FALL": -0.0010,
}
MEMBERS = {symbol: "Sector" for symbol in RATES if symbol != BENCHMARK}


class Sent(list):
    async def __call__(self, text: str) -> bool:
        self.append(text)
        return True


def evening(day: date) -> datetime:
    return ist(day.year, day.month, day.day, 18, 30)


def fill(fake: FakeHistory, calendar, last: date) -> None:
    """Prices for every trading day from FIRST to `last`. Each day's price depends only on its index."""
    days, day = [], FIRST
    while day <= last:
        if calendar.is_trading_day(day):
            days.append(day)
        day += timedelta(days=1)
    for symbol, rate in RATES.items():
        fake.stocks[symbol] = [
            Candle(d, 100 * (1 + rate) ** (i - 0.5), 0, 0, 100 * (1 + rate) ** i, 1000.0)
            for i, d in enumerate(days)
        ]
    fake.today = last


@pytest.fixture
def fake(calendar) -> FakeHistory:
    fake = FakeHistory(LIST_DAY)
    fill(fake, calendar, LIST_DAY)
    return fake


@pytest.fixture
def lists_saved(store):
    """NSE's lists, saved already, so the test downloads no CSV files."""
    store.save_snapshot("index_members", MEMBERS, evening(LIST_DAY))
    store.save_snapshot("symbol_changes", {}, evening(LIST_DAY))


def scenario(settings, calendar, store, fake, steps):
    """Run async `steps(research, sent)` with one Research talking to the fake server."""
    sent = Sent()

    async def go():
        async with fake.http() as http:
            research = Research(settings, calendar, fake.client(http), http, store)
            research.send = sent
            await steps(research, sent)

    asyncio.run(go())
    return sent


def history_calls(fake: FakeHistory) -> int:
    return sum(1 for name, _ in fake.calls if name == "get_stock_history")


def test_first_check_downloads_history_and_sends_the_list_once(settings, calendar, store, fake, lists_saved):
    counts = []

    async def steps(research, sent):
        await research.refresh(evening(LIST_DAY))
        counts.append(history_calls(fake))
        await research.refresh(evening(LIST_DAY) + timedelta(minutes=30))
        counts.append(history_calls(fake))

    sent = scenario(settings, calendar, store, fake, steps)

    assert len(sent) == 1  # not sent again on the next check
    assert "Hafte ki buy list" in sent[0]
    assert "Fri 20 Nov" in sent[0]
    first = sent[0].index("<b>FAST</b>")
    assert first < sent[0].index("<b>GOOD</b>") < sent[0].index("<b>OK1</b>")
    assert "<b>SLOW</b>" not in sent[0] and "<b>FALL</b>" not in sent[0]
    assert "Rule ka purane data par test" in sent[0]
    assert set(store.candle_ranges()) == set(RATES)
    assert counts[1] == counts[0]  # nothing new to download on the second check
    assert store.latest_weekly_list()["sent"]


def test_no_list_while_the_day_is_not_out_yet(settings, calendar, store, fake, lists_saved):
    fill(fake, calendar, date(2026, 11, 19))  # NSE has Thursday only

    async def steps(research, sent):
        await research.refresh(evening(LIST_DAY))

    sent = scenario(settings, calendar, store, fake, steps)

    assert sent == []  # Friday's list waits for Friday's data; last week's is not sent
    saved = store.latest_weekly_list()
    assert saved["day"] == date(2026, 11, 13)  # kept for /picks
    assert not saved["sent"]


def test_up_to_date_once_the_day_is_in(settings, calendar, store, fake, lists_saved):
    """The app keeps the computer awake in the evening until this is today."""
    seen = {}

    async def steps(research, sent):
        fill(fake, calendar, date(2026, 11, 19))  # NSE has Thursday only
        await research.refresh(evening(LIST_DAY))
        seen["before"] = research.up_to_date
        fill(fake, calendar, LIST_DAY)
        await research.refresh(evening(LIST_DAY) + timedelta(minutes=30))
        seen["after"] = research.up_to_date

    scenario(settings, calendar, store, fake, steps)

    assert seen["before"] is None
    assert seen["after"] == LIST_DAY


def test_paper_trading_follows_the_list(settings, calendar, store, fake, lists_saved):
    replies = {}

    async def steps(research, sent):
        await research.refresh(evening(LIST_DAY))
        replies["start"] = research.start_paper(50_000, evening(LIST_DAY))
        replies["again"] = research.start_paper(50_000, evening(LIST_DAY))
        monday = date(2026, 11, 23)
        fill(fake, calendar, monday)
        await research.refresh(evening(monday))
        replies["monday"] = sent[-1]
        friday = date(2026, 11, 27)  # Tuesday 24 Nov is a holiday
        fill(fake, calendar, friday)
        await research.refresh(evening(friday))
        replies["status"] = research.paper_text()

    sent = scenario(settings, calendar, store, fake, steps)

    assert "Paper trading shuru" in replies["start"]
    assert "<b>FAST</b>" in replies["start"]  # bought at Monday's opening price
    assert "pehle se chal rahi hai" in replies["again"]
    assert "Khareede: <b>FAST</b>" in replies["monday"]
    assert "Mon 23 Nov" in replies["monday"]
    # Friday evening: the new list, then the week's paper trading report
    assert "Hafte ki buy list" in sent[-2] and "Fri 27 Nov" in sent[-2]
    assert "Paper trading</b> · hafta 1 / 13" in sent[-1]
    assert "Abhi ke nakli shares" in sent[-1]
    assert "Utna hi NIFTY 50 me" in sent[-1]
    assert "Abhi ke nakli shares" in replies["status"]


def test_report_card_after_13_weeks_comes_once(settings, calendar, store, fake, lists_saved):
    async def steps(research, sent):
        await research.refresh(evening(LIST_DAY))
        research.start_paper(50_000, evening(LIST_DAY))
        later = LIST_DAY + timedelta(weeks=14)
        fill(fake, calendar, later)
        await research.refresh(evening(later))
        await research.refresh(evening(later) + timedelta(hours=1))

    sent = scenario(settings, calendar, store, fake, steps)

    finals = [text for text in sent if "13 hafte poore" in text]
    assert len(finals) == 1
    assert "Kharche ke baad NIFTY 50 se aage" in finals[0]
    assert "faisla aapka" in finals[0]


def test_stopping_paper_trading(settings, calendar, store, fake, lists_saved):
    replies = {}

    async def steps(research, sent):
        await research.refresh(evening(LIST_DAY))
        replies["none"] = research.paper_text()
        replies["small"] = research.start_paper(100, evening(LIST_DAY))
        research.start_paper(25_000, evening(LIST_DAY))
        replies["stop"] = research.stop_paper(evening(LIST_DAY))
        replies["after"] = research.paper_text()

    scenario(settings, calendar, store, fake, steps)

    assert "abhi chal nahi rahi" in replies["none"]
    assert "₹5,000 se ₹10 crore" in replies["small"]
    assert "band ho gayi" in replies["stop"]
    assert "abhi chal nahi rahi" in replies["after"]
    assert store.active_paper_run() is None


def test_bot_commands(settings, calendar, store, fake, lists_saved, tmp_path):
    from sharesathi.bot import Bot
    from sharesathi.telegram_setup import TelegramConfig

    from .helpers import CHAT_ID, TOKEN

    replies = {}

    async def steps(research, sent):
        bot = Bot(None, TelegramConfig(TOKEN, CHAT_ID), tmp_path / "t.json", store, None, calendar, research)  # type: ignore[arg-type]
        replies["picks_before"] = bot.reply("/picks")
        await research.refresh(evening(LIST_DAY))
        for command in ("/picks", "/buylist", "/rule", "/paper", "/paper start", "/paper start ₹50,000", "/paper stop", "/paper dance"):
            replies[command] = bot.reply(command)

    scenario(settings, calendar, store, fake, steps)

    assert "data aa raha hai" in replies["picks_before"]
    assert "Hafte ki buy list" in replies["/picks"] == replies["/buylist"]
    assert "Buy list ka rule" in replies["/rule"] and "Purane data par test" in replies["/rule"]
    assert "abhi chal nahi rahi" in replies["/paper"]
    assert "Aise likho" in replies["/paper start"]  # the amount is missing
    assert "Paper trading shuru" in replies["/paper start ₹50,000"]
    assert "band ho gayi" in replies["/paper stop"]
    assert "Aise likho" in replies["/paper dance"]
