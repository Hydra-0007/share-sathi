"""Runs everything together: NSE data updates, the Telegram bot, automatic messages,
the weekly buy list with paper trading, and keeping the computer awake while
there is work."""

from __future__ import annotations

import asyncio
from collections.abc import Coroutine
from typing import Any

import httpx

from . import __version__, messages
from .ai import LocalModel
from .awake import KeepAwake
from .bot import Bot
from .collector import Collector
from .config import Settings
from .market_hours import MarketCalendar
from .notifier import Notifier
from .nse_client import McpClient
from .research import Research
from .stopper import watch_for_stop
from .store import Store
from .telegram_api import TelegramApi
from .telegram_setup import TelegramConfig

USER_AGENT = f"ShareSathi/{__version__} (personal market alerts)"
HISTORY_CALL_GAP = 0.5  # seconds between calls to NSE's history server


async def run(settings: Settings, calendar: MarketCalendar, config: TelegramConfig) -> None:
    store = Store(settings.db_path)
    store.init()
    timeout = httpx.Timeout(30.0, connect=10.0)
    async with httpx.AsyncClient(
        timeout=timeout, headers={"User-Agent": USER_AGENT}, follow_redirects=True
    ) as http:
        collector = Collector(settings, calendar, McpClient(http, settings.nse_live_url), http, store)
        collector.load_saved()
        # The first download of 5 years makes about 2,000 calls. NSE's firewall
        # blocks a computer that asks too fast, so they go at most 2 a second.
        history = McpClient(http, settings.nse_history_url, min_interval=HISTORY_CALL_GAP)
        research = Research(settings, calendar, history, http, store)
        api = TelegramApi(http, config.token, settings.telegram_api_url)
        # Your AI model on this computer, if Ollama runs. Everything works without it too.
        model = LocalModel(http, settings.ollama_url, settings.ollama_model)
        bot = Bot(api, config, settings.telegram_file, store, collector, calendar, research, model)
        research.send = bot.send
        research.ai = model
        research.positions = lambda: messages.positions(store.holdings(), collector)
        notifier = Notifier(store, collector, calendar, bot.send)
        collector.indices_listeners.append(notifier.on_indices_update)
        collector.market_listeners.append(notifier.on_market_update)
        keep_awake = KeepAwake(store, calendar, lambda: research.up_to_date)
        await _run_together(
            collector.run(),
            bot.run(),
            notifier.run(),
            research.run(),
            keep_awake.run(),
            watch_for_stop(settings.stop_request_path),
        )


async def pair(settings: Settings, calendar: MarketCalendar, config: TelegramConfig) -> None:
    """start.bat's first-time setup: show the link, and wait until your Telegram is connected."""
    store = Store(settings.db_path)
    store.init()
    timeout = httpx.Timeout(30.0, connect=10.0)
    async with httpx.AsyncClient(timeout=timeout, headers={"User-Agent": USER_AGENT}) as http:
        collector = Collector(settings, calendar, McpClient(http, settings.nse_live_url), http, store)
        api = TelegramApi(http, config.token, settings.telegram_api_url)
        bot = Bot(api, config, settings.telegram_file, store, collector, calendar)
        await bot.run(until_paired=True)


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
