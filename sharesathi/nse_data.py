"""Fetches NSE data and turns it into the shapes the app uses."""

from __future__ import annotations

import asyncio
import csv
import io
import math
import re
import string
from collections.abc import Awaitable, Iterable
from datetime import datetime
from typing import Any, TypeVar

import httpx

from .market_hours import IST
from .nse_client import McpClient, NseError

# cm_get_equity_stocks returns at most 500 stocks per call and can only filter
# by symbol prefix, so the full list is read one starting character at a time.
SCAN_PAGE_LIMIT = 500
SCAN_PREFIXES = string.ascii_uppercase + string.digits
SCAN_SPLIT_CHARS = SCAN_PREFIXES + "&-"
SCAN_CONCURRENCY = 4

T = TypeVar("T")

MAINBOARD_SERIES = {"EQ", "BE", "BZ"}
MIN_VALUE_CR = 1.0  # gainers and losers need at least Rs 1 crore traded today
TOP_N = 10

_MONTHS = {
    name: number
    for number, name in enumerate(
        ("JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"),
        start=1,
    )
}
_NSE_DATE = re.compile(r"(\d{1,2})-([A-Za-z]{3})-(\d{4})[ T](\d{1,2}):(\d{2})(?::(\d{2}))?")
_ISO_DATE = re.compile(r"(\d{4})-(\d{2})-(\d{2})[ T](\d{1,2}):(\d{2})(?::(\d{2}))?")


async def fetch_indices(client: McpClient) -> dict[str, Any]:
    """Latest values of all NSE indices (about 140)."""
    raw = await client.call_tool("cm_get_live_indices", {})
    groups = raw.get("indices") if isinstance(raw, dict) else None
    if not isinstance(groups, dict):
        raise NseError("cm_get_live_indices returned no index list")
    indices = []
    for group, rows in groups.items():
        for row in rows if isinstance(rows, list) else []:
            name = str(row.get("indexName") or "").strip()
            last = _number(row.get("last"))
            if name and last is not None:
                indices.append(
                    {
                        "name": name,
                        "group": group,
                        "last": last,
                        "prev_close": _number(row.get("previousClose")),
                        "change": _number(row.get("change")),
                        "pct": _number(row.get("percChange")),
                        "open": _number(row.get("open")),
                        "high": _number(row.get("high")),
                        "low": _number(row.get("low")),
                    }
                )
    if not indices:
        raise NseError("cm_get_live_indices returned an empty index list")
    return {"nse_time": _iso(parse_nse_time(raw.get("nseTimestamp"))), "indices": indices}


async def scan_equities(client: McpClient) -> list[dict[str, Any]]:
    """Latest quote of every stock in NSE's equity segment (about 3,150)."""
    limit = asyncio.Semaphore(SCAN_CONCURRENCY)

    async def fetch(prefix: str) -> list[dict[str, Any]]:
        async with limit:
            data = await client.call_tool(
                "cm_get_equity_stocks", {"limit": SCAN_PAGE_LIMIT, "symbolFilter": prefix}
            )
        rows = data.get("stocks") if isinstance(data, dict) else None
        if not isinstance(rows, list):
            raise NseError(f"cm_get_equity_stocks({prefix!r}) returned no stock list")
        if len(rows) < SCAN_PAGE_LIMIT:
            return rows
        # This prefix filled a whole page, so some stocks may be missing.
        # Ask again with one more character to get all of them.
        exact = [row for row in rows if row.get("symbol") == prefix]
        parts = await _gather_all(fetch(prefix + char) for char in SCAN_SPLIT_CHARS)
        return exact + [row for part in parts for row in part]

    pages = await _gather_all(fetch(prefix) for prefix in SCAN_PREFIXES)
    quotes: dict[str, dict[str, Any]] = {}
    for row in (row for page in pages for row in page):
        quote = _quote(row)
        if quote is None:
            continue
        # NSE sometimes repeats a row. Prefer the EQ series, then the busier row.
        seen = quotes.get(quote["symbol"])
        if seen is None or (quote["series"] == "EQ", quote["volume"]) > (
            seen["series"] == "EQ",
            seen["volume"],
        ):
            quotes[quote["symbol"]] = quote
    if len(quotes) < 500:
        raise NseError(f"Stock scan returned only {len(quotes)} stocks")
    return list(quotes.values())


async def download_stock_list(http: httpx.AsyncClient, url: str) -> list[dict[str, str]]:
    """NSE's official list of listed companies. It has no ETFs or other funds."""
    try:
        response = await http.get(url)
        response.raise_for_status()
    except httpx.HTTPError as exc:
        raise NseError(f"NSE stock list download failed: {exc.__class__.__name__}") from None
    reader = csv.DictReader(io.StringIO(response.content.decode("utf-8-sig", errors="replace")))
    stocks = []
    for raw in reader:
        row = {
            (key or "").strip().upper(): value.strip()
            for key, value in raw.items()
            if isinstance(value, str)
        }
        symbol = row.get("SYMBOL", "").upper()
        if symbol:
            stocks.append(
                {
                    "symbol": symbol,
                    "name": row.get("NAME OF COMPANY", ""),
                    "series": row.get("SERIES", ""),
                    "isin": row.get("ISIN NUMBER", ""),
                }
            )
    if len(stocks) < 500:
        raise NseError(f"NSE stock list has only {len(stocks)} rows")
    return stocks


