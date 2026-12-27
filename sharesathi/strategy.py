"""The rule behind the weekly buy list, and a day-by-day simulation of following it.

The rule is meant for holding shares for weeks to a few months:

- Buy list: NIFTY 100 shares that closed above their 200-day average, rose
  more than NIFTY 50 over the last 6 months, and are less than 15% below
  their highest close of those 6 months. The 5 furthest ahead of NIFTY 50
  make the week's list. The last condition keeps a share that the sell rule
  would sell off the list.
- Sell: when a share closes 15% below its highest price since it was bought,
  or closes below its 200-day average.
- The list is made after the last session of a week. Buying and selling
  happen at the opening price of the next session: a closing price is known
  only after the close, so nobody can trade at it.

`simulate` follows the rule one session at a time, with Groww's charges. The
test on past data and paper trading both run it, so both follow exactly the
same rule on the same prices. Nothing here downloads anything or places orders.
"""

from __future__ import annotations

import bisect
import math
from collections import deque
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field, replace
from datetime import date
from itertools import groupby

# NIFTY 50 is followed through NIFTYBEES, an ETF that tracks it: NSE's history
# server has 5 years for it, but only about a year for the index itself. It is
# also what you would buy instead of following the rule.
BENCHMARK = "NIFTYBEES"
SMA_DAYS = 200
LOOKBACK_DAYS = 126  # about 6 months of sessions
SLOTS = 5  # the most shares held at a time, and the length of the weekly list
TRAIL = 0.15  # sell after this fall from the highest price since buying
MIN_PRESENT = 0.95  # a share needs prices for this share of the last SMA_DAYS sessions
PAPER_WEEKS = 13  # paper trading's report card comes after this many weeks


@dataclass(frozen=True)
class Candle:
    """One session of one share or index, as NSE published it."""

    day: date
    open: float
    high: float
    low: float
    close: float
    volume: float


@dataclass(frozen=True)
class Action:
    """A corporate action from NSE."""

    ex_day: date
    kind: str  # BONUS, SPLIT, DIVIDEND, OTHER, ...
    purpose: str  # NSE's text, such as "Bonus 1:1" or "Demerger"
    factor: float  # NSE's price adjustment factor: 0.5 for a 1:1 bonus, 1.0 when NSE gives none


# ---------- Groww's charges for delivery trades (https://groww.in/pricing) ----------

BROKERAGE_RATE = 0.001  # 0.1%, at most Rs 20 and at least Rs 5 per order
BROKERAGE_MAX = 20.0
BROKERAGE_MIN = 5.0
STT_RATE = 0.001  # on buying and on selling
STAMP_RATE = 0.00015  # on buying
FEE_RATE = 0.0000307 + 0.000001 + 0.000001  # NSE transaction, SEBI turnover and IPFT charges
DP_CHARGE = 20.0  # per sale: depository Rs 3.5 + Groww Rs 16.5
DP_FREE_BELOW = 100.0
GST_RATE = 0.18  # on brokerage, DP, transaction, SEBI and IPFT charges


def charges(side: str, value: float) -> float:
    """What Groww takes for one delivery order worth `value` rupees. `side` is 'buy' or 'sell'."""
    if value <= 0:
        return 0.0
    brokerage = max(BROKERAGE_MIN, min(BROKERAGE_MAX, value * BROKERAGE_RATE))
    fees = value * FEE_RATE
    dp = DP_CHARGE if side == "sell" and value >= DP_FREE_BELOW else 0.0
    stamp = value * STAMP_RATE if side == "buy" else 0.0
    return brokerage + value * STT_RATE + stamp + fees + dp + GST_RATE * (brokerage + fees + dp)


# ---------- prices ----------


@dataclass
class Series:
    """Daily prices of one share or index, oldest first.

    Prices before a bonus issue, split or demerger are scaled down, so those
    days do not look like falls. Comparisons inside the series, such as a
    close against its 200-day average, do not change when later actions scale
    all the earlier prices again.
    """

    symbol: str
    days: list[date]
    open: list[float]
    close: list[float]
    sma: list[float | None]  # average close of the last SMA_DAYS sessions
    change: list[float | None]  # change over the last LOOKBACK_DAYS sessions, as a fraction
    high: list[float]  # highest close of the last LOOKBACK_DAYS sessions
    at: dict[date, int]  # day -> position in the lists

    @classmethod
    def build(
        cls, symbol: str, candles: Iterable[Candle], factors: dict[date, float] | None = None
    ) -> Series:
        rows = sorted(candles, key=lambda c: c.day)
        days = [c.day for c in rows]
        scale = _scales(days, factors or {})
        opens = [c.open * k for c, k in zip(rows, scale, strict=True)]
        closes = [c.close * k for c, k in zip(rows, scale, strict=True)]
        return cls(
            symbol=symbol,
            days=days,
            open=opens,
            close=closes,
            sma=_moving_average(closes, SMA_DAYS),
            change=_changes(closes, LOOKBACK_DAYS),
            high=_rolling_max(closes, LOOKBACK_DAYS),
            at={day: i for i, day in enumerate(days)},
        )


