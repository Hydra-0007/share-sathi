"""The weekly buy list, the rule's test on past data, and paper trading.

Every evening, once NSE's end-of-day data is out, this job adds the day to the
price history and runs the rule's test again. After the last session of a
week it sends the week's buy list. With paper trading on, it follows the list
with pretend money and sends what it bought and sold. It never places orders.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from datetime import date, datetime, time, timedelta
from itertools import pairwise
from typing import Any

import httpx

from . import ai, history, messages, signals, strategy
from .ai import LocalModel
from .config import Settings
from .market_hours import MarketCalendar, now_ist
from .nse_client import McpClient, NseBlocked, NseError
from .portfolio import Position
from .store import Store
from .strategy import BENCHMARK, PAPER_WEEKS, Market, Summary
from .telegram_api import TelegramTokenError

log = logging.getLogger(__name__)

DATA_FROM = time(17, 0)  # NSE's end-of-day files usually come out in the evening
CHECK_EVERY = 30 * 60  # seconds between checks
HISTORY_DAYS = round(365.25 * 5)  # NSE's history server keeps about 5 years
LISTS_MAX_AGE = timedelta(days=7)  # NIFTY 100 members and symbol changes
ACTIONS_MAX_AGE = timedelta(days=7)
BIG_GAP = 0.25  # an opening this far from the last close may be a bonus issue or split
CONCURRENCY = 4
TEST_CAPITAL = 50_000.0
MIN_COVERAGE = 0.9  # share of NIFTY 100 members with prices before a list is sent
MIN_PAPER_CAPITAL = 5_000.0
MAX_PAPER_CAPITAL = 10_00_00_000.0  # Rs 10 crore

Send = Callable[[str], Awaitable[bool]]
Positions = Callable[[], list[Position]]


class NotReady(Exception):
    """The price history has not been downloaded yet."""


class Research:
    def __init__(
        self,
        settings: Settings,
        calendar: MarketCalendar,
        client: McpClient,
        http: httpx.AsyncClient,
        store: Store,
    ) -> None:
        self._settings = settings
        self._calendar = calendar
        self._client = client
        self._http = http
        self._store = store
        self.send: Send | None = None
        self.ai: LocalModel | None = None  # writes the evening summary of your shares
        self.positions: Positions | None = None  # your shares with their latest prices
        self.market: Market | None = None
        self.test: Summary | None = None
        self.test_capital = TEST_CAPITAL
        # symbol -> NIFTY 50's last day when the symbol was last asked for, so a
        # share without new data (suspended, say) is asked once per day, not every check
        self._asked_for: dict[str, date] = {}
        self._actions_due: set[str] = set()  # shares whose corporate actions to check now
        # The newest session whose end-of-day data is all in and whose messages were
        # worked out. Until it is today, the app keeps the computer awake in the evening.
        self.up_to_date: date | None = None

    async def run(self) -> None:
        while True:
            try:
                await self.refresh(now_ist())
            except TelegramTokenError:
                raise
            except Exception:
                log.exception("Unexpected error while updating the buy list")
            await asyncio.sleep(CHECK_EVERY)

    async def refresh(self, now: datetime) -> None:
        members = await self._members(now)
        renames = await self._renames(now)
        if not members:
            return
        expected = self.expected_day(now)
        changed, complete = await self._update(members, renames, expected, now)
        if changed or self.market is None:
            await self._rebuild(members)
        if self.market is not None:
            await self._publish(now)
            await self._rule_signals()
            if complete:
                await self._ai_summary(expected, now)
                self.up_to_date = expected

    def expected_day(self, now: datetime) -> date:
        """The newest session whose end-of-day data should be out by `now`."""
        today = now.date()
        if self._calendar.is_trading_day(today) and now.time() >= DATA_FROM:
            return today
        return self._calendar.previous_trading_day(today)

    # ---------- NSE's lists ----------

    async def _members(self, now: datetime) -> dict[str, str] | None:
        saved = self._store.load_snapshot("index_members")
        if saved and now - saved[1] < LISTS_MAX_AGE:
            return dict(saved[0])
        try:
            members = await history.index_members(self._http, self._settings.index_members_url)
        except NseError as exc:
            log.warning("NIFTY 100 list: %s", exc)
            return dict(saved[0]) if saved else None
        self._store.save_snapshot("index_members", members, now)
        return members

    async def _renames(self, now: datetime) -> history.Renames:
        saved = self._store.load_snapshot("symbol_changes")
        if saved and now - saved[1] < LISTS_MAX_AGE:
            return history.renames_from_json(saved[0])
        try:
            renames = await history.symbol_changes(self._http, self._settings.symbol_changes_url)
        except NseError as exc:
            log.warning("NSE symbol changes: %s", exc)
            return history.renames_from_json(saved[0]) if saved else {}
        self._store.save_snapshot("symbol_changes", history.renames_to_json(renames), now)
        return renames

    # ---------- price history ----------

    async def _update(
        self, members: dict[str, str], renames: history.Renames, expected: date, now: datetime
    ) -> tuple[bool, bool]:
        """Download what is missing.

        Returns whether anything new was saved, and whether every share now has the
        `expected` session's data (or NSE has none for it).
        """
        ranges = await asyncio.to_thread(self._store.candle_ranges)
        start = expected - timedelta(days=HISTORY_DAYS)
        changed = False
        bench_last = ranges[BENCHMARK][1] if BENCHMARK in ranges else None
        if bench_last is None or bench_last < expected:
            since = bench_last + timedelta(days=1) if bench_last else start
            try:
                candles = await history.stock_candles(self._client, BENCHMARK, since, renames)
            except NseError as exc:
                log.warning("%s history: %s", BENCHMARK, exc)
                return False, False
            if candles:
                await asyncio.to_thread(self._store.save_candles, BENCHMARK, candles)
                bench_last, changed = candles[-1].day, True
        if bench_last is None:
            return changed, False

        core = set(members) | self._held_in_paper()
        # Your shares and your watchlist too, for their sell signals and /check.
        yours = {h["symbol"] for h in self._store.holdings()} | set(self._store.watchlist())
        needed = (core | yours) - {BENCHMARK}
        todo = [
            s
            for s in sorted(needed)
            if (s not in ranges or ranges[s][1] < bench_last) and self._asked_for.get(s) != bench_last
        ]
        if todo:
            first_time = sum(1 for s in todo if s not in ranges)
            if first_time:
                log.info("Downloading %d years of prices for %d shares", HISTORY_DAYS // 365, first_time)
            changed |= await self._download(todo, ranges, renames, start, bench_last)
        changed |= await self._update_actions(sorted(needed | {BENCHMARK}), renames, start, now)
        # A share that could not be downloaded (NSE's firewall, an error) is asked again later.
        # Your own shares do not hold up the rest: NSE may not know one of them at all.
        complete = bench_last >= expected and all(
            self._asked_for.get(s) == bench_last for s in todo if s in core
        )
        return changed, complete

    async def _download(
        self,
        symbols: list[str],
        ranges: dict[str, tuple[date, date]],
        renames: history.Renames,
        start: date,
        bench_last: date,
    ) -> bool:
        limit = asyncio.Semaphore(CONCURRENCY)
        saved: list[str] = []
        failed: list[str] = []
        blocked = False

        async def one(symbol: str) -> None:
            nonlocal blocked
            last = ranges[symbol][1] if symbol in ranges else None
            since = last + timedelta(days=1) if last else start
            async with limit:
                if blocked:
                    return  # the rest waits for the next check
                try:
                    candles = await history.stock_candles(self._client, symbol, since, renames)
                except NseBlocked:
                    blocked = True
                    return
                except NseError as exc:
                    failed.append(f"{symbol} ({exc})")
                    return
            self._asked_for[symbol] = bench_last
            if candles:
                await asyncio.to_thread(self._store.save_candles, symbol, candles)
                saved.append(symbol)
                if last and _has_big_gap(candles):
                    self._actions_due.add(symbol)  # maybe a bonus issue or split: check now

        await asyncio.gather(*(one(s) for s in symbols))
        if blocked:
            log.warning(
                "NSE's firewall stopped the price history download; %d shares wait for the next check",
                len(symbols) - len(saved),
            )
        if failed:
            log.warning("No price history for %d shares, trying again later: %s", len(failed), "; ".join(failed[:3]))
        return bool(saved)

    async def _update_actions(
        self, symbols: list[str], renames: history.Renames, start: date, now: datetime
    ) -> bool:
        """Corporate actions: for new shares, once a week for all, and after a big price gap."""
        checked = self._store.load_snapshot("actions_checked")
        when: dict[str, str] = dict(checked[0]) if checked else {}
        due = self._actions_due
        todo = [
            s
            for s in symbols
            if s in due or s not in when or now - datetime.fromisoformat(when[s]) > ACTIONS_MAX_AGE
        ]
        if not todo:
            return False
        limit = asyncio.Semaphore(CONCURRENCY)
        changed = False

        blocked = False

        async def one(symbol: str) -> None:
            nonlocal changed, blocked
            found: list[strategy.Action] = []
            async with limit:
                if blocked:
                    return
                try:
                    for name in [symbol] + [old for old, _ in renames.get(symbol, [])]:
                        found += await history.corporate_actions(self._client, name, start, now.date())
                except NseBlocked:
                    blocked = True
                    return
                except NseError as exc:
                    log.warning("Corporate actions of %s: %s", symbol, exc)
                    return
            await asyncio.to_thread(self._store.replace_actions, symbol, found)
            when[symbol] = now.isoformat()
            due.discard(symbol)
            changed = True

        await asyncio.gather(*(one(s) for s in todo))
        self._store.save_snapshot("actions_checked", when, now)
        return changed

    def _held_in_paper(self) -> set[str]:
        """Shares the paper portfolio holds, so their prices stay fresh even after leaving NIFTY 100."""
        run = self._store.active_paper_run()
        if run is None or self.market is None:
            return set()
        result = strategy.simulate(self.market, run["start_day"], run["capital"])
        return set(result.holdings)

    async def _rebuild(self, members: dict[str, str]) -> None:
        run = self._store.active_paper_run()
        capital = run["capital"] if run else TEST_CAPITAL

        def build() -> tuple[Market, Summary | None]:
            candles = self._store.load_candles()
            bench = candles.pop(BENCHMARK, [])
            market = strategy.build_market(
                candles, self._store.load_actions(), bench, members, self._calendar.next_trading_day
            )
            return market, _test(market, capital)

        if not await asyncio.to_thread(self._store.candle_ranges):
            return
        self.market, self.test = await asyncio.to_thread(build)
        self.test_capital = capital
        if self.test:
            log.info(
                "Rule test %s to %s: %.1f%% a year, NIFTY 50 %.1f%%",
                self.test.start,
                self.test.end,
                (self.test.yearly_rate or 0) * 100,
                (self.test.bench_yearly_rate or 0) * 100,
            )

    # ---------- messages ----------

    async def _publish(self, now: datetime) -> None:
        market = self.market
        assert market is not None
        week_end = market.last_week_end()
        if week_end and market.coverage(week_end) >= MIN_COVERAGE:
            picks = market.picks(week_end)
            self._store.save_weekly_list(week_end, [_pick_json(p) for p in picks], now)
        latest = self._store.latest_weekly_list()
        # On a Friday evening before Friday's data is out, last week's list would be
        # out of date in an hour or two, so it is not sent. /picks still shows it.
        due = self._week_end_due(self.expected_day(now))
        fresh = latest is not None and latest["day"] >= due
        if latest and fresh and not latest["sent"] and await self._send(self.list_text(latest)):
            self._store.mark_weekly_list_sent(latest["day"])
        await self._paper_news()

    async def _paper_news(self) -> None:
        run = self._store.active_paper_run()
        if run is None or self.market is None:
            return
        result = strategy.simulate(self.market, run["start_day"], run["capital"])
        new = [s for s in result.sessions if s.day > run["notified_day"]]
        if new:
            if any(s.picks is not None for s in new):
                text: str | None = messages.paper_status(
                    run["start_day"], result, self.test, since=run["notified_day"]
                )
            else:
                text = messages.paper_activity(new)
            if text is None or await self._send(text):
                self._store.set_paper_notified(run["id"], new[-1].day)
        report_due = not run["report_sent"] and (result.end - run["start_day"]).days >= PAPER_WEEKS * 7
        if report_due and await self._send(messages.paper_final(run["start_day"], result, self.test)):
            self._store.set_paper_report_sent(run["id"])

    async def _send(self, text: str) -> bool:
        if self.send is None:
            return False
        return bool(await self.send(text))

    # ---------- the rule on your shares and your watchlist ----------

    async def _rule_signals(self) -> None:
        """Tell once about each new sell signal on your shares and each watchlist change.

        Only shares with a price on the newest session count, so nothing is told
        from old prices. What was told is remembered, and saved only after the
        message went out.
        """
        market = self.market
        assert market is not None
        newest = market.days[-1]
        sells: list[signals.Status] = []
        changes: list[signals.Status] = []
        remember: dict[str, str] = {}
        for holding in self._store.holdings():
            status = signals.status(market, holding["symbol"], holding["since"])
            if status is None or status.day != newest:
                continue
            key = f"rule:holding:{holding['symbol']}"
            state = f"{holding['since'].isoformat()}:{status.sell or 'ok'}"  # a new holding starts afresh
            if self._store.get_meta(key) != state:
                remember[key] = state
                if status.sell:
                    sells.append(status)
        for symbol in self._store.watchlist():
            status = signals.status(market, symbol)
            if status is None or status.day != newest:
                continue
            key = f"rule:watchlist:{symbol}"
            state = "buy" if status.buy_ok else "no"
            before = self._store.get_meta(key)
            if before != state:
                remember[key] = state
                if before is not None:  # a share just added is not news
                    changes.append(status)
        if sells or changes:
            if not await self._send(messages.rule_signals(newest, sells, changes, self.test)):
                return
        for key, state in remember.items():
            self._store.set_meta(key, state)

    async def _ai_summary(self, day: date, now: datetime) -> None:
        """Once on a trading evening, after the day's data: your AI model sums up your shares."""
        if self.ai is None or self.positions is None or self.market is None or day != now.date():
            return
        if self._store.get_mark(day, "ai_summary"):
            return
        rows = self.positions()
        if not rows or await self.ai.find_model() is None:
            return
        self._store.set_mark(day, "ai_summary", "tried")  # one try an evening, even if the model fails
        since = {h["symbol"]: h["since"] for h in self._store.holdings()}
        statuses = {}
        for row in rows:
            status = signals.status(self.market, row.symbol, since.get(row.symbol))
            if status is not None and status.day == day:
                statuses[row.symbol] = status
        closes = self.market.bench.close
        bench_change = closes[-1] / closes[-2] - 1 if len(closes) > 1 and self.market.days[-1] == day else None
        facts = ai.portfolio_facts(day, rows, statuses, bench_change, self.test)
        text = await self.ai.write(ai.SUMMARY_TASK, facts)
        if text:
            await self._send(messages.ai_summary(day, self.ai.model, text))

    # ---------- /check ----------

    def needs_download(self, symbol: str) -> bool:
        """Whether /check has to fetch this share's history first, which takes a while."""
        return self.market is not None and symbol != BENCHMARK and symbol not in self.market.stocks

    async def check(self, symbol: str, since: date | None) -> signals.Status | None:
        """Where a share stands against the rule, at its latest close. Fetches its prices if needed."""
        market = self.market
        if market is None:
            raise NotReady()
        newest = market.days[-1]
        series = market.stocks.get(symbol)
        stale = series is None or series.days[-1] < newest
        if symbol != BENCHMARK and stale and self._asked_for.get(symbol) != newest:
            await self._fetch(market, symbol, newest)
        return signals.status(market, symbol, since)

    async def _fetch(self, market: Market, symbol: str, newest: date) -> None:
        """Download one share's missing prices and corporate actions, then rebuild just its prices."""
        saved = self._store.load_snapshot("symbol_changes")
        renames = history.renames_from_json(saved[0]) if saved else {}
        rows = (await asyncio.to_thread(self._store.load_candles, symbol)).get(symbol, [])
        start = newest - timedelta(days=HISTORY_DAYS)
        since = rows[-1].day + timedelta(days=1) if rows else start
        try:
            candles = await history.stock_candles(self._client, symbol, since, renames)
        except NseError as exc:
            log.warning("Prices of %s for /check: %s", symbol, exc)
            return
        self._asked_for[symbol] = newest
        if candles:
            await asyncio.to_thread(self._store.save_candles, symbol, candles)
        try:
            found: list[strategy.Action] = []
            for name in [symbol] + [old for old, _ in renames.get(symbol, [])]:
                found += await history.corporate_actions(self._client, name, start, newest)
            await asyncio.to_thread(self._store.replace_actions, symbol, found)
        except NseError as exc:
            log.warning("Corporate actions of %s for /check: %s", symbol, exc)  # the saved ones stay
        rows = (await asyncio.to_thread(self._store.load_candles, symbol)).get(symbol, [])
        actions = (await asyncio.to_thread(self._store.load_actions, symbol)).get(symbol, [])
        if rows:
            factors = strategy.adjustment_factors(rows, actions)
            market.stocks[symbol] = strategy.Series.build(symbol, rows, factors)

    def on_latest_list(self, symbol: str) -> bool:
        latest = self._store.latest_weekly_list()
        return bool(latest) and any(p.get("symbol") == symbol for p in latest["payload"])

    def _week_end_due(self, expected: date) -> date:
        """The last session of a week, on or before `expected`, per the market calendar."""
        day = expected
        for _ in range(40):
            if self._calendar.is_trading_day(day):
                following = self._calendar.next_trading_day(day)
                if following.isocalendar()[:2] != day.isocalendar()[:2]:
                    return day
            day -= timedelta(days=1)
        return expected

    # ---------- for the bot's commands ----------

    def _ready(self) -> Market:
        if self.market is None or self.test is None:
            raise NotReady()
        return self.market

    def list_text(self, saved: dict[str, Any] | None = None) -> str:
        saved = saved or self._store.latest_weekly_list()
        if saved is None:
            return messages.LOADING
        return messages.weekly_list(saved["day"], saved["payload"], self.test)

    def rule_text(self) -> str:
        if self.test is None:
            return messages.LOADING
        return messages.rule_report(self.test)

    def paper_text(self) -> str:
        run = self._store.active_paper_run()
        if run is None:
            return messages.PAPER_NOT_RUNNING
        try:
            market = self._ready()
        except NotReady:
            return messages.LOADING
        result = strategy.simulate(market, run["start_day"], run["capital"])
        return messages.paper_status(run["start_day"], result, self.test)

    def start_paper(self, capital: float, now: datetime) -> str:
        run = self._store.active_paper_run()
        if run is not None:
            return messages.paper_already_running(run["start_day"])
        if not MIN_PAPER_CAPITAL <= capital <= MAX_PAPER_CAPITAL:
            return messages.PAPER_USAGE
        try:
            market = self._ready()
        except NotReady:
            return messages.LOADING
        start = market.days[-1]
        self._store.start_paper_run(start, capital, now)
        if capital != self.test_capital:  # charges weigh more on small amounts: test with this one
            self.test = _test(market, capital)
            self.test_capital = capital
        result = strategy.simulate(market, start, capital)
        return messages.paper_started(capital, result, self.test)

    def stop_paper(self, now: datetime) -> str:
        run = self._store.active_paper_run()
        if run is None:
            return messages.PAPER_NOT_RUNNING
        self._store.end_paper_run(run["id"], now)
        if self.market is None:
            return messages.paper_stopped(None, None)
        result = strategy.simulate(self.market, run["start_day"], run["capital"])
        return messages.paper_stopped(run["start_day"], result)


def _test(market: Market, capital: float) -> Summary | None:
    start = market.first_ready_day()
    if start is None:
        return None
    return strategy.summarize(strategy.simulate(market, start, capital))


def _has_big_gap(candles: list[strategy.Candle]) -> bool:
    return any(abs(b.open / a.close - 1) > BIG_GAP for a, b in pairwise(candles) if a.close > 0)


def _pick_json(pick: strategy.Pick) -> dict[str, Any]:
    return {
        "symbol": pick.symbol,
        "price": round(pick.price, 2),
        "change": round(pick.change, 4),
        "bench_change": round(pick.bench_change, 4),
        "above_sma": round(pick.above_sma, 4),
        "sector": pick.sector,
    }
