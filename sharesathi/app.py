"""Runs everything together: NSE data updates, the Telegram bot and automatic messages."""

from __future__ import annotations

import asyncio
from collections.abc import Coroutine
from typing import Any

import httpx

from . import __version__
from .bot import Bot
from .collector import Collector
from .config import Settings
from .market_hours import MarketCalendar
from .notifier import Notifier
from .nse_client import McpClient
from .stopper import watch_for_stop
from .store import Store
from .telegram_api import TelegramApi
from .telegram_setup import TelegramConfig

USER_AGENT = f"ShareSathi/{__version__} (personal market alerts)"


async def run(settings: Settings, calendar: MarketCalendar, config: TelegramConfig) -> None:
    store = Store(settings.db_path)
    store.init()
    timeout = httpx.Timeout(30.0, connect=10.0)
    async with httpx.AsyncClient(
        timeout=timeout, headers={"User-Agent": USER_AGENT}, follow_redirects=True
    ) as http:
        collector = Collector(settings, calendar, McpClient(http, settings.nse_live_url), http, store)
        collector.load_saved()
        api = TelegramApi(http, config.token, settings.telegram_api_url)
        bot = Bot(api, config, settings.telegram_file, store, collector, calendar)
        notifier = Notifier(store, collector, calendar, bot.send)
        collector.indices_listeners.append(notifier.on_indices_update)
        collector.market_listeners.append(notifier.on_market_update)
        await _run_together(
            collector.run(),
            bot.run(),
            notifier.run(),
            watch_for_stop(settings.stop_request_path),
        )


async def _run_together(*jobs: Coroutine[Any, Any, None]) -> None:
    """Run jobs that never end. If one fails, stop the others and raise its error."""
    tasks = [asyncio.create_task(job) for job in jobs]
    try:
        done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for task in done:
            task.result()  # raises the job's error
        raise RuntimeError("A background job stopped unexpectedly")
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