def adjustment_factors(candles: list[Candle], actions: Iterable[Action]) -> dict[date, float]:
    """Price factors by ex-date: prices before that day are multiplied by them.

    Bonus issues and splits use NSE's factor. For a demerger NSE gives 1.0,
    so the factor is the ex-date's opening price over the close before it.
    NSE sets that opening price in a special session, so the gap is the value
    that moved to the new company. Dividends are not adjusted, the same as in
    the NIFTY 50 index the rule is compared with.
    """
    by_day = {c.day: c for c in candles}
    days = sorted(by_day)
    nse: dict[date, float] = {}  # NSE's factors, multiplied when one day has several actions
    demergers: set[date] = set()
    seen: set[tuple[date, str, float]] = set()
    for action in actions:
        key = (action.ex_day, action.kind, round(action.factor, 6))
        if key in seen:
            continue  # the same action, listed under an old and a new symbol
        seen.add(key)
        if action.factor > 0 and abs(action.factor - 1.0) > 1e-9:
            nse[action.ex_day] = nse.get(action.ex_day, 1.0) * action.factor
        elif "demerger" in action.purpose.lower():
            demergers.add(action.ex_day)
    factors: dict[date, float] = {}
    for ex_day in sorted(set(nse) | demergers):
        gap = _opening_gap(days, by_day, ex_day)
        factor = nse.get(ex_day)
        if factor is not None and gap is not None and abs(gap / factor - 1) > FACTOR_TOLERANCE:
            # The price did not move as NSE's factor says. Seen for TVSMOTOR's bonus of
            # preference shares in Aug 2025: factor 0.2, but the price stayed the same.
            factor = None
        if factor is None and ex_day in demergers and gap is not None and 0.05 < gap < 0.995:
            factor = gap
        if factor is not None and 0.02 < factor < 50:
            factors[ex_day] = factor
    return factors


FACTOR_TOLERANCE = 0.25  # how far the real opening gap may be from NSE's factor


def _opening_gap(days: list[date], by_day: dict[date, Candle], ex_day: date) -> float | None:
    """The ex-date's opening price over the close of the session before, if both exist."""
    if ex_day not in by_day:
        return None
    i = bisect.bisect_left(days, ex_day)
    if i == 0 or by_day[days[i - 1]].close <= 0:
        return None
    return by_day[ex_day].open / by_day[days[i - 1]].close


def _scales(days: list[date], factors: dict[date, float]) -> list[float]:
    """For each day, the product of the factors of all actions after it."""
    events = sorted(factors.items(), reverse=True)
    scale = [1.0] * len(days)
    running, k = 1.0, 0
    for i in range(len(days) - 1, -1, -1):
        while k < len(events) and events[k][0] > days[i]:
            running *= events[k][1]
            k += 1
        scale[i] = running
    return scale


def _moving_average(values: list[float], n: int) -> list[float | None]:
    averages: list[float | None] = [None] * len(values)
    total = 0.0
    for i, value in enumerate(values):
        total += value
        if i >= n:
            total -= values[i - n]
        if i >= n - 1:
            averages[i] = total / n
    return averages


def _rolling_max(values: list[float], n: int) -> list[float]:
    """The highest of the last `n` values at each position."""
    highs: list[float] = []
    window: deque[int] = deque()  # positions of falling values; the first is the highest
    for i, value in enumerate(values):
        while window and values[window[-1]] <= value:
            window.pop()
        window.append(i)
        if window[0] <= i - n:
            window.popleft()
        highs.append(values[window[0]])
    return highs


def _changes(values: list[float], n: int) -> list[float | None]:
    return [
        values[i] / values[i - n] - 1 if i >= n and values[i - n] > 0 else None
        for i in range(len(values))
    ]


# ---------- the buy list ----------


