"""Where one share stands against the buy list's rule: for /check, your shares and your watchlist.

The numbers come from NSE's end-of-day prices, the same ones the weekly list
uses, so they are about the latest close, not the live price. The conditions
are the rule's own (strategy.py), so a share that passes them here is one the
weekly list could pick, if it is in NIFTY 100.

For your shares, the sell rule's "15% below the highest price since buying"
counts from the day the share came into the bot's record, because a holdings
file does not say when you bought.
"""

from __future__ import annotations

import bisect
from dataclasses import dataclass
from datetime import date

from .strategy import BENCHMARK, TRAIL, Market, exit_reason, has_enough_history


@dataclass(frozen=True)
class Status:
    symbol: str
    day: date  # the session the numbers are from
    close: float
    sma: float | None  # 200-day average
    change: float | None  # over the last 6 months, as a fraction
    bench_change: float | None  # NIFTY 50 over the same 6 months
    high: float  # highest close of the last 6 months
    member: bool  # in NIFTY 100, so the weekly list can pick it
    enough: bool  # enough days of prices for the average and the 6-month change
    sell: str | None = None  # your shares: "trailing" or "trend" when the rule says sell
    peak: float | None = None  # your shares: highest close since the share came into the record

    @property
    def above_sma(self) -> bool:
        return self.sma is not None and self.close > self.sma

    @property
    def ahead(self) -> bool:
        """Rose more than NIFTY 50 over the last 6 months."""
        return self.change is not None and self.bench_change is not None and self.change > self.bench_change

    @property
    def near_high(self) -> bool:
        """Less than 15% below its 6-month high, so the sell rule would not sell it right away."""
        return self.close > self.high * (1 - TRAIL)

    @property
    def buy_ok(self) -> bool:
        """Passes all the buy list's conditions. Only NIFTY 100 shares make the list itself."""
        return self.enough and self.above_sma and self.ahead and self.near_high


def status(market: Market, symbol: str, since: date | None = None) -> Status | None:
    """Where `symbol` stands at its latest close. Give `since` for a share you hold."""
    series = market.bench if symbol == BENCHMARK else market.stocks.get(symbol)
    if series is None or not series.days:
        return None
    i = len(series.days) - 1
    day = series.days[i]
    j = market.bench.at.get(day)
    sell = peak = None
    if since is not None:
        first = min(bisect.bisect_left(series.days, since), i)
        peak = max(series.close[first : i + 1])
        sell = exit_reason(series, i, peak)  # the same check paper trading uses
    return Status(
        symbol=symbol,
        day=day,
        close=series.close[i],
        sma=series.sma[i],
        change=series.change[i],
        bench_change=market.bench.change[j] if j is not None else None,
        high=series.high[i],
        member=symbol in market.members,
        enough=j is not None and has_enough_history(series, i, market.bench, j),
        sell=sell,
        peak=peak,
    )
