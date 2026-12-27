"""The rule on your shares and watchlist, /check, and the AI's evening summary, against a fake NSE."""

from __future__ import annotations

import asyncio
from datetime import timedelta
from typing import Any

import pytest

from sharesathi.bot import Bot
from sharesathi.portfolio import Position
from sharesathi.strategy import Candle
from sharesathi.telegram_setup import TelegramConfig

from .fake_nse import FakeHistory
from .helpers import CHAT_ID, TOKEN
from .test_research import LIST_DAY, MEMBERS, evening, fill, scenario


@pytest.fixture
def nse(calendar) -> FakeHistory:
    """NSE's history server, with prices up to LIST_DAY, a Friday."""
    fake = FakeHistory(LIST_DAY)
    fill(fake, calendar, LIST_DAY)
    return fake


@pytest.fixture
def lists(store) -> None:
    """NSE's lists, saved already, so the test downloads no CSV files."""
    store.save_snapshot("index_members", MEMBERS, evening(LIST_DAY))
    store.save_snapshot("symbol_changes", {}, evening(LIST_DAY))


class FakeModel:
    """Stands in for LocalModel: a model that writes the same note every time."""

    def __init__(self, found: bool = True) -> None:
        self.model = "test-model" if found else None
        self.url = "http://ollama.test"
        self.tasks: list[str] = []
        self.facts: list[str] = []

    async def find_model(self, *, fresh: bool = False) -> str | None:
        return self.model

    async def write(self, task: str, facts: str) -> str | None:
        self.tasks.append(task)
        self.facts.append(facts)
        return "Aaj aapke shares me ek bikri signal hai." if self.model else None


class FakeApi:
    def __init__(self) -> None:
        self.sent: list[str] = []

    async def send_message(self, chat_id: int, text: str) -> None:
        self.sent.append(text)


def test_sell_signal_on_your_share_comes_once(settings, calendar, store, nse, lists):
    # FALL keeps falling, so it closes below its 200-day average.
    store.record_buy("FALL", 10, 100.0, evening(LIST_DAY) - timedelta(days=60))
    store.record_buy("FAST", 5, 100.0, evening(LIST_DAY) - timedelta(days=60))

    async def steps(research, sent):
        await research.refresh(evening(LIST_DAY))
        await research.refresh(evening(LIST_DAY) + timedelta(minutes=30))

    sent = scenario(settings, calendar, store, nse, steps)

    signals = [text for text in sent if "Rule ka bikri signal" in text]
    assert len(signals) == 1
    assert "<b>FALL</b>" in signals[0] and "200 din ke average ke neeche band hua" in signals[0]
    assert "FAST" not in signals[0]
    assert "investment advice nahi" in signals[0]


def test_watchlist_tells_only_changes(settings, calendar, store, nse, lists):
    now = evening(LIST_DAY)
    store.add_to_watchlist("FAST", now)
    store.add_to_watchlist("FALL", now)
    store.set_meta("rule:watchlist:FAST", "no")  # as if FAST did not pass the rule yesterday

    async def steps(research, sent):
        await research.refresh(now)

    sent = scenario(settings, calendar, store, nse, steps)

    [text] = [t for t in sent if "Watchlist me rule ka badlav" in t]
    assert "📈 <b>FAST</b> ab rule ki kharid ki saari sharton me hai" in text
    assert "FALL" not in text  # just added: its state is noted, not told
    assert store.get_meta("rule:watchlist:FALL") == "no"
    assert store.get_meta("rule:watchlist:FAST") == "buy"


def test_your_shares_outside_nifty_100_are_kept_up_to_date(settings, calendar, store, nse, lists):
    nse.stocks["OUTSIDE"] = [Candle(c.day, c.open * 2, 0, 0, c.close * 2, 1.0) for c in nse.stocks["GOOD"]]
    store.record_buy("OUTSIDE", 1, 100.0, evening(LIST_DAY))
    store.record_buy("GHOST", 1, 100.0, evening(LIST_DAY))  # NSE's history server does not know it

    async def steps(research, sent):
        await research.refresh(evening(LIST_DAY))
        assert research.up_to_date == LIST_DAY  # GHOST does not keep the computer awake

    scenario(settings, calendar, store, nse, steps)

    assert store.candle_ranges()["OUTSIDE"][1] == LIST_DAY


def test_check_fetches_a_new_share_once(settings, calendar, store, nse, lists):
    nse.stocks["NEWCO"] = list(nse.stocks["FAST"])
    seen: dict[str, Any] = {}

    async def steps(research, sent):
        await research.refresh(evening(LIST_DAY))
        seen["before"] = research.needs_download("NEWCO")
        calls = len(nse.calls)
        seen["status"] = await research.check("NEWCO", None)
        seen["calls"] = len(nse.calls) - calls
        calls = len(nse.calls)
        seen["again"] = await research.check("NEWCO", None)
        seen["calls_again"] = len(nse.calls) - calls
        seen["after"] = research.needs_download("NEWCO")

    scenario(settings, calendar, store, nse, steps)

    assert seen["before"] and not seen["after"]
    status = seen["status"]
    assert status is not None and status.day == LIST_DAY and status.buy_ok and not status.member
    assert seen["calls"] > 0 and seen["calls_again"] == 0
    assert seen["again"] == status


