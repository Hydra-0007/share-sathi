"""NSE trading hours, holidays and the current market status. All times are IST."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path

# India has no daylight saving time, so a fixed UTC+5:30 offset is exact.
# It also avoids the extra tzdata package that zoneinfo needs on Windows.
IST = timezone(timedelta(hours=5, minutes=30), "IST")

PRE_OPEN_START = time(9, 0)
MARKET_OPEN = time(9, 15)
MARKET_CLOSE = time(15, 30)
# NSE keeps publishing prices until the closing session ends at 16:00.
COLLECT_END = time(16, 5)


def now_ist() -> datetime:
    return datetime.now(IST)


@dataclass(frozen=True)
class MarketStatus:
    phase: str  # "pre_open", "open" or "closed"
    # Why: "open", "pre_open", "before_open", "after_close", "weekend" or "holiday"
    kind: str
    trading_day: bool  # whether today is a trading day
    next_event: str  # "open" or "close"
    next_event_at: datetime
    holiday: str | None = None  # name of today's holiday
    warning: str | None = None


class MarketCalendar:
    """Knows which days NSE is open, using the list in holidays.json."""

    def __init__(self, holidays: dict[date, str], years: set[int]) -> None:
        self._holidays = holidays
        self._years = years

    @classmethod
    def from_file(cls, path: Path) -> MarketCalendar:
        raw = json.loads(path.read_text(encoding="utf-8"))
        holidays: dict[date, str] = {}
        years: set[int] = set()
        for key, entries in raw.items():
            if not key.isdigit():
                continue  # notes such as "_source"
            year = int(key)
            years.add(year)
            for entry in entries:
                day = date.fromisoformat(entry["date"])
                if day.year != year:
                    raise ValueError(f"{path.name}: {day} is listed under {year}")
                holidays[day] = entry["name"]
        return cls(holidays, years)

    def is_trading_day(self, day: date) -> bool:
        return day.weekday() < 5 and day not in self._holidays

    def next_trading_day(self, day: date) -> date:
        """The first trading day after `day`."""
        for offset in range(1, 32):
            candidate = day + timedelta(days=offset)
            if self.is_trading_day(candidate):
                return candidate
        raise ValueError("No trading day in the next month. Check holidays.json.")

    def previous_trading_day(self, day: date) -> date:
        """The last trading day before `day`."""
        for offset in range(1, 32):
            candidate = day - timedelta(days=offset)
            if self.is_trading_day(candidate):
                return candidate
        raise ValueError("No trading day in the past month. Check holidays.json.")

    def status(self, now: datetime) -> MarketStatus:
        now = now.astimezone(IST)
        today, clock = now.date(), now.time()
        trading_day = self.is_trading_day(today)

        holiday = self._holidays.get(today)
        if trading_day and MARKET_OPEN <= clock < MARKET_CLOSE:
            phase = kind = "open"
            next_event, next_at = "close", _at(today, MARKET_CLOSE)
        elif trading_day and clock < MARKET_OPEN:
            if clock >= PRE_OPEN_START:
                phase = kind = "pre_open"
            else:
                phase, kind = "closed", "before_open"
            next_event, next_at = "open", _at(today, MARKET_OPEN)
        else:
            phase = "closed"
            if trading_day:
                kind = "after_close"
            elif holiday:
                kind = "holiday"
            else:
                kind = "weekend"
            next_event, next_at = "open", _at(self.next_trading_day(today), MARKET_OPEN)

        warning = None
        missing = sorted({today.year, next_at.year} - self._years)
        if missing:
            years = " aur ".join(str(year) for year in missing)
            warning = (
                f"holidays.json me {years} ki NSE holiday list nahi hai, isliye har "
                "weekday ko trading day maana ja raha hai. NSE ki list aate hi file me jod do."
            )
        return MarketStatus(phase, kind, trading_day, next_event, next_at, holiday, warning)

    def in_collect_window(self, now: datetime) -> bool:
        """True while NSE publishes new prices: 9:00 to 16:05 on trading days."""
        now = now.astimezone(IST)
        return self.is_trading_day(now.date()) and PRE_OPEN_START <= now.time() < COLLECT_END

    def last_collect_end(self, now: datetime) -> datetime:
        """When the latest finished collect window ended (16:05 on a trading day)."""
        now = now.astimezone(IST)
        today = now.date()
        if self.is_trading_day(today) and now.time() >= COLLECT_END:
            return _at(today, COLLECT_END)
        return _at(self.previous_trading_day(today), COLLECT_END)

    def next_collect_start(self, now: datetime) -> datetime:
        now = now.astimezone(IST)
        today = now.date()
        if self.is_trading_day(today) and now.time() < PRE_OPEN_START:
            return _at(today, PRE_OPEN_START)
        return _at(self.next_trading_day(today), PRE_OPEN_START)


def _at(day: date, clock: time) -> datetime:
    return datetime.combine(day, clock, tzinfo=IST)
