"""The buy list rule and the simulation, on made-up prices."""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, timedelta

import pytest

from sharesathi.strategy import (
    SLOTS,
    Action,
    Candle,
    Series,
    adjustment_factors,
    build_market,
    charges,
    max_drop,
    simulate,
    summarize,
)

FIRST = date(2025, 1, 6)  # a Monday


def sessions(n: int, first: date = FIRST, skip: frozenset[date] = frozenset()) -> list[date]:
    """`n` weekdays from `first`, leaving out the days in `skip` (holidays)."""
    days, day = [], first
    while len(days) < n:
        if day.weekday() < 5 and day not in skip:
            days.append(day)
        day += timedelta(days=1)
    return days


def candles(days: list[date], price: Callable[[float], float]) -> list[Candle]:
    """Closes from price(i); each open is price(i - 0.5), so opens and closes differ."""
    rows = []
    for i, day in enumerate(days):
        close, open_ = price(i), price(i - 0.5)
        rows.append(Candle(day, open_, max(open_, close), min(open_, close), close, 1000.0))
    return rows


def growth(rate: float) -> Callable[[float], float]:
    return lambda t: 100.0 * (1 + rate) ** t


def rise_then_fall(rate: float, top: int, fall: float) -> Callable[[float], float]:
    def price(t: float) -> float:
        if t <= top:
            return 100.0 * (1 + rate) ** t
        return 100.0 * (1 + rate) ** top * (1 - fall) ** (t - top)

    return price


def next_weekday(day: date) -> date:
    return day + timedelta(days=3 if day.weekday() == 4 else 1)


def market(prices: dict[str, Callable[[float], float]], n: int = 330, bench=None, days=None):
    days = days or sessions(n)
    stocks = {symbol: candles(days, price) for symbol, price in prices.items()}
    members = {symbol: "Sector" for symbol in prices}
    return build_market(stocks, {}, candles(days, bench or growth(0.0005)), members, next_weekday)


# ---------- charges ----------


def test_charges_follow_growws_delivery_prices():
    # Rs 10,000: brokerage Rs 10 (0.1%), STT Rs 10, stamp duty Rs 1.50, small fees, 18% GST
    assert charges("buy", 10_000) == pytest.approx(23.686, abs=0.01)
    # selling adds the Rs 20 DP charge and has no stamp duty
    assert charges("sell", 10_000) == pytest.approx(45.786, abs=0.01)
    assert charges("buy", 1_000) == pytest.approx(7.089, abs=0.01)  # brokerage is at least Rs 5
    assert charges("buy", 100_000) == pytest.approx(100 + 15 + 20 + 3.27 + 0.18 * 23.27, abs=0.01)  # at most Rs 20
    assert charges("sell", 50) == pytest.approx(5 + 0.05 + 0.18 * 5, abs=0.01)  # no DP charge under Rs 100


# ---------- adjusting prices ----------


def test_bonus_and_demerger_do_not_look_like_falls():
    days = sessions(10)
    raw = []
    for i, day in enumerate(days):
        price = 100.0 + i  # rises Rs 1 a day before any action
        if i >= 4:
            price /= 2  # 1:1 bonus on day 4: twice the shares at half the price
        if i >= 7:
            price *= 0.9  # demerger on day 7: a tenth of the value moves to a new company
        open_ = price if i != 7 else raw[-1].close * 0.9  # NSE sets the ex-date open
        raw.append(Candle(day, open_, price, price, price, 1.0))
    actions = [
        Action(days[4], "BONUS", "Bonus 1:1", 0.5),
        Action(days[7], "OTHER", "Demerger", 1.0),
        Action(days[2], "DIVIDEND", "Dividend - Rs 5 Per Share", 1.0),  # not adjusted
    ]

    factors = adjustment_factors(raw, actions)
    series = Series.build("X", raw, factors)

    assert factors == {days[4]: 0.5, days[7]: pytest.approx(0.9)}
    steps = [b / a for a, b in zip(series.close, series.close[1:], strict=False)]
    assert all(1.0 < step < 1.02 for step in steps)  # no falls left, only the daily rise
    assert series.close[-1] == raw[-1].close  # the latest prices stay as they are


def test_nse_factor_is_ignored_when_the_price_did_not_move():
    """TVSMOTOR, Aug 2025: a bonus of preference shares, factor 0.2, but the share price stayed put."""
    days = sessions(6)
    raw = [Candle(day, 3300.0, 3300.0, 3300.0, 3300.0, 1.0) for day in days]
    actions = [Action(days[3], "BONUS", "Scheme Of Arrangement - Bonus Ncrps 4:1", 0.2)]
    assert adjustment_factors(raw, actions) == {}


def test_two_actions_on_one_day_multiply():
    """BAJFINANCE, Jun 2025: a 4:1 bonus and a 1:2 split on the same day."""
    days = sessions(6)
    raw = [Candle(d, p, p, p, p, 1.0) for d, p in zip(days, [9000, 9000, 9000, 900, 900, 900], strict=True)]
    actions = [
        Action(days[3], "BONUS", "Bonus 4:1", 0.2),
        Action(days[3], "SPLIT", "Face Value Split (Sub-Division)", 0.5),
    ]
    assert adjustment_factors(raw, actions) == {days[3]: pytest.approx(0.1)}


# ---------- the buy list ----------


