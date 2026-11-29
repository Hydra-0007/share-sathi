"""Daily price history from NSE, for the buy list and its test.

Source: NSE's bhavcopy MCP server, made from NSE's official end-of-day files.
It keeps about 5 years of shares and ETFs (but only about a year of indices,
so NIFTY 50 is followed through the NIFTYBEES ETF). Its prices are not adjusted for bonus issues, splits
or demergers, so the corporate actions are downloaded too, and strategy.py
adjusts the prices with them.

The server files each day under the symbol the share had that day, and
symbols change: ZOMATO became ETERNAL in April 2025. NSE's list of symbol
changes is used to join the parts.
"""

from __future__ import annotations

import asyncio
import csv
import io
import logging
import math
from datetime import date, timedelta
from typing import Any

import httpx

from .nse_client import McpClient, NseBlocked, NseError
from .strategy import Action, Candle

log = logging.getLogger(__name__)

STOCK_MONTHS = 3  # the most the server sends per call
SHARE_SERIES = {"EQ", "BE", "BZ"}  # the share itself, not its bonds or warrants
TRIES = 3  # attempts per call: a first download makes about 2,000 calls
MAX_CHUNKS = 60  # stops the loop if the server keeps sending older chunks
MAX_RENAMES = 5  # symbol changes followed back for one share

Renames = dict[str, list[tuple[str, date]]]  # new symbol -> [(old symbol, first day of the new one)]

_MONTHS = {
    name: number
    for number, name in enumerate(
        ("JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"), start=1
    )
}


# ---------- prices ----------


async def stock_candles(
    client: McpClient,
    symbol: str,
    since: date,
    renames: Renames,
    *,
    until: date | None = None,
    _depth: int = 0,
) -> list[Candle]:
    """Daily candles of a share from `since` to `until` (default: the latest day).

    Days traded under an older symbol are included.
    """
    rows = await _chunks(client, "get_stock_history", {"symbol": symbol}, STOCK_MONTHS, since, until)
    candles = {c.day: c for c in _stock_rows(rows) if c.day >= since}
    if _depth < MAX_RENAMES:
        for old, first_day in renames.get(symbol, []):
            if old == symbol or first_day <= since:
                continue
            older = await stock_candles(
                client, old, since, renames, until=first_day - timedelta(days=1), _depth=_depth + 1
            )
            for candle in older:
                if candle.day < first_day:
                    candles.setdefault(candle.day, candle)
    return sorted(candles.values(), key=lambda c: c.day)


async def corporate_actions(client: McpClient, symbol: str, since: date, until: date) -> list[Action]:
    """Bonus issues, splits, demergers and dividends of a share, by ex-date."""
    data = await _call(
        client,
        "get_corporate_actions",
        {"symbol": symbol, "fromDate": since.isoformat(), "toDate": until.isoformat()},
        missing_ok=False,  # for this tool an error means the lookup failed, not "none"
    )
    if data is None:
        return []
    if data.get("warning"):
        log.info("Corporate actions of %s may be incomplete: %s", symbol, str(data["warning"])[:200])
    actions = []
    for row in data.get("actions") or []:
        if not isinstance(row, dict):
            continue
        day = _day(row.get("exDate"))
        if day is None:
            continue
        factor = _number(row.get("adjustmentFactor"))
        actions.append(
            Action(
                ex_day=day,
                kind=str(row.get("actionType") or "").strip().upper(),
                purpose=str(row.get("purpose") or "").strip()[:200],
                factor=factor if factor is not None and factor > 0 else 1.0,
            )
        )
    return actions


async def _chunks(
    client: McpClient,
    tool: str,
    args: dict[str, Any],
    months: int,
    since: date,
    until: date | None,
) -> list[dict[str, Any]]:
    """Rows from the newest chunk back to `since`, following the server's next_end_date."""
    rows: list[dict[str, Any]] = []
    end = until.isoformat() if until else "today"
    for _ in range(MAX_CHUNKS):
        data = await _call(client, tool, {**args, "months": months, "endDate": end})
        if data is None:
            break  # nothing in this window, so nothing older either
        part = data.get("data")
        if isinstance(part, list):
            rows += [row for row in part if isinstance(row, dict)]
        following = _day(data.get("next_end_date"))
        if following is None or following < since or following.isoformat() >= end:
            break
        end = following.isoformat()
    return rows