def test_ai_sums_up_your_shares_once_an_evening(settings, calendar, store, nse, lists):
    store.record_buy("FALL", 10, 100.0, evening(LIST_DAY) - timedelta(days=60))
    model = FakeModel()

    async def steps(research, sent):
        research.ai = model
        research.positions = lambda: [Position("FALL", 10, 100.0, ltp=90.0, day_change=-5.0)]
        await research.refresh(evening(LIST_DAY))
        await research.refresh(evening(LIST_DAY) + timedelta(minutes=30))

    sent = scenario(settings, calendar, store, nse, steps)

    summaries = [t for t in sent if "Aapke shares, Fri 20 Nov" in t]
    assert len(summaries) == 1
    assert "test-model" in summaries[0] and "Ye AI ki raay hai" in summaries[0]
    assert "FALL: 10 share" in model.facts[0] and "bikri signal" in model.facts[0]


def test_no_ai_summary_for_an_old_day_or_without_a_model(settings, calendar, store, nse, lists):
    store.record_buy("FAST", 1, 100.0, evening(LIST_DAY))
    model, missing = FakeModel(), FakeModel(found=False)

    async def steps(research, sent):
        research.positions = lambda: [Position("FAST", 1, 100.0)]
        research.ai = model
        await research.refresh(evening(LIST_DAY) + timedelta(days=1))  # Saturday: Friday's data is old news
        research.ai = missing
        await research.refresh(evening(LIST_DAY))

    sent = scenario(settings, calendar, store, nse, steps)

    assert not any("AI (" in t for t in sent)
    assert model.tasks == []


# ---------- the bot's /check, /ai and /portfolio ----------


def _bot(store, collector, calendar, research, tmp_path, model=None) -> tuple[Bot, FakeApi]:
    api = FakeApi()
    config = TelegramConfig(TOKEN, CHAT_ID)
    bot = Bot(api, config, tmp_path / "t.json", store, collector, calendar, research, model)  # type: ignore[arg-type]
    return bot, api


@pytest.fixture
def names(collector):
    collector.names = {"FAST": "Fast Industries Limited", "FALL": "Fall Limited"}
    return collector


def test_check_command(settings, calendar, store, nse, lists, names, tmp_path):
    store.record_buy("FALL", 10, 100.0, evening(LIST_DAY) - timedelta(days=60))
    model = FakeModel()
    replies: dict[str, Any] = {}

    async def steps(research, sent):
        bot, api = _bot(store, names, calendar, research, tmp_path, model)
        replies["loading"] = (await bot.check(["FAST"]))[0]
        await research.refresh(evening(LIST_DAY))
        replies["usage"] = (await bot.check([]))[0]
        replies["unknown"] = (await bot.check(["NOPE"]))[0]
        await bot._check_command(CHAT_ID, ["fall"])
        await asyncio.gather(*bot._background)
        replies["sent"] = api.sent
        replies["portfolio"] = bot.reply("/portfolio")

    scenario(settings, calendar, store, nse, steps)

    assert "data aa raha hai" in replies["loading"]
    assert "Kaunsa share" in replies["usage"]
    assert "nahi mila" in replies["unknown"]
    check, note = replies["sent"]
    assert "🔎 <b>FALL</b> · Fall Limited" in check
    assert "❌ 200 din ka average" in check and "kharid ki shartein poori nahi" in check
    assert "⚠️ <b>Rule ka bikri signal:</b> 200 din ke average ke neeche band hua" in check
    assert "AI model ki raay aa rahi hai" in check
    assert note.startswith("🤖 <b>AI ki raay</b> · test-model") and "galat ho sakti hai" in note
    assert model.tasks and "Share: FALL (Fall Limited)" in model.facts[0]
    assert "⚠️ Rule ka bikri signal: 200 din ke average ke neeche band hua" in replies["portfolio"]


def test_check_without_a_model_has_no_ai_note(settings, calendar, store, nse, lists, names, tmp_path):
    out: dict[str, Any] = {}

    async def steps(research, sent):
        bot, api = _bot(store, names, calendar, research, tmp_path, FakeModel(found=False))
        await research.refresh(evening(LIST_DAY))
        await bot._check_command(CHAT_ID, ["FAST"])
        out["sent"] = api.sent
        out["background"] = len(bot._background)

    scenario(settings, calendar, store, nse, steps)

    [check] = out["sent"]
    assert "kharid ki saari shartein poori, aur ye is hafte ki buy list me hai" in check
    assert "AI" not in check
    assert out["background"] == 0
