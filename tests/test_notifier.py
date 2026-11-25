from __future__ import annotations

import asyncio
from unittest import mock

import pytest

from sharesathi.notifier import Notifier

from .helpers import index_data, ist, quote


class Sent(list):
    """Collects what the notifier sends to Telegram."""

    async def __call__(self, text: str) -> bool:
        self.append(text)
        return True


@pytest.fixture
def sent() -> Sent:
    return Sent()


@pytest.fixture
def notifier(store, collector, calendar, sent) -> Notifier:
    return Notifier(store, collector, calendar, sent)


def _at(moment, coroutine_function):
    """Run one notifier step as if the time were `moment`."""
    with mock.patch("sharesathi.notifier.now_ist", return_value=moment):
        asyncio.run(coroutine_function())


def test_price_alert_is_sent_once_and_then_removed(notifier, store, collector, sent):
    now = ist(2026, 11, 25, 11, 0)
    store.add_price_alert("TCS", "above", 4050.0, now)
    collector.quotes = {"TCS": quote("TCS", 4100.0, at=now)}

    _at(now, notifier.on_market_update)
    _at(now, notifier.on_market_update)

    assert len(sent) == 1
    assert "Price alert: TCS" in sent[0]
    assert store.price_alerts() == []


def test_watchlist_move_alert_once_per_step(notifier, store, collector, sent):
    now = ist(2026, 11, 25, 11, 0)
    store.add_to_watchlist("INFY", now)  # the default step is 3%
    for pct in (3.4, 3.9, 6.2, 5.0):
        collector.quotes = {"INFY": quote("INFY", 1500.0, pct=pct, at=now)}
        _at(now, notifier.on_market_update)

    assert len(sent) == 2  # at +3.4% and at +6.2%
    assert "+6.20%" in sent[1]


def test_no_alerts_while_the_market_is_closed(notifier, store, collector, sent):
    now = ist(2026, 11, 25, 16, 0)
    store.add_price_alert("TCS", "above", 4050.0, now)
    collector.quotes = {"TCS": quote("TCS", 4100.0, at=now)}

    _at(now, notifier.on_market_update)

    assert sent == []


def test_daily_messages_are_sent_once(notifier, collector, sent):
    collector.indices.data = {"nse_time": ist(2026, 11, 25, 9, 21).isoformat(), "indices": []}
    collector.indices.fetched_at = ist(2026, 11, 25, 9, 21)
    for minute in (45, 50):
        asyncio.run(notifier.check_schedule(ist(2026, 11, 25, 8, minute)))
    for minute in (21, 22):
        asyncio.run(notifier.check_schedule(ist(2026, 11, 25, 9, minute)))

    assert len(sent) == 2
    assert "Good morning!" in sent[0]
    assert "Market khul gaya" in sent[1]


def test_holiday_morning_note(notifier, sent):
    asyncio.run(notifier.check_schedule(ist(2026, 11, 24, 8, 50)))
    assert len(sent) == 1
    assert "Aaj NSE band hai" in sent[0]


def test_missing_holiday_list_is_mentioned(notifier, collector, sent):
    """26 Jan 2027 is Republic Day, but holidays.json only knows 2026."""
    last_close = ist(2027, 1, 25, 15, 30)
    collector.indices.data = index_data(last_close)
    collector.indices.fetched_at = ist(2027, 1, 26, 9, 31)  # NSE answers, with old data
    asyncio.run(notifier.check_schedule(ist(2027, 1, 26, 8, 45)))
    asyncio.run(notifier.check_schedule(ist(2027, 1, 26, 9, 31)))

    morning, outage = sent
    assert "Good morning!" in morning
    assert "2027 ki NSE holiday list nahi hai" in morning
    assert "NSE se naya data nahi aa raha" in outage
    assert "Ho sakta hai aaj chhutti ho" in outage