def summarize_market(quotes: list[dict[str, Any]], names: dict[str, str]) -> dict[str, Any]:
    """Breadth, top gainers, top losers and most active stocks from a full scan.

    `names` maps symbol to company name from NSE's stock list. When it is
    available, ETFs and other funds are left out, because they are not shares
    of a company.
    """
    stocks = [q for q in quotes if q["series"] in MAINBOARD_SERIES]
    if names:
        stocks = [q for q in stocks if q["symbol"] in names]
    traded = [q for q in stocks if q["volume"] > 0 and q["pct"] is not None]
    advances = sum(1 for q in traded if q["pct"] > 0)
    declines = sum(1 for q in traded if q["pct"] < 0)
    liquid = [q for q in traded if q["value_cr"] >= MIN_VALUE_CR]

    def brief(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return [
            {
                "symbol": q["symbol"],
                "name": names.get(q["symbol"], ""),
                "ltp": q["ltp"],
                "change": q["change"],
                "pct": q["pct"],
                "value_cr": q["value_cr"],
                "volume": q["volume"],
            }
            for q in rows
        ]

    gainers = sorted(
        (q for q in liquid if q["pct"] > 0), key=lambda q: (q["pct"], q["value_cr"]), reverse=True
    )
    losers = sorted((q for q in liquid if q["pct"] < 0), key=lambda q: (q["pct"], -q["value_cr"]))
    active = sorted(traded, key=lambda q: q["value_cr"], reverse=True)
    times = [q["time"] for q in quotes if q["time"]]
    return {
        "nse_time": max(times) if times else None,
        "etfs_excluded": bool(names),
        "breadth": {
            "advances": advances,
            "declines": declines,
            "unchanged": len(traded) - advances - declines,
            "total": len(traded),
        },
        "gainers": brief(gainers[:TOP_N]),
        "losers": brief(losers[:TOP_N]),
        "active": brief(active[:TOP_N]),
    }


def parse_nse_time(value: Any) -> datetime | None:
    """Read NSE timestamps such as '25-Nov-2026 15:30:00' or '2026-11-25 16:00:29'.

    Month names are matched by hand so the result does not depend on the
    language settings of the computer.
    """
    if not isinstance(value, str):
        return None
    text = value.strip()
    try:
        if match := _NSE_DATE.fullmatch(text):
            day, month_name, year, hour, minute, second = match.groups()
            month = _MONTHS.get(month_name.upper())
            if month is None:
                return None
            return datetime(
                int(year), month, int(day), int(hour), int(minute), int(second or 0), tzinfo=IST
            )
        if match := _ISO_DATE.fullmatch(text):
            year, month, day, hour, minute, second = match.groups()
            return datetime(
                int(year), int(month), int(day), int(hour), int(minute), int(second or 0), tzinfo=IST
            )
    except ValueError:  # impossible dates such as 31-Feb
        return None
    return None


async def _gather_all(coroutines: Iterable[Awaitable[T]]) -> list[T]:
    """Like asyncio.gather, but cancels the other calls as soon as one fails.

    Without this, an internet outage would leave dozens of doomed requests
    retrying in the background.
    """
    tasks = [asyncio.ensure_future(coroutine) for coroutine in coroutines]
    try:
        return list(await asyncio.gather(*tasks))
    except BaseException:
        for task in tasks:
            task.cancel()
        raise


def _quote(row: Any) -> dict[str, Any] | None:
    if not isinstance(row, dict):
        return None
    symbol = str(row.get("symbol") or "").strip().upper()
    ltp = _number(row.get("lastTradedPrice"))
    if not symbol or ltp is None:
        return None
    return {
        "symbol": symbol,
        "series": str(row.get("series") or "").strip().upper(),
        "ltp": ltp,
        "open": _number(row.get("openPrice")),
        "high": _number(row.get("highPrice")),
        "low": _number(row.get("lowPrice")),
        "prev_close": _number(row.get("preClosePrice")),
        "change": _number(row.get("change")),
        "pct": _number(row.get("perChange")),
        "volume": int(_number(row.get("volume")) or 0),
        "value_cr": _number(row.get("value")) or 0.0,  # NSE sends traded value in Rs crore
        "high_52w": _number(row.get("fiftyTwoWeekHigh")),
        "low_52w": _number(row.get("fiftyTwoWeekLow")),
        "time": _iso(parse_nse_time(row.get("latestTimestamp"))),
    }


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, str):
        value = value.replace(",", "").strip()
        if not value:
            return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _iso(moment: datetime | None) -> str | None:
    return moment.isoformat() if moment else None
