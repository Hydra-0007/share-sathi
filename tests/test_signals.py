"""Where one share stands against the rule, on made-up prices."""

from __future__ import annotations

from datetime import date, timedelta

from sharesathi.signals import status
from sharesathi.strategy import BENCHMARK, Candle, Market, build_market

START = date(2025, 1, 6)  # a Monday


def sessions(count: int) -> list[date]:
    days, day = [], START
    while len(days) < count:
        if day.weekday() < 5:
            days.append(day)
        day += timedelta(days=1)
    return days


def candles(closes: list[float], days: list[date]) -> list[Candle]:
    return [Candle(d, c, c, c, c, 1000.0) for d, c in zip(days[-len(closes) :], closes, strict=True)]


def market(**shares: list[float]) -> Market:
    """NIFTY 50 rises 0.04% a day for 300 sessions. Each share is a list of closes, the newest last."""
    days = sessions(300)
    bench = candles([100 * 1.0004**n for n in range(300)], days)
    stocks = {symbol: candles(closes, days) for symbol, closes in shares.items()}
    members = {symbol: "Sector" for symbol in shares if symbol != "OUTSIDER"}
    return build_market(stocks, {}, bench, members, lambda d: d + timedelta(days=1))


def rising(rate: float, count: int = 300) -> list[float]:
    return [100 * (1 + rate) ** n for n in range(count)]


def test_a_share_that_passes_the_buy_rule():
    st = status(market(FAST=rising(0.003)), "FAST")

    assert st is not None
    assert st.enough and st.above_sma and st.ahead and st.near_high
    assert st.buy_ok and st.member
    assert st.sell is None and st.peak is None  # not held


def test_a_falling_share_fails_and_is_a_sell_if_you_hold_it():
    closes = rising(0.002, 250) + [rising(0.002, 250)[-1] * 0.99**n for n in range(1, 51)]
    st = status(market(FALL=closes), "FALL", since=sessions(300)[100])

    assert st is not None
    assert not st.buy_ok
    assert not st.near_high  # 40% below its 6-month high
    assert st.sell == "trailing"  # 15% below the highest close since it came into the record
    assert st.peak == max(closes[100:])


def test_the_fall_counts_from_when_the_share_came_into_the_record():
    closes = rising(0.003, 200) + [rising(0.003, 200)[-1] * 0.995**n for n in range(1, 101)]
    days = sessions(300)

    early = status(market(DIP=closes), "DIP", since=days[150])
    late = status(market(DIP=closes), "DIP", since=days[295])

    assert early is not None and late is not None
    assert early.sell is not None  # about 40% below the top it saw
    assert late.peak == max(closes[295:])
    assert late.close > late.peak * 0.85  # only the last few days count: not 15% down yet


def test_below_the_200_day_average_is_a_trend_sell():
    closes = [100.0] * 280 + [95.0] * 20  # 5% down: below the average, but not 15% below any top
    st = status(market(FLAT=closes), "FLAT", since=sessions(300)[0])

    assert st is not None
    assert st.sell == "trend"
    assert not st.above_sma


def test_a_young_share_has_too_little_history():
    st = status(market(NEW=rising(0.003, 150)), "NEW")

    assert st is not None
    assert st.sma is None and not st.enough
    assert not st.buy_ok


def test_outside_nifty_100_and_unknown_shares():
    m = market(OUTSIDER=rising(0.003))

    outsider = status(m, "OUTSIDER")
    assert outsider is not None and outsider.buy_ok and not outsider.member
    assert status(m, "NOPE") is None
    bench = status(m, BENCHMARK)
    assert bench is not None and not bench.ahead  # NIFTY 50 is not ahead of itself
