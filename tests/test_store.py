"""The saved record of your shares: when each came into it."""

from __future__ import annotations

import sqlite3
from datetime import date

from sharesathi.portfolio import Holding
from sharesathi.store import Store

from .helpers import ist


def test_an_old_database_gets_since_dates(tmp_path):
    path = tmp_path / "old.db"
    with sqlite3.connect(path) as db:  # holdings as they were saved before "since" existed
        db.execute(
            "CREATE TABLE holdings (symbol TEXT PRIMARY KEY, quantity REAL NOT NULL, "
            "avg_price REAL NOT NULL, updated_at TEXT NOT NULL)"
        )
        db.execute("INSERT INTO holdings VALUES ('TCS', 10, 3500, '2026-06-01T10:00:00+05:30')")
    store = Store(path)

    store.init()
    store.init()  # and again, as on every start

    assert store.holdings() == [{"symbol": "TCS", "quantity": 10.0, "avg_price": 3500.0, "since": date(2026, 6, 1)}]


def test_since_stays_while_you_hold_the_share(store):
    store.record_buy("TCS", 10, 3500, ist(2026, 6, 1, 10, 0))
    store.record_buy("TCS", 5, 3600, ist(2026, 12, 1, 10, 0))  # buying more
    # A holdings file: TCS was there already, INFY is new.
    store.replace_holdings([Holding("TCS", 15, 3533), Holding("INFY", 3, 1500)], ist(2026, 12, 2, 10, 0))

    assert {h["symbol"]: h["since"] for h in store.holdings()} == {
        "INFY": date(2026, 12, 2),
        "TCS": date(2026, 6, 1),
    }

    store.record_sale("TCS", None, ist(2026, 12, 10, 10, 0))
    store.record_buy("TCS", 1, 3000, ist(2026, 12, 20, 10, 0))  # sold out, then bought again

    assert {h["symbol"]: h["since"] for h in store.holdings()}["TCS"] == date(2026, 12, 20)
