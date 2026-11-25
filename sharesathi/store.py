"""Saves data in a SQLite file (data/sharesathi.db).

It keeps the latest market data, so messages have data right after a restart,
plus the watchlist, the price alerts, your holdings and which automatic
messages were sent.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

SCHEMA = """
CREATE TABLE IF NOT EXISTS snapshots (
    name       TEXT PRIMARY KEY,
    fetched_at TEXT NOT NULL,
    payload    TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS stocks (
    symbol TEXT PRIMARY KEY,
    name   TEXT NOT NULL,
    series TEXT NOT NULL,
    isin   TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS watchlist (
    symbol   TEXT PRIMARY KEY,
    added_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS price_alerts (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    symbol     TEXT NOT NULL,
    direction  TEXT NOT NULL CHECK (direction IN ('above', 'below')),
    price      REAL NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS marks (
    day   TEXT NOT NULL,
    key   TEXT NOT NULL,
    value TEXT NOT NULL,
    PRIMARY KEY (day, key)
);
CREATE TABLE IF NOT EXISTS holdings (
    symbol     TEXT PRIMARY KEY,
    quantity   REAL NOT NULL CHECK (quantity > 0),
    avg_price  REAL NOT NULL CHECK (avg_price >= 0),
    updated_at TEXT NOT NULL
);
"""

MARKS_KEPT_FOR = timedelta(days=30)


class Store:
    def __init__(self, path: Path) -> None:
        self._path = path

    def init(self) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as db:
            db.executescript(SCHEMA)
            cutoff = (date.today() - MARKS_KEPT_FOR).isoformat()
            db.execute("DELETE FROM marks WHERE day < ?", (cutoff,))

    # ---- latest market data ----

    def save_snapshot(self, name: str, payload: Any, fetched_at: datetime) -> None:
        with self._connect() as db:
            db.execute(
                "INSERT OR REPLACE INTO snapshots (name, fetched_at, payload) VALUES (?, ?, ?)",
                (name, fetched_at.isoformat(), json.dumps(payload, separators=(",", ":"))),
            )

    def load_snapshot(self, name: str) -> tuple[Any, datetime] | None:
        with self._connect() as db:
            row = db.execute(
                "SELECT payload, fetched_at FROM snapshots WHERE name = ?", (name,)
            ).fetchone()
        if row is None:
            return None
        return json.loads(row[0]), datetime.fromisoformat(row[1])

    # ---- NSE company list ----

    def replace_stocks(self, stocks: list[dict[str, str]], updated_at: datetime) -> None:
        with self._connect() as db:
            db.execute("DELETE FROM stocks")
            db.executemany(
                "INSERT OR REPLACE INTO stocks (symbol, name, series, isin) "
                "VALUES (:symbol, :name, :series, :isin)",
                stocks,
            )
            db.execute(
                "INSERT OR REPLACE INTO meta (key, value) VALUES ('stocks_updated_at', ?)",
                (updated_at.isoformat(),),
            )

    def load_stock_names(self) -> dict[str, str]:
        with self._connect() as db:
            return dict(db.execute("SELECT symbol, name FROM stocks"))

    def isin_symbols(self) -> dict[str, str]:
        """ISIN -> NSE symbol, from NSE's company list."""
        with self._connect() as db:
            return dict(db.execute("SELECT isin, symbol FROM stocks WHERE isin != ''"))

    def stocks_updated_at(self) -> datetime | None:
        value = self.get_meta("stocks_updated_at")
        return datetime.fromisoformat(value) if value else None

    # ---- settings ----

    def get_meta(self, key: str) -> str | None:
        with self._connect() as db:
            row = db.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
        return row[0] if row else None

    def set_meta(self, key: str, value: str) -> None:
        with self._connect() as db:
            db.execute("INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)", (key, value))

    # ---- watchlist ----

    def watchlist(self) -> list[str]:
        with self._connect() as db:
            return [row[0] for row in db.execute("SELECT symbol FROM watchlist ORDER BY added_at, symbol")]

    def add_to_watchlist(self, symbol: str, when: datetime) -> bool:
        with self._connect() as db:
            cursor = db.execute(
                "INSERT OR IGNORE INTO watchlist (symbol, added_at) VALUES (?, ?)",
                (symbol, when.isoformat()),
            )
            return cursor.rowcount > 0

    def remove_from_watchlist(self, symbol: str) -> bool:
        with self._connect() as db:
            return db.execute("DELETE FROM watchlist WHERE symbol = ?", (symbol,)).rowcount > 0

    # ---- price alerts ----

    def price_alerts(self) -> list[dict[str, Any]]:
        with self._connect() as db:
            rows = db.execute(
                "SELECT id, symbol, direction, price FROM price_alerts ORDER BY id"
            ).fetchall()
        return [{"id": r[0], "symbol": r[1], "direction": r[2], "price": r[3]} for r in rows]

    def add_price_alert(self, symbol: str, direction: str, price: float, when: datetime) -> int:
        with self._connect() as db:
            cursor = db.execute(
                "INSERT INTO price_alerts (symbol, direction, price, created_at) VALUES (?, ?, ?, ?)",
                (symbol, direction, price, when.isoformat()),
            )
            return int(cursor.lastrowid)

    def delete_price_alert(self, alert_id: int) -> bool:
        with self._connect() as db:
            return db.execute("DELETE FROM price_alerts WHERE id = ?", (alert_id,)).rowcount > 0

    # ---- your shares (a record only: nothing here places orders) ----

    def holdings(self) -> list[dict[str, Any]]:
        with self._connect() as db:
            rows = db.execute("SELECT symbol, quantity, avg_price FROM holdings ORDER BY symbol").fetchall()
        return [{"symbol": r[0], "quantity": r[1], "avg_price": r[2]} for r in rows]

    def replace_holdings(self, holdings: Iterable[Any], when: datetime) -> None:
        """Make the record match a holdings statement: what is not in it was sold."""
        with self._connect() as db:
            db.execute("DELETE FROM holdings")
            db.executemany(
                "INSERT INTO holdings (symbol, quantity, avg_price, updated_at) VALUES (?, ?, ?, ?)",
                [(h.symbol, h.quantity, h.avg_price, when.isoformat()) for h in holdings],
            )

    def record_buy(self, symbol: str, quantity: float, price: float, when: datetime) -> dict[str, Any]:
        """Add a purchase. The average price becomes the cost of all shares over their number."""
        with self._connect() as db:
            row = db.execute(
                "SELECT quantity, avg_price FROM holdings WHERE symbol = ?", (symbol,)
            ).fetchone()
            held, avg = row if row else (0.0, 0.0)
            total = held + quantity
            new_avg = (held * avg + quantity * price) / total
            db.execute(
                "INSERT OR REPLACE INTO holdings (symbol, quantity, avg_price, updated_at) "
                "VALUES (?, ?, ?, ?)",
                (symbol, total, new_avg, when.isoformat()),
            )
        return {"symbol": symbol, "quantity": total, "avg_price": new_avg}

    def record_sale(self, symbol: str, quantity: float | None, when: datetime) -> dict[str, Any] | None:
        """Take shares out of the record. None for `quantity` means all of them.

        Returns the holding as it was before, or None if there was none.
        """
        with self._connect() as db:
            row = db.execute(
                "SELECT quantity, avg_price FROM holdings WHERE symbol = ?", (symbol,)
            ).fetchone()
            if row is None:
                return None
            held, avg = row
            left = 0.0 if quantity is None else held - quantity
            if left <= 1e-9:
                db.execute("DELETE FROM holdings WHERE symbol = ?", (symbol,))
            else:
                db.execute(
                    "UPDATE holdings SET quantity = ?, updated_at = ? WHERE symbol = ?",
                    (left, when.isoformat(), symbol),
                )
        return {"symbol": symbol, "quantity": held, "avg_price": avg}

    # ---- marks: what was already sent on a given day ----

    def get_mark(self, day: date, key: str) -> str | None:
        with self._connect() as db:
            row = db.execute(
                "SELECT value FROM marks WHERE day = ? AND key = ?", (day.isoformat(), key)
            ).fetchone()
        return row[0] if row else None

    def set_mark(self, day: date, key: str, value: str) -> None:
        with self._connect() as db:
            db.execute(
                "INSERT OR REPLACE INTO marks (day, key, value) VALUES (?, ?, ?)",
                (day.isoformat(), key, value),
            )

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        db = sqlite3.connect(self._path, timeout=10)
        try:
            with db:  # commits on success, rolls back on error
                yield db
        finally:
            db.close()