@dataclass(frozen=True)
class Pick:
    """A share on the week's buy list, and why it is there."""

    symbol: str
    price: float  # close on the list's day
    change: float  # over the last 6 months, as a fraction
    bench_change: float  # NIFTY 50 over the same 6 months
    above_sma: float  # how far the close is above the 200-day average, as a fraction
    sector: str

    @property
    def lead(self) -> float:
        return self.change - self.bench_change


@dataclass
class Market:
    """Price history of the shares and NIFTY 50, ready for the rule."""

    stocks: dict[str, Series]
    bench: Series
    members: dict[str, str]  # NIFTY 100 symbol -> sector; only these can be picked
    next_session: Callable[[date], date]  # the session after a day, used for the newest day

    @property
    def days(self) -> list[date]:
        return self.bench.days

    def is_week_end(self, day: date) -> bool:
        """Whether `day` is the last session of its week, such as a Friday."""
        i = self.bench.at[day]
        following = self.bench.days[i + 1] if i + 1 < len(self.bench.days) else self.next_session(day)
        return following.isocalendar()[:2] != day.isocalendar()[:2]

    def last_week_end(self) -> date | None:
        for day in reversed(self.days):
            if self.is_week_end(day):
                return day
        return None

    def coverage(self, day: date) -> float:
        """The share of NIFTY 100 members that have a price on `day`."""
        if not self.members:
            return 0.0
        have = sum(1 for s in self.members if s in self.stocks and day in self.stocks[s].at)
        return have / len(self.members)

    def first_ready_day(self) -> date | None:
        """The first day when the rule can work: half the members have 200 days of prices."""
        for j, day in enumerate(self.bench.days):
            if self.bench.change[j] is None:
                continue
            ready = 0
            for symbol in self.members:
                series = self.stocks.get(symbol)
                i = series.at.get(day) if series else None
                if series is not None and i is not None and series.sma[i] is not None:
                    ready += 1
            if self.members and ready * 2 >= len(self.members):
                return day
        return None

    def picks(self, day: date) -> list[Pick]:
        """The buy list for the session `day`, best first."""
        j = self.bench.at.get(day)
        if j is None:
            return []
        bench_change = self.bench.change[j]
        if bench_change is None:
            return []
        found = []
        for symbol, sector in self.members.items():
            series = self.stocks.get(symbol)
            i = series.at.get(day) if series else None
            if series is None or i is None or not has_enough_history(series, i, self.bench, j):
                continue
            sma, change = series.sma[i], series.change[i]
            close = series.close[i]
            if sma is None or change is None or close <= sma or change <= bench_change:
                continue
            if close <= series.high[i] * (1 - TRAIL):
                continue  # already as far down as the sell rule allows
            found.append(Pick(symbol, close, change, bench_change, close / sma - 1, sector))
        found.sort(key=lambda p: (-p.lead, p.symbol))
        return found[:SLOTS]


def has_enough_history(series: Series, i: int, bench: Series, j: int) -> bool:
    """Whether a share has prices on enough of the last SMA_DAYS sessions, up to its
    session `i` (NIFTY 50's session `j`, the same day).

    Some days of some shares are missing from NSE's history server. With many
    missing, the average and the 6-month change are not trustworthy.
    """
    window_start = bench.days[max(0, j - SMA_DAYS + 1)]
    present = i - bisect.bisect_left(series.days, window_start) + 1
    return present >= SMA_DAYS * MIN_PRESENT


def exit_reason(series: Series, i: int, peak: float) -> str | None:
    """'trailing' or 'trend' if the rule says to sell after the close of session `i`."""
    close = series.close[i]
    if close <= peak * (1 - TRAIL):
        return "trailing"
    sma = series.sma[i]
    if sma is not None and close < sma:
        return "trend"
    return None


# ---------- following the rule, session by session ----------


@dataclass
class Holding:
    symbol: str
    quantity: int
    bought_on: date
    price: float  # buying price per share
    cost: float  # rupees paid, with charges
    peak: float  # highest price since buying
    last: float  # latest close

    @property
    def value(self) -> float:
        return self.quantity * self.last

    @property
    def pnl(self) -> float:
        return self.value - self.cost

    @property
    def pnl_pct(self) -> float:
        return self.pnl / self.cost * 100 if self.cost > 0 else 0.0


