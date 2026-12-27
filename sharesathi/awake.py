"""Keeping the computer awake while the app still has work for the day.

Windows puts an unused computer to sleep after the time set in Power Options.
A computer that woke up by itself (autostart wakes it at 8:30 AM) goes back to
sleep after only about 2 minutes. So while the app has work left today, it asks
Windows not to sleep, the way a video player does (SetThreadExecutionState).
The screen can still turn off, and closing the lid or choosing Sleep still puts
the computer to sleep.

The work for the day:
- a trading day: from 8:30 AM until the closing report is out and NSE's
  end-of-day data for the buy list is in, but never after 9 PM
- a holiday on a weekday: only the short morning message
"""

from __future__ import annotations

import asyncio
import logging
import sys
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import date, datetime, time

from .market_hours import MarketCalendar, now_ist
from .notifier import CLOSING, MORNING
from .store import Store

log = logging.getLogger(__name__)

WAKE_AT = time(8, 30)  # autostart wakes the computer at this time, Monday to Friday
AWAKE_UNTIL = time(21, 0)  # never keep the computer awake after this
CHECK_EVERY = 30  # seconds: well inside the 2 minutes Windows waits after waking up by itself

ES_CONTINUOUS = 0x80000000
ES_SYSTEM_REQUIRED = 0x00000001

TellWindows = Callable[[bool], bool]


def has_work(now: datetime, calendar: MarketCalendar, store: Store, evening_done: date | None) -> bool:
    """True while the app still has work today, so the computer should stay awake.

    `evening_done` is the newest trading day whose end-of-day data is all in.
    """
    today, clock = now.date(), now.time()
    if today.weekday() >= 5 or not WAKE_AT <= clock < AWAKE_UNTIL:
        return False
    if not calendar.is_trading_day(today):  # a holiday: only the morning message
        return clock < MORNING[1] and not store.get_mark(today, "morning")
    # If NSE sends no prices after the close, there is no closing report to wait for.
    closing_done = clock >= CLOSING[1] or store.get_mark(today, "closing") is not None
    return not (closing_done and evening_done == today)


def tell_windows(stay_awake: bool) -> bool:
    """Ask Windows to keep the computer awake, or let it sleep again. False if that failed.

    The request belongs to the thread that makes it, so always call this from the same one.
    """
    if sys.platform != "win32":
        return True  # only the Windows app keeps the computer awake
    import ctypes

    set_state = ctypes.windll.kernel32.SetThreadExecutionState
    set_state.argtypes = [ctypes.c_uint32]
    set_state.restype = ctypes.c_uint32
    return set_state(ES_CONTINUOUS | (ES_SYSTEM_REQUIRED if stay_awake else 0)) != 0


@contextmanager
def kept_awake() -> Iterator[None]:
    """Keep the computer awake for a short job, such as the wake test."""
    tell_windows(True)
    try:
        yield
    finally:
        tell_windows(False)


class KeepAwake:
    """The app's background job: keep the computer awake while there is work, then let it sleep."""

    def __init__(
        self,
        store: Store,
        calendar: MarketCalendar,
        evening_done: Callable[[], date | None],
        tell: TellWindows = tell_windows,
    ) -> None:
        self._store = store
        self._calendar = calendar
        self._evening_done = evening_done
        self._tell = tell
        self.awake = False
        self._warned = False

    async def run(self) -> None:
        try:
            while True:
                try:
                    self.check(now_ist())
                except Exception:
                    log.exception("Error while deciding whether to keep the computer awake")
                await asyncio.sleep(CHECK_EVERY)
        finally:
            if self.awake:
                self._tell(False)
                self.awake = False

    def check(self, now: datetime) -> None:
        wanted = has_work(now, self._calendar, self._store, self._evening_done())
        if wanted == self.awake:
            return
        if not self._tell(wanted):
            if not self._warned:
                log.warning("Windows did not take the request to keep the computer awake")
                self._warned = True
            return
        self.awake = wanted
        if wanted:
            log.info("Keeping the computer awake while there is work for today")
        else:
            log.info("No more work for today: the computer may sleep again")
