"""The web server: the dashboard page and the JSON it reads."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import mimetypes
from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Any

import httpx
from fastapi import FastAPI, Request, Response
from fastapi.staticfiles import StaticFiles

from . import __version__
from .collector import Collector
from .config import PACKAGE_DIR, Settings
from .market_hours import MarketCalendar, now_ist
from .nse_client import McpClient
from .store import Store
from .views import market_now

APP_ID = "share-sathi"
USER_AGENT = f"ShareSathi/{__version__} (personal dashboard)"

log = logging.getLogger(__name__)

# Some Windows computers map .js to text/plain in the registry, which stops the
# browser from running the page script. Set the correct types explicitly.
mimetypes.add_type("text/javascript", ".js")
mimetypes.add_type("text/css", ".css")


def create_app(settings: Settings) -> FastAPI:
    try:
        calendar = MarketCalendar.from_file(settings.holidays_file)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise SystemExit(f"{settings.holidays_file.name} padhne me dikkat: {exc}") from None

    @contextlib.asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        store = Store(settings.db_path)
        store.init()
        timeout = httpx.Timeout(30.0, connect=10.0)
        async with httpx.AsyncClient(
            timeout=timeout, headers={"User-Agent": USER_AGENT}, follow_redirects=True
        ) as http:
            nse = McpClient(http, settings.nse_live_url)
            collector = Collector(settings, calendar, nse, http, store)
            collector.load_saved()
            app.state.collector = collector
            task = asyncio.create_task(collector.run(), name="collector")
            task.add_done_callback(_report_crash)
            try:
                yield
            finally:
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await task

    app = FastAPI(title="Share Sathi", version=__version__, lifespan=lifespan)

    @app.middleware("http")
    async def always_revalidate(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        # Makes the browser pick up new page files right after an app update.
        response = await call_next(request)
        response.headers.setdefault("Cache-Control", "no-cache")
        return response

    @app.get("/api/health")
    async def health() -> dict[str, Any]:
        return {"ok": True, "app": APP_ID, "version": __version__}

    @app.get("/api/market-now")
    async def get_market_now(request: Request) -> dict[str, Any]:
        now = now_ist()
        return market_now(now, calendar.status(now), request.app.state.collector)

    app.mount("/", StaticFiles(directory=PACKAGE_DIR / "static", html=True), name="static")
    return app


def _report_crash(task: asyncio.Task[None]) -> None:
    if not task.cancelled() and task.exception() is not None:
        log.error("Background updates stopped", exc_info=task.exception())