@dataclass(frozen=True)
class Trade:
    """A share that was bought and sold again."""

    symbol: str
    quantity: int
    bought_on: date
    buy_price: float
    sold_on: date
    sell_price: float
    cost: float  # rupees paid, with charges
    proceeds: float  # rupees received, after charges
    reason: str  # 'trailing' or 'trend'

    @property
    def pnl(self) -> float:
        return self.proceeds - self.cost

    @property
    def pnl_pct(self) -> float:
        return self.pnl / self.cost * 100 if self.cost > 0 else 0.0


@dataclass
class Session:
    """What happened in one session."""

    day: date
    value: float = 0.0  # cash and shares at the close
    bench_value: float = 0.0  # the same money in NIFTY 50
    bought: list[Holding] = field(default_factory=list)
    sold: list[Trade] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)  # on the list, but the money was not enough
    sell_signals: list[tuple[str, str]] = field(default_factory=list)  # (symbol, reason), sold next session
    picks: list[Pick] | None = None  # the week's list, after the last session of a week
    planned: list[str] = field(default_factory=list)  # to buy at the next session


@dataclass
class Result:
    capital: float
    start: date
    sessions: list[Session] = field(default_factory=list)
    holdings: dict[str, Holding] = field(default_factory=dict)
    trades: list[Trade] = field(default_factory=list)
    cash: float = 0.0
    charges: float = 0.0
    first_trade: date | None = None
    to_sell: dict[str, str] = field(default_factory=dict)  # sold at the next session
    to_buy: list[str] = field(default_factory=list)  # bought at the next session

    @property
    def end(self) -> date:
        return self.sessions[-1].day if self.sessions else self.start

    @property
    def value(self) -> float:
        return self.sessions[-1].value if self.sessions else self.capital

    @property
    def bench_value(self) -> float:
        return self.sessions[-1].bench_value if self.sessions else self.capital


def simulate(market: Market, start: date, capital: float) -> Result:
    """Follow the rule from the session `start` (or the first one after it) with `capital` rupees."""
    bench = market.bench
    days = market.days[bisect.bisect_left(market.days, start) :]
    result = Result(capital=capital, start=days[0] if days else start, cash=capital)
    holdings = result.holdings
    to_sell = result.to_sell
    to_buy: list[str] = []
    bench_base: float | None = None  # NIFTY 50 at the first trade
    for day in days:
        j = bench.at[day]
        session = Session(day=day)

        # 1. Yesterday's decisions, at today's opening price. Sales first, to free money.
        for symbol in list(to_sell):
            series = market.stocks[symbol]
            i = series.at.get(day)
            if i is None:
                continue  # no trading in this share today: sell at the next session
            holding = holdings.pop(symbol)
            price = series.open[i]
            value = holding.quantity * price
            fee = charges("sell", value)
            result.cash += value - fee
            result.charges += fee
            trade = Trade(
                symbol=symbol,
                quantity=holding.quantity,
                bought_on=holding.bought_on,
                buy_price=holding.price,
                sold_on=day,
                sell_price=price,
                cost=holding.cost,
                proceeds=value - fee,
                reason=to_sell.pop(symbol),
            )
            result.trades.append(trade)
            session.sold.append(trade)
        if to_buy:
            ready = [s for s in to_buy if day in market.stocks[s].at]
            worth = result.cash + sum(_open_value(market, h, day) for h in holdings.values())
            target = worth / SLOTS
            for n, symbol in enumerate(ready):
                series = market.stocks[symbol]
                price = series.open[series.at[day]]
                budget = min(target, result.cash / (len(ready) - n))
                quantity = math.floor(budget / price) if price > 0 else 0
                while quantity > 0 and quantity * price + charges("buy", quantity * price) > result.cash:
                    quantity -= 1
                if quantity <= 0:
                    session.skipped.append(symbol)
                    continue
                value = quantity * price
                fee = charges("buy", value)
                result.cash -= value + fee
                result.charges += fee
                holding = Holding(symbol, quantity, day, price, value + fee, peak=price, last=price)
                holdings[symbol] = holding
                session.bought.append(replace(holding))
                if bench_base is None:
                    # The close before, not today's open: NIFTYBEES sometimes opens at an
                    # odd price, such as Rs 223 after a Rs 197 close in Jan 2022.
                    bench_base = bench.close[j - 1] if j > 0 else bench.close[j]
                    result.first_trade = day
            to_buy = []

        # 2. Value at the close.
        for symbol, holding in holdings.items():
            series = market.stocks[symbol]
            i = series.at.get(day)
            if i is not None:
                holding.last = series.close[i]
                holding.peak = max(holding.peak, holding.last)
        session.value = result.cash + sum(h.value for h in holdings.values())
        session.bench_value = capital * bench.close[j] / bench_base if bench_base else capital

        # 3. Sell decisions at the close, carried out at the next session.
        for symbol, holding in holdings.items():
            series = market.stocks[symbol]
            i = series.at.get(day)
            if symbol in to_sell or i is None:
                continue
            reason = exit_reason(series, i, holding.peak)
            if reason:
                to_sell[symbol] = reason
                session.sell_signals.append((symbol, reason))

        # 4. After the last session of a week: the list, and what to buy from it.
        if market.is_week_end(day):
            session.picks = market.picks(day)
            free = SLOTS - (len(holdings) - len(to_sell))
            to_buy = [p.symbol for p in session.picks if p.symbol not in holdings][: max(free, 0)]
            session.planned = list(to_buy)
        result.sessions.append(session)
    result.to_buy = to_buy
    return result


