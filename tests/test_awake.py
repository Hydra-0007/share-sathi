"""When the app keeps the computer awake, and that it lets it sleep again."""

from __future__ import annotations

import asyncio
from datetime import date

import pytest

from sharesathi import awake
from sharesathi.awake import KeepAwake, has_work

from .helpers import ist

TRADING_DAY = date(2026, 11, 25)  # a Wednesday
HOLIDAY = date(2026, 1, 26)  # Republic Day, a Monday


@pytest.mark.parametrize(
    ("moment", "expected"),
    [
        (ist(2026, 11, 25, 8, 29), False),  # autostart wakes the computer at 8:30
        (ist(2026, 11, 25, 8, 30), True),
        (ist(2026, 11, 25, 12, 0), True),
        (ist(2026, 11, 25, 18, 0), True),  # the closing report and NSE's day data are not in yet
        (ist(2026, 11, 25, 21, 0), False),  # never after 9 PM
        (ist(2026, 11, 28, 10, 0), False),  # Saturday
    ],
)
def test_trading_day(calendar, store, moment, expected):
    assert has_work(moment, calendar, store, evening_done=None) is expected


def test_evening_ends_when_the_closing_report_and_the_day_data_are_done(calendar, store):
    evening = ist(2026, 11, 25, 18, 0)
    assert has_work(evening, calendar, store, evening_done=TRADING_DAY)  # no closing report yet

    store.set_mark(TRADING_DAY, "closing", "sent")

    assert has_work(evening, calendar, store, evening_done=date(2026, 11, 23))  # only older data
    assert not has_work(evening, calendar, store, evening_done=TRADING_DAY)


def test_no_closing_report_to_wait_for_after_its_time(calendar, store):
    """If NSE sent no prices after the close, the closing report never comes."""
    assert not has_work(ist(2026, 11, 25, 20, 0), calendar, store, evening_done=TRADING_DAY)
    assert has_work(ist(2026, 11, 25, 20, 0), calendar, store, evening_done=None)


def test_holiday_only_until_the_morning_message(calendar, store):
    assert has_work(ist(2026, 1, 26, 8, 40), calendar, store, evening_done=None)
    assert not has_work(ist(2026, 1, 26, 9, 15), calendar, store, evening_done=None)  # its time is over

    store.set_mark(HOLIDAY, "morning", "sent")

    assert not has_work(ist(2026, 1, 26, 8, 50), calendar, store, evening_done=None)


class Windows(list):
    """Records what the app asks Windows: True for stay awake, False for may sleep."""

    def __init__(self, works: bool = True) -> None:
        super().__init__()
        self.works = works

    def __call__(self, stay_awake: bool) -> bool:
        self.append(stay_awake)
        return self.works


def test_tells_windows_only_when_the_answer_changes(calendar, store):
    windows = Windows()
    keeper = KeepAwake(store, calendar, lambda: None, windows)

    for hour, minute in ((8, 0), (8, 30), (8, 31), (15, 0), (21, 0), (21, 1)):
        keeper.check(ist(2026, 11, 25, hour, minute))

    assert windows == [True, False]
    assert not keeper.awake


def test_asks_again_when_windows_said_no(calendar, store):
    windows = Windows(works=False)
    keeper = KeepAwake(store, calendar, lambda: None, windows)

    keeper.check(ist(2026, 11, 25, 10, 0))
    keeper.check(ist(2026, 11, 25, 10, 1))

    assert windows == [True, True]
    assert not keeper.awake


def test_lets_the_computer_sleep_when_the_app_stops(calendar, store, monkeypatch):
    windows = Windows()
    keeper = KeepAwake(store, calendar, lambda: None, windows)
    monkeypatch.setattr(awake, "now_ist", lambda: ist(2026, 11, 25, 10, 0))

    async def run_briefly():
        job = asyncio.create_task(keeper.run())
        await asyncio.sleep(0.05)
        job.cancel()
        await asyncio.gather(job, return_exceptions=True)

    asyncio.run(run_briefly())

    assert windows == [True, False]
