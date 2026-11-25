from __future__ import annotations

from sharesathi import messages

from .helpers import ist


def test_indian_number_format():
    assert messages.num(1234567.891) == "12,34,567.89"
    assert messages.num(999.5) == "999.50"
    assert messages.num(1234567, 0) == "12,34,567"
    assert messages.num(-1500) == "−1,500.00"
    assert messages.num(-0.001) == "0.00"  # no minus sign on a rounded zero
    assert messages.num(None) == "–"


def test_percent_has_a_sign():
    assert messages.pct(1.234) == "+1.23%"
    assert messages.pct(-2) == "−2.00%"
    assert messages.pct(None) == "–"


def test_clock_and_wait():
    assert messages.clock(ist(2026, 11, 25, 15, 30)) == "3:30 PM"
    assert messages.clock(ist(2026, 11, 25, 0, 5)) == "12:05 AM"
    assert messages.wait(3 * 3600 + 5 * 60) == "3h 05m"
    assert messages.wait(59) == "0 min"


def test_holiday_list_warning_only_when_the_year_is_missing(calendar):
    known = ist(2026, 11, 25, 10, 0)
    assert "holiday list nahi hai" not in messages.startup_message(known, calendar.status(known))

    unknown = ist(2027, 1, 4, 10, 0)
    text = messages.startup_message(unknown, calendar.status(unknown))
    assert "⚠️ holidays.json me 2027 ki NSE holiday list nahi hai" in text


def test_status_line_for_a_holiday(calendar):
    now = ist(2026, 11, 24, 8, 50)
    line = messages.status_line(calendar.status(now), now)
    assert "Aaj chhutti hai" in line
    assert "Prakash Gurpurb" in line
    assert "Wed 25 Nov, 9:15 AM" in line