def _open_value(market: Market, holding: Holding, day: date) -> float:
    series = market.stocks[holding.symbol]
    i = series.at.get(day)
    return holding.quantity * (series.open[i] if i is not None else holding.last)


# ---------- results ----------


@dataclass(frozen=True)
class YearResult:
    year: int
    first: date
    last: date
    rule: float  # change over the year, as a fraction
    bench: float


@dataclass(frozen=True)
class Summary:
    capital: float
    start: date
    end: date
    value: float
    bench_value: float
    yearly_rate: float | None  # average change per year, as a fraction; None for less than a year
    bench_yearly_rate: float | None
    max_drop: float  # the biggest fall from a high, as a fraction
    bench_max_drop: float
    trades: int
    wins: int
    average_days: float | None  # calendar days a share was held
    charges: float
    years: tuple[YearResult, ...]

    @property
    def total(self) -> float:
        return self.value / self.capital - 1

    @property
    def bench_total(self) -> float:
        return self.bench_value / self.capital - 1


def summarize(result: Result) -> Summary:
    values = [s.value for s in result.sessions] or [result.capital]
    bench = [s.bench_value for s in result.sessions] or [result.capital]
    span = (result.end - result.start).days / 365.25
    trades = result.trades
    held = [(t.sold_on - t.bought_on).days for t in trades]
    return Summary(
        capital=result.capital,
        start=result.start,
        end=result.end,
        value=values[-1],
        bench_value=bench[-1],
        yearly_rate=_yearly_rate(values[-1] / result.capital, span),
        bench_yearly_rate=_yearly_rate(bench[-1] / result.capital, span),
        max_drop=max_drop(values),
        bench_max_drop=max_drop(bench),
        trades=len(trades),
        wins=sum(1 for t in trades if t.pnl > 0),
        average_days=sum(held) / len(held) if held else None,
        charges=result.charges,
        years=tuple(_years(result)),
    )


def max_drop(values: list[float]) -> float:
    """The biggest fall from a high to a later low, as a fraction."""
    peak, worst = 0.0, 0.0
    for value in values:
        peak = max(peak, value)
        if peak > 0:
            worst = max(worst, (peak - value) / peak)
    return worst


def _yearly_rate(growth: float, years: float) -> float | None:
    if years < 1 or growth <= 0:
        return None
    return growth ** (1 / years) - 1


def _years(result: Result) -> list[YearResult]:
    rows = []
    value, bench = result.capital, result.capital
    for year, group in groupby(result.sessions, key=lambda s: s.day.year):
        sessions = list(group)
        last = sessions[-1]
        rows.append(
            YearResult(
                year=year,
                first=sessions[0].day,
                last=last.day,
                rule=last.value / value - 1,
                bench=last.bench_value / bench - 1,
            )
        )
        value, bench = last.value, last.bench_value
    return rows


def build_market(
    candles: dict[str, list[Candle]],
    actions: dict[str, list[Action]],
    bench: list[Candle],
    members: dict[str, str],
    next_session: Callable[[date], date],
) -> Market:
    stocks = {
        symbol: Series.build(symbol, rows, adjustment_factors(rows, actions.get(symbol, [])))
        for symbol, rows in candles.items()
        if rows
    }
    bench_series = Series.build(BENCHMARK, bench, adjustment_factors(bench, actions.get(BENCHMARK, [])))
    return Market(stocks, bench_series, dict(members), next_session)
