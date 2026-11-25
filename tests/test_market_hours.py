from __future__ import annotations

import pytest

from .helpers import ist


@pytest.mark.parametrize(
    ("hour", "minute", "phase", "kind"),
    [
        (8, 0, "closed", "before_open"),
        (9, 0, "pre_open", "pre_open"),
        (9, 14, "pre_open", "pre_open"),
        (9, 15, "open", "open"),
        (15, 29, "open", "open"),
        (15, 30, "closed", "after_close"),
    ],
)
def test_status_through_a_trading_day(calendar, hour, minute, phase, kind):
    status = calendar.status(ist(2026, 11, 25, hour, minute))  # a Wednesday
    assert (status.phase, status.kind) == (phase, kind)


def test_holiday(calendar):
    status = calendar.status(ist(2026, 11, 24, 10, 0))
    assert status.kind == "holiday"
    assert status.holiday == "Prakash Gurpurb Sri Guru Nanak Dev"
    assert status.next_event_at == ist(2026, 11, 25, 9, 15)


def test_weekend(calendar):
    status = calendar.status(ist(2026, 11, 28, 10, 0))  # Saturday
    assert status.kind == "weekend"
    assert status.next_event_at == ist(2026, 11, 30, 9, 15)


def test_next_session_skips_christmas(calendar):
    assert calendar.status(ist(2026, 12, 24, 16, 0)).next_event_at == ist(2026, 12, 28, 9, 15)


def test_warning_only_when_a_year_is_missing(calendar):
    assert calendar.status(ist(2026, 6, 1, 10, 0)).warning is None
    # After the last session of 2026 the next one is in 2027, which holidays.json lacks.
    warning = calendar.status(ist(2026, 12, 31, 16, 0)).warning
    assert warning is not None
    assert "2027" in warning


def test_last_collect_end(calendar):
    assert calendar.last_collect_end(ist(2026, 11, 25, 16, 5)) == ist(2026, 11, 25, 16, 5)
    assert calendar.last_collect_end(ist(2026, 11, 25, 8, 0)) == ist(2026, 11, 23, 16, 5)  # 24th: holiday
    assert calendar.last_collect_end(ist(2026, 11, 30, 10, 0)) == ist(2026, 11, 27, 16, 5)  # Monday


def test_collect_window(calendar):
    assert not calendar.in_collect_window(ist(2026, 11, 25, 8, 59))
    assert calendar.in_collect_window(ist(2026, 11, 25, 9, 0))
    assert calendar.in_collect_window(ist(2026, 11, 25, 16, 4))
    assert not calendar.in_collect_window(ist(2026, 11, 25, 16, 5))
    assert not calendar.in_collect_window(ist(2026, 11, 24, 10, 0))  # holiday
    assert calendar.next_collect_start(ist(2026, 11, 27, 17, 0)) == ist(2026, 11, 30, 9, 0)
