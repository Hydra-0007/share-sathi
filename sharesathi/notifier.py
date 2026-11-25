"""Automatic Telegram messages: daily reports and alerts during market hours."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from datetime import datetime, time, timedelta
from typing import Any

from . import messages
from .bot import move_threshold
from .collector import Collector
from .market_hours import MarketCalendar, MarketStatus, now_ist
from .store import Store
from .telegram_api import TelegramTokenError

log = logging.getLogger(__name__)

# Daily messages are sent once, at any time inside their window. So if the
# computer is switched on late, the report still comes (until the window ends).
MORNING = (time(8, 45), time(9, 15))
OPENING = (time(9, 20), time(10, 0))
CLOSING = (time(15, 45), time(20, 0))

INDEX_FOR_MOVES = "NIFTY 50"
INDEX_STEP = 1.0  # alert at every 1% move of NIFTY 50
OUTAGE_AFTER = timedelta(minutes=15)
OUTAGE_CHECKS_FROM = time(9, 30)  # data from the previous day is normal just after the open
DATA_NAMES = ("index", "shares")  # the two kinds of NSE data watched for outages
CHECK_EVERY = 30  # seconds

Send = Callable[[str], Awaitable[bool]]


class Notifier:
    def __init__(self, store: Store, collector: Collector, calendar: MarketCalendar, send: Send) -> None:
        self._store = store
        self._collector = collector
        self._calendar = calendar
        self._send = send
        self._outages: set[str] = set()  # names from DATA_NAMES we sent an outage alert for
        self._first_check: datetime | None = None

    async def run(self) -> None:
        while True:
            try:
                await self.check_schedule(now_ist())
            except TelegramTokenError:
                raise
            except Exception:
                log.exception("Error while sending scheduled messages")
            await asyncio.sleep(CHECK_EVERY)

    async def check_schedule(self, now: datetime) -> None:
        if self._first_check is None:
            self._first_check = now
        today, clock = now.date(), now.time()
        status = self._calendar.status(now)
        watchlist = self._store.watchlist()

        if _inside(clock, MORNING) and today.weekday() < 5 and not self._store.get_mark(today, "morning"):
            if status.trading_day:
                text = messages.morning_brief(now, status, self._collector, watchlist)
            else:
                text = messages.holiday_note(now, status)
            await self._send_once(today, "morning", text)

        if status.trading_day:
            if (
                _inside(clock, OPENING)
                and not self._store.get_mark(today, "opening")
                and self._has_data_after(now, time(9, 15))
            ):
                text = messages.opening_update(now, status, self._collector, watchlist)
                await self._send_once(today, "opening", text)
            if (
                _inside(clock, CLOSING)
                and not self._store.get_mark(today, "closing")
                and self._has_data_after(now, time(15, 30))
            ):
                text = messages.market_report(
                    "Aaj ka market band hua",
                    now,
                    status,
                    self._collector,
                    watchlist,
                    self._store.holdings(),
                )
                await self._send_once(today, "closing", text)

        await self._check_outage(now, status)

    async def on_market_update(self) -> None:
        """After each stock scan: price alerts and big moves of watchlist shares."""
        now = now_ist()
        if self._calendar.status(now).phase != "open":
            return
        lines, fired = self._price_alerts(now)
        move_lines, marks = self._watchlist_moves(now)
        if not lines and not move_lines:
            return
        if await self._send("\n\n".join(lines + move_lines)):
            # Only forget an alert after the message went out.
            for alert_id in fired:
                self._store.delete_price_alert(alert_id)
            for key, level in marks:
                self._store.set_mark(now.date(), key, str(level))

    async def on_indices_update(self) -> None:
        """After each index update: alert at every 1% move of NIFTY 50."""
        now = now_ist()
        if self._calendar.status(now).phase != "open":
            return
        row = self._collector.index(INDEX_FOR_MOVES)
        nse_time = messages.parse_time((self._collector.indices.data or {}).get("nse_time"))
        if not row or row.get("pct") is None or not nse_time or nse_time.date() != now.date():
            return
        key = f"move:index:{INDEX_FOR_MOVES}"
        level = _level(row["pct"], INDEX_STEP)
        if _crossed(level, self._store.get_mark(now.date(), key)):
            if await self._send(messages.index_move_line(INDEX_FOR_MOVES, row)):
                self._store.set_mark(now.date(), key, str(level))

    def _price_alerts(self, now: datetime) -> tuple[list[str], list[int]]:
        lines, fired = [], []
        for alert in self._store.price_alerts():
            quote = self._collector.quotes.get(alert["symbol"])
            if not quote or not _is_today(quote, now):
                continue
            ltp = quote["ltp"]
            if (alert["direction"] == "above" and ltp >= alert["price"]) or (
                alert["direction"] == "below" and ltp <= alert["price"]
            ):
                lines.append(messages.price_alert_line(alert, quote))
                fired.append(alert["id"])
        return lines, fired

    def _watchlist_moves(self, now: datetime) -> tuple[list[str], list[tuple[str, int]]]:
        threshold = move_threshold(self._store)
        if threshold <= 0:
            return [], []
        lines, marks = [], []
        for symbol in self._store.watchlist():
            quote = self._collector.quotes.get(symbol)
            if not quote or quote.get("pct") is None or not _is_today(quote, now):
                continue
            key = f"move:{symbol}"
            level = _level(quote["pct"], threshold)
            if _crossed(level, self._store.get_mark(now.date(), key)):
                lines.append(messages.move_line(symbol, quote))
                marks.append((key, level))
        return lines, marks

    def _has_data_after(self, now: datetime, after: time) -> bool:
        nse_time = messages.parse_time((self._collector.indices.data or {}).get("nse_time"))
        return bool(nse_time and nse_time.date() == now.date() and nse_time.time() >= after)

    async def _check_outage(self, now: datetime, status: MarketStatus) -> None:
        """Tell when index or share data stops updating, and when it comes back."""
        if status.phase != "open" or now.time() < OUTAGE_CHECKS_FROM:
            return
        if self._first_check is None or now - self._first_check < OUTAGE_AFTER:
            return  # just started: the saved data is old until the first updates arrive
        stale = self._stale_data(now)
        new = {name: since for name, since in stale.items() if name not in self._outages}
        if new and await self._send(messages.outage_alert(new, now, status.warning)):
            self._outages.update(new)
        back = [name for name in DATA_NAMES if name in self._outages and name not in stale]
        if back and await self._send(messages.outage_over(back)):
            self._outages.difference_update(back)

    def _stale_data(self, now: datetime) -> dict[str, datetime | None]:
        """Data that has not changed for OUTAGE_AFTER, with the time it last did, if known."""
        feeds = dict(zip(DATA_NAMES, (self._collector.indices, self._collector.market)))
        stale: dict[str, datetime | None] = {}
        for name, feed in feeds.items():
            nse_time = messages.parse_time((feed.data or {}).get("nse_time"))
            fresh_at = min(feed.fetched_at, nse_time) if feed.fetched_at and nse_time else None
            if fresh_at is None or now - fresh_at > OUTAGE_AFTER:
                stale[name] = fresh_at
        return stale

    async def _send_once(self, day: Any, key: str, text: str) -> None:
        if await self._send(text):
            self._store.set_mark(day, key, "sent")
            log.info("Sent the %s message", key)


def _inside(clock: time, window: tuple[time, time]) -> bool:
    return window[0] <= clock < window[1]


def _is_today(quote: dict[str, Any], now: datetime) -> bool:
    moment = messages.parse_time(quote.get("time"))
    return bool(moment and moment.date() == now.date())


def _level(change_pct: float, step: float) -> int:
    """How many whole steps the price moved: +3.4% with step 3 is 1, -6.1% is -2."""
    return int(change_pct / step)


def _crossed(level: int, previous: str | None) -> bool:
    """True when the move reached a new step beyond the last one we sent."""
    try:
        last = int(previous) if previous else 0
    except ValueError:
        last = 0
    return (level > 0 and level > last) or (level < 0 and level < last)
