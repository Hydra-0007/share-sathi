"""When the collector asks NSE for data."""

from __future__ import annotations

import asyncio
from datetime import timedelta
from unittest import mock

import pytest

from sharesathi import collector as collector_module

from .helpers import ist


class _Done(Exception):
    pass


def _updates_between(collector, settings, start, end, last_fetch):
    """Run the real update loop from `start` to `end` on a fake clock.

    Returns the times at which it called NSE for share data.
    """
    clock = [start]
    calls = []
    collector.market.fetched_at = last_fetch

    async def update():
        calls.append(clock[0])
        collector.market.fetched_at = clock[0]

    async def sleep(seconds):
        clock[0] += timedelta(seconds=seconds)
        if clock[0] >= end:
            raise _Done

    with (
        mock.patch.object(collector_module, "now_ist", side_effect=lambda: clock[0]),
        mock.patch.object(collector_module.asyncio, "sleep", sleep),
        pytest.raises(_Done),
    ):
        asyncio.run(collector._repeat(update, settings.stocks_interval, collector.market))
    return calls


def test_one_update_after_the_close_then_none_over_the_weekend(collector, settings):
    calls = _updates_between(
        collector,
        settings,
        start=ist(2026, 11, 27, 16, 5),  # Friday, just after the last update window
        end=ist(2026, 11, 30, 9, 0),  # Monday morning
        last_fetch=ist(2026, 11, 27, 16, 3),
    )
    assert calls == [ist(2026, 11, 27, 16, 5)]


def test_no_update_overnight_when_the_close_data_is_saved(collector, settings):
    calls = _updates_between(
        collector,
        settings,
        start=ist(2026, 11, 25, 22, 0),  # the app was restarted at night
        end=ist(2026, 11, 26, 9, 0),
        last_fetch=ist(2026, 11, 25, 16, 6),
    )
    assert calls == []


def test_updates_every_two_minutes_in_market_hours(collector, settings):
    calls = _updates_between(
        collector,
        settings,
        start=ist(2026, 11, 26, 9, 0),
        end=ist(2026, 11, 26, 10, 0),
        last_fetch=ist(2026, 11, 25, 16, 6),
    )
    assert len(calls) == 30
    assert calls[1] - calls[0] == timedelta(minutes=2)


@pytest.mark.parametrize(
    ("now", "last_fetch", "expected"),
    [
        (ist(2026, 11, 25, 22, 0), None, True),  # nothing saved yet
        (ist(2026, 11, 25, 22, 0), ist(2026, 11, 25, 12, 0), True),  # app was off at the close
        (ist(2026, 11, 25, 22, 0), ist(2026, 11, 25, 16, 6), False),
        (ist(2026, 11, 24, 12, 0), ist(2026, 11, 23, 16, 6), False),  # holiday
        (ist(2026, 11, 30, 8, 59), ist(2026, 11, 27, 16, 6), False),  # Monday, before 9:00
    ],
)
def test_needs_update_while_closed(collector, now, last_fetch, expected):
    collector.indices.fetched_at = last_fetch
    with mock.patch.object(collector_module, "now_ist", return_value=now):
        assert collector._needs_update(collector.indices) is expected
