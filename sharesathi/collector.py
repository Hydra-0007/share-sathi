"""Keeps market data fresh in the background while the app runs."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

import httpx

from .config import Settings
from .market_hours import MarketCalendar, now_ist
from .nse_client import McpClient, NseError
from .nse_data import download_stock_list, fetch_indices, scan_equities, summarize_market
from .store import Store

log = logging.getLogger(__name__)

STOCK_LIST_MAX_AGE = timedelta(hours=20)
STOCK_LIST_RETRY_AFTER = timedelta(hours=1)

Listener = Callable[[], Awaitable[None]]


@dataclass
class Feed:
    """The latest good data from one source, plus the latest error, if any."""

    label: str
    data: Any = None
    fetched_at: datetime | None = None
    error: str | None = None
    error_at: datetime | None = None

    def succeeded(self, data: Any, when: datetime) -> None:
        if self.error:
            log.info("%s: working again", self.label)
        self.data, self.fetched_at = data, when
        self.error = self.error_at = None

    def failed(self, message: str, when: datetime) -> None:
        if message != self.error:  # log each new problem once, not every minute
            log.warning("%s: %s", self.label, message)
        self.error, self.error_at = message, when


class Collector:
    def __init__(
        self,
        settings: Settings,
        calendar: MarketCalendar,
        nse: McpClient,
        http: httpx.AsyncClient,
        store: Store,
    ) -> None:
        self._settings = settings
        self._calendar = calendar
        self._nse = nse
        self._http = http
        self._store = store
        self.indices = Feed("Index data")
        self.market = Feed("Stock data")
        self.stock_list = Feed("NSE company list")
        self.quotes: dict[str, dict[str, Any]] = {}  # latest quote of every NSE stock
        self.names: dict[str, str] = {}  # symbol -> company name
        self.indices_listeners: list[Listener] = []
        self.market_listeners: list[Listener] = []
        self._stock_list_tried_at: datetime | None = None

    def load_saved(self) -> None:
        """Use the last saved data until fresh data arrives."""
        for name, feed in (("indices", self.indices), ("market", self.market)):
            saved = self._store.load_snapshot(name)
            if saved:
                feed.data, feed.fetched_at = saved
        saved_quotes = self._store.load_snapshot("quotes")
        if saved_quotes:
            self.quotes = {quote["symbol"]: quote for quote in saved_quotes[0]}
        self.names = self._store.load_stock_names()
        if self.names:
            self.stock_list.data = {"count": len(self.names)}
            self.stock_list.fetched_at = self._store.stocks_updated_at()

    def index(self, name: str) -> dict[str, Any] | None:
        for row in (self.indices.data or {}).get("indices", []):
            if row["name"] == name:
                return row
        return None

    async def run(self) -> None:
        await self._update_stock_list_if_old()
        await asyncio.gather(
            self._repeat(self._update_indices, self._settings.indices_interval, self.indices),
            self._repeat(self._update_market, self._settings.stocks_interval, self.market),
        )

    async def _repeat(self, job: Callable[[], Awaitable[None]], interval: int, feed: Feed) -> None:
        while True:
            if self._needs_update(feed):
                try:
                    await job()
                except Exception:  # a bug, not an NSE problem: log it and keep going
                    log.exception("Unexpected error in %s", job.__name__)
            await asyncio.sleep(self._pause(interval))

    def _needs_update(self, feed: Feed) -> bool:
        """Whether NSE can have newer data than `feed` has now."""
        now = now_ist()
        if self._calendar.in_collect_window(now):
            return True
        # Closed: NSE's data stays the same until the next session, so one update
        # after the close is enough. A failed update is tried again on each wake-up.
        try:
            last_close = self._calendar.last_collect_end(now)
        except ValueError:
            log.exception("Could not work out the last market session")
            return True
        return feed.fetched_at is None or feed.fetched_at < last_close

    def _pause(self, interval: int) -> float:
        now = now_ist()
        try:
            if self._calendar.in_collect_window(now):
                return float(interval)
            # The market is closed: update rarely, but wake up when it opens.
            until_open = (self._calendar.next_collect_start(now) - now).total_seconds()
        except ValueError:
            log.exception("Could not work out the next market session")
            return float(self._settings.idle_interval)
        return max(5.0, min(float(self._settings.idle_interval), until_open))

    async def _update_indices(self) -> None:
        try:
            data = await fetch_indices(self._nse)
        except NseError as exc:
            self.indices.failed(str(exc), now_ist())
            return
        when = now_ist()
        self.indices.succeeded(data, when)
        await asyncio.to_thread(self._store.save_snapshot, "indices", data, when)
        await _notify(self.indices_listeners)

    async def _update_market(self) -> None:
        await self._update_stock_list_if_old()
        try:
            quotes = await scan_equities(self._nse)
        except NseError as exc:
            self.market.failed(str(exc), now_ist())
            return
        summary = summarize_market(quotes, self.names)
        when = now_ist()
        self.quotes = {quote["symbol"]: quote for quote in quotes}
        self.market.succeeded(summary, when)
        await asyncio.to_thread(self._store.save_snapshot, "market", summary, when)
        await asyncio.to_thread(self._store.save_snapshot, "quotes", quotes, when)
        await _notify(self.market_listeners)

    async def _update_stock_list_if_old(self) -> None:
        now = now_ist()
        updated = self.stock_list.fetched_at
        if updated and now - updated < STOCK_LIST_MAX_AGE:
            return
        tried = self._stock_list_tried_at
        if tried and now - tried < STOCK_LIST_RETRY_AFTER:
            return
        self._stock_list_tried_at = now
        try:
            stocks = await download_stock_list(self._http, self._settings.stock_list_url)
        except NseError as exc:
            self.stock_list.failed(str(exc), now)
            return
        await asyncio.to_thread(self._store.replace_stocks, stocks, now)
        self.names = {stock["symbol"]: stock["name"] for stock in stocks}
        self.stock_list.succeeded({"count": len(stocks)}, now)
        log.info("NSE company list updated: %d companies", len(stocks))


async def _notify(listeners: list[Listener]) -> None:
    for listener in listeners:
        try:
            await listener()
        except Exception:
            log.exception("Error while handling new market data")