def test_a_share_with_many_missing_days_is_left_out():
    days = sessions(400)
    holes = {d for i, d in enumerate(days) if 150 <= i < 170}  # 20 sessions without a price
    stocks = {
        "FULL": candles(days, growth(0.003)),
        "HOLEY": [c for c in candles(days, growth(0.004)) if c.day not in holes],
    }
    m = build_market(stocks, {}, candles(days, growth(0.0005)), {"FULL": "", "HOLEY": ""}, next_weekday)

    assert [p.symbol for p in m.picks(days[330])] == ["FULL"]  # 20 of its last 200 sessions missing
    assert [p.symbol for p in m.picks(days[399])] == ["HOLEY", "FULL"]  # the gap is older than 200 now


def test_list_needs_an_uptrend_and_beating_nifty():
    m = market(
        {
            "FAST": growth(0.003),
            "GOOD": growth(0.002),
            "SLOW": growth(0.0003),  # rising, but less than NIFTY 50
            "FALLING": growth(-0.001),
        }
    )
    picks = m.picks(m.days[-1])

    assert [p.symbol for p in picks] == ["FAST", "GOOD"]
    fast = picks[0]
    assert fast.change > fast.bench_change > 0
    assert fast.above_sma > 0


def test_list_has_at_most_five_best_first():
    m = market({f"S{n}": growth(0.001 + n * 0.0003) for n in range(8)})
    assert [p.symbol for p in m.picks(m.days[-1])] == ["S7", "S6", "S5", "S4", "S3"]


def test_no_list_before_there_is_enough_history():
    m = market({"FAST": growth(0.003)})
    assert m.picks(m.days[150]) == []  # needs 200 sessions for the average
    assert m.first_ready_day() == m.days[199]


def test_week_ends_before_a_holiday_friday():
    holiday = date(2025, 1, 17)  # a Friday
    m = market({"FAST": growth(0.003)}, days=sessions(330, skip=frozenset({holiday})))
    assert m.is_week_end(date(2025, 1, 16))  # Thursday is the last session of that week
    assert not m.is_week_end(date(2025, 1, 15))
    assert m.is_week_end(date(2025, 1, 24))  # the next Friday


# ---------- simulation ----------


def test_buying_happens_at_the_next_opening_price():
    m = market({"FAST": growth(0.003), "GOOD": growth(0.002)})
    result = simulate(m, m.days[200], 50_000)

    first_list = next(s for s in result.sessions if s.planned)
    buying = result.sessions[result.sessions.index(first_list) + 1]
    assert first_list.planned == ["FAST", "GOOD"]
    assert [h.symbol for h in buying.bought] == ["FAST", "GOOD"]
    for holding in buying.bought:
        series = m.stocks[holding.symbol]
        assert holding.price == series.open[series.at[buying.day]]
        assert holding.quantity * holding.price <= 50_000 / SLOTS  # one slot each
    assert result.first_trade == buying.day
    # NIFTY 50 gets the same money, counted from the close before the first trade
    j = m.bench.at[buying.day]
    assert buying.bench_value == pytest.approx(50_000 * m.bench.close[j] / m.bench.close[j - 1])


def test_trailing_stop_sells_at_the_next_open():
    m = market({"PEAK": rise_then_fall(0.003, top=260, fall=0.01)}, bench=growth(0.0))
    result = simulate(m, m.days[200], 50_000)

    (trade,) = result.trades
    signal = next(s for s in result.sessions if s.sell_signals)
    assert signal.sell_signals == [("PEAK", "trailing")]
    assert trade.reason == "trailing"
    assert trade.sold_on == m.days[m.days.index(signal.day) + 1]
    series = m.stocks["PEAK"]
    assert trade.sell_price == series.open[series.at[trade.sold_on]]
    signal_close = series.close[series.at[signal.day]]
    assert signal_close <= 0.85 * max(series.close[: series.at[signal.day] + 1])
    assert trade.proceeds == pytest.approx(
        trade.quantity * trade.sell_price - charges("sell", trade.quantity * trade.sell_price)
    )


def test_close_below_the_200_day_average_sells():
    m = market({"DIP": rise_then_fall(0.0006, top=280, fall=0.01)}, bench=growth(0.0))
    result = simulate(m, m.days[200], 50_000)

    assert [t.reason for t in result.trades] == ["trend"]
    assert result.trades[0].pnl_pct < 0  # the fall cost a little, not 15%
    assert result.trades[0].pnl_pct > -10


def test_never_more_than_five_shares_and_never_negative_cash():
    m = market({f"S{n}": growth(0.001 + n * 0.0003) for n in range(8)})
    result = simulate(m, m.days[200], 50_000)

    held: set[str] = set()
    for session in result.sessions:
        held -= {t.symbol for t in session.sold}
        held |= {h.symbol for h in session.bought}
        assert len(held) <= SLOTS
    assert set(result.holdings) == {"S7", "S6", "S5", "S4", "S3"}
    assert result.cash >= 0
    spent = sum(h.cost for h in result.holdings.values())
    assert result.cash + spent == pytest.approx(50_000)  # nothing sold, so every rupee is accounted for


def test_summary_of_a_run():
    m = market({"FAST": growth(0.003)})
    result = simulate(m, m.days[200], 50_000)
    summary = summarize(result)

    assert summary.start == m.days[200]
    assert summary.value == pytest.approx(result.value)
    assert summary.trades == 0  # still holding
    assert summary.yearly_rate is None  # less than a year
    growth_by_year = 1.0
    for year in summary.years:
        growth_by_year *= 1 + year.rule
    assert growth_by_year == pytest.approx(summary.value / 50_000)
    assert [y.year for y in summary.years] == [2025, 2026]


def test_max_drop():
    assert max_drop([100, 120, 90, 130, 117]) == pytest.approx(0.25)
    assert max_drop([100, 110, 120]) == 0.0