async def _call(
    client: McpClient, tool: str, args: dict[str, Any], *, missing_ok: bool = True
) -> dict[str, Any] | None:
    """One tool call, tried again on network trouble. None when the server has no such data."""
    for attempt in range(TRIES):
        try:
            data = await client.call_tool(tool, args, check_error=False)
        except NseBlocked:
            raise  # asking again would only keep the block going
        except NseError:
            if attempt == TRIES - 1:
                raise
            await asyncio.sleep(2.0 * (attempt + 1))
            continue
        if not isinstance(data, dict):
            raise NseError(f"{tool} sent an answer in an unexpected format")
        error = data.get("error")
        if error:
            if missing_ok and "not found" in str(error).lower():
                return None
            raise NseError(f"{tool} failed: {str(error)[:200]}")
        return data
    raise NseError(f"{tool} failed")


def _stock_rows(rows: list[dict[str, Any]]) -> list[Candle]:
    """Candles of the share itself. When a day has several of its series, EQ wins.

    The server keeps one row per symbol and day, and on some days that row is
    the company's bond or warrant (series N3, W3 and so on) at a very different
    price. Those rows are dropped, so such a day has no price.
    """
    by_day: dict[date, tuple[bool, Candle]] = {}
    for row in rows:
        series = str(row.get("series") or "").strip().upper()
        if series not in SHARE_SERIES:
            continue
        candle = _candle(row)
        if candle is None:
            continue
        seen = by_day.get(candle.day)
        if seen is None or (series == "EQ" and not seen[0]):
            by_day[candle.day] = (series == "EQ", candle)
    return [candle for _, candle in by_day.values()]


def _candle(row: dict[str, Any]) -> Candle | None:
    day = _day(row.get("date"))
    close = _number(row.get("close"))
    if day is None or close is None or close <= 0:
        return None
    open_ = _number(row.get("open"))
    if open_ is None or open_ <= 0:
        open_ = close  # some indices have no opening value
    high = _number(row.get("high")) or max(open_, close)
    low = _number(row.get("low")) or min(open_, close)
    return Candle(day, open_, high, low, close, _number(row.get("volume")) or 0.0)


# ---------- NSE's lists ----------


async def index_members(http: httpx.AsyncClient, url: str) -> dict[str, str]:
    """The shares in NSE's NIFTY 100 list now: symbol -> sector."""
    members = {}
    for row in await _csv_rows(http, url):
        symbol = row.get("SYMBOL", "").upper()
        if symbol:
            members[symbol] = row.get("INDUSTRY", "")
    if len(members) < 50:
        raise NseError(f"The NIFTY 100 list has only {len(members)} shares")
    return members


async def symbol_changes(http: httpx.AsyncClient, url: str) -> Renames:
    """NSE's list of symbol changes: new symbol -> [(old symbol, first day of the new one)]."""
    renames: Renames = {}
    for row in await _csv_rows(http, url):
        old, new = row.get("OLD SYMBOL", "").upper(), row.get("NEW SYMBOL", "").upper()
        day = _nse_day(row.get("EFFECTIVE DATE", ""))
        if old and new and old != new and day:
            renames.setdefault(new, []).append((old, day))
    if not renames:
        raise NseError("NSE's list of symbol changes is empty")
    return renames


async def _csv_rows(http: httpx.AsyncClient, url: str) -> list[dict[str, str]]:
    try:
        response = await http.get(url)
        response.raise_for_status()
    except httpx.HTTPError as exc:
        raise NseError(f"download failed: {exc.__class__.__name__}") from None
    text = response.content.decode("utf-8-sig", errors="replace")
    rows = []
    for raw in csv.DictReader(io.StringIO(text)):
        rows.append(
            {
                (key or "").strip().upper(): value.strip()
                for key, value in raw.items()
                if isinstance(value, str)
            }
        )
    return rows


# ---------- small helpers ----------


def renames_to_json(renames: Renames) -> dict[str, list[list[str]]]:
    return {new: [[old, day.isoformat()] for old, day in olds] for new, olds in renames.items()}


def renames_from_json(raw: Any) -> Renames:
    renames: Renames = {}
    if isinstance(raw, dict):
        for new, olds in raw.items():
            for item in olds if isinstance(olds, list) else []:
                if isinstance(item, list) and len(item) == 2 and (day := _day(item[1])):
                    renames.setdefault(str(new), []).append((str(item[0]), day))
    return renames


def _day(value: Any) -> date | None:
    if not isinstance(value, str):
        return None
    try:
        return date.fromisoformat(value.strip()[:10])
    except ValueError:
        return None


def _nse_day(value: str) -> date | None:
    """'09-APR-2025' -> 2025-04-09, without depending on the computer's language."""
    parts = value.strip().split("-")
    if len(parts) != 3 or parts[1].upper() not in _MONTHS:
        return None
    try:
        return date(int(parts[2]), _MONTHS[parts[1].upper()], int(parts[0]))
    except ValueError:
        return None


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        number = float(str(value).replace(",", "").strip())
    except ValueError:
        return None
    return number if math.isfinite(number) else None
