"""Saves data in a SQLite file (data/sharesathi.db).

It keeps the latest market data, so messages have data right after a restart,
plus the watchlist, the price alerts, your holdings, which automatic messages
were sent, and for the buy list: daily price history, the weekly lists and
paper trading.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from .strategy import Action, Candle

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
    updated_at TEXT NOT NULL,
    since      TEXT  -- when the share came into the record; the sell rule's fall counts from here
);
CREATE TABLE IF NOT EXISTS candles (
    symbol TEXT NOT NULL,
    day    TEXT NOT NULL,
    open   REAL NOT NULL,
    high   REAL NOT NULL,
    low    REAL NOT NULL,
    close  REAL NOT NULL,
    volume REAL NOT NULL,
    PRIMARY KEY (symbol, day)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS corporate_actions (
    symbol  TEXT NOT NULL,
    ex_day  TEXT NOT NULL,
    kind    TEXT NOT NULL,
    purpose TEXT NOT NULL,
    factor  REAL NOT NULL,
    PRIMARY KEY (symbol, ex_day, kind, purpose)
);
CREATE TABLE IF NOT EXISTS weekly_lists (
    day     TEXT PRIMARY KEY,
    payload TEXT NOT NULL,
    made_at TEXT NOT NULL,
    sent    INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS paper_runs (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    start_day    TEXT NOT NULL,
    capital      REAL NOT NULL CHECK (capital > 0),
    started_at   TEXT NOT NULL,
    ended_at     TEXT,
    notified_day TEXT NOT NULL,
    report_sent  INTEGER NOT NULL DEFAULT 0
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
            # Databases made before holdings had a "since" date get one now.
            if "since" not in {row[1] for row in db.execute("PRAGMA table_info(holdings)")}:
                db.execute("ALTER TABLE holdings ADD COLUMN since TEXT")
            db.execute("UPDATE holdings SET since = updated_at WHERE since IS NULL")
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
        """Your shares. "since" is the day each came into the record."""
        with self._connect() as db:
            rows = db.execute(
                "SELECT symbol, quantity, avg_price, since FROM holdings ORDER BY symbol"
            ).fetchall()
        return [
            {"symbol": r[0], "quantity": r[1], "avg_price": r[2], "since": datetime.fromisoformat(r[3]).date()}
            for r in rows
        ]

    def replace_holdings(self, holdings: Iterable[Any], when: datetime) -> None:
        """Make the record match a holdings statement: what is not in it was sold.

        A share that was in the record already keeps its "since" date.
        """
        with self._connect() as db:
            since = dict(db.execute("SELECT symbol, since FROM holdings").fetchall())
            db.execute("DELETE FROM holdings")
            db.executemany(
                "INSERT INTO holdings (symbol, quantity, avg_price, updated_at, since) VALUES (?, ?, ?, ?, ?)",
                [
                    (h.symbol, h.quantity, h.avg_price, when.isoformat(), since.get(h.symbol) or when.isoformat())
                    for h in holdings
                ],
            )

    def record_buy(self, symbol: str, quantity: float, price: float, when: datetime) -> dict[str, Any]:
        """Add a purchase. The average price becomes the cost of all shares over their number."""
        with self._connect() as db:
            row = db.execute(
                "SELECT quantity, avg_price, since FROM holdings WHERE symbol = ?", (symbol,)
            ).fetchone()
            held, avg, since = row if row else (0.0, 0.0, None)
            total = held + quantity
            new_avg = (held * avg + quantity * price) / total
            db.execute(
                "INSERT OR REPLACE INTO holdings (symbol, quantity, avg_price, updated_at, since) "
                "VALUES (?, ?, ?, ?, ?)",
                (symbol, total, new_avg, when.isoformat(), since or when.isoformat()),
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

    # ---- daily price history, for the buy list ----

    def save_candles(self, symbol: str, candles: Iterable[Candle]) -> None:
        with self._connect() as db:
            db.executemany(
                "INSERT OR REPLACE INTO candles (symbol, day, open, high, low, close, volume) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                [(symbol, c.day.isoformat(), c.open, c.high, c.low, c.close, c.volume) for c in candles],
            )

    def candle_ranges(self) -> dict[str, tuple[date, date]]:
        """symbol -> (first day, last day) of its saved history."""
        with self._connect() as db:
            rows = db.execute("SELECT symbol, MIN(day), MAX(day) FROM candles GROUP BY symbol").fetchall()
        return {r[0]: (date.fromisoformat(r[1]), date.fromisoformat(r[2])) for r in rows}

    def load_candles(self, symbol: str | None = None) -> dict[str, list[Candle]]:
        """Saved daily prices of every share, or of just `symbol`."""
        candles: dict[str, list[Candle]] = {}
        where, args = ("WHERE symbol = ?", (symbol,)) if symbol else ("", ())
        with self._connect() as db:
            for row in db.execute(
                f"SELECT symbol, day, open, high, low, close, volume FROM candles {where} ORDER BY symbol, day",
                args,
            ):
                candles.setdefault(row[0], []).append(
                    Candle(date.fromisoformat(row[1]), row[2], row[3], row[4], row[5], row[6])
                )
        return candles

    def replace_actions(self, symbol: str, actions: Iterable[Action]) -> None:
        with self._connect() as db:
            db.execute("DELETE FROM corporate_actions WHERE symbol = ?", (symbol,))
            db.executemany(
                "INSERT OR REPLACE INTO corporate_actions (symbol, ex_day, kind, purpose, factor) "
                "VALUES (?, ?, ?, ?, ?)",
                [(symbol, a.ex_day.isoformat(), a.kind, a.purpose, a.factor) for a in actions],
            )

    def load_actions(self, symbol: str | None = None) -> dict[str, list[Action]]:
        """Saved corporate actions of every share, or of just `symbol`."""
        actions: dict[str, list[Action]] = {}
        where, args = ("WHERE symbol = ?", (symbol,)) if symbol else ("", ())
        with self._connect() as db:
            for row in db.execute(
                f"SELECT symbol, ex_day, kind, purpose, factor FROM corporate_actions {where} ORDER BY symbol, ex_day",
                args,
            ):
                actions.setdefault(row[0], []).append(
                    Action(date.fromisoformat(row[1]), row[2], row[3], row[4])
                )
        return actions

    # ---- weekly buy lists: saved before anyone knows how they do, never changed ----

    def save_weekly_list(self, day: date, payload: Any, when: datetime) -> bool:
        """Save a week's list. False if that week's list was saved already."""
        with self._connect() as db:
            cursor = db.execute(
                "INSERT OR IGNORE INTO weekly_lists (day, payload, made_at) VALUES (?, ?, ?)",
                (day.isoformat(), json.dumps(payload, separators=(",", ":")), when.isoformat()),
            )
            return cursor.rowcount > 0

    def latest_weekly_list(self) -> dict[str, Any] | None:
        with self._connect() as db:
            row = db.execute(
                "SELECT day, payload, sent FROM weekly_lists ORDER BY day DESC LIMIT 1"
            ).fetchone()
        if row is None:
            return None
        return {"day": date.fromisoformat(row[0]), "payload": json.loads(row[1]), "sent": bool(row[2])}

    def mark_weekly_list_sent(self, day: date) -> None:
        with self._connect() as db:
            db.execute("UPDATE weekly_lists SET sent = 1 WHERE day = ?", (day.isoformat(),))

    # ---- paper trading: pretend money following the buy list ----

    def active_paper_run(self) -> dict[str, Any] | None:
        with self._connect() as db:
            row = db.execute(
                "SELECT id, start_day, capital, notified_day, report_sent FROM paper_runs "
                "WHERE ended_at IS NULL ORDER BY id DESC LIMIT 1"
            ).fetchone()
        if row is None:
            return None
        return {
            "id": row[0],
            "start_day": date.fromisoformat(row[1]),
            "capital": row[2],
            "notified_day": date.fromisoformat(row[3]),
            "report_sent": bool(row[4]),
        }

    def start_paper_run(self, start_day: date, capital: float, when: datetime) -> int:
        with self._connect() as db:
            cursor = db.execute(
                "INSERT INTO paper_runs (start_day, capital, started_at, notified_day) VALUES (?, ?, ?, ?)",
                (start_day.isoformat(), capital, when.isoformat(), start_day.isoformat()),
            )
            return int(cursor.lastrowid or 0)

    def end_paper_run(self, run_id: int, when: datetime) -> None:
        with self._connect() as db:
            db.execute("UPDATE paper_runs SET ended_at = ? WHERE id = ?", (when.isoformat(), run_id))

    def set_paper_notified(self, run_id: int, day: date) -> None:
        with self._connect() as db:
            db.execute("UPDATE paper_runs SET notified_day = ? WHERE id = ?", (day.isoformat(), run_id))

    def set_paper_report_sent(self, run_id: int) -> None:
        with self._connect() as db:
            db.execute("UPDATE paper_runs SET report_sent = 1 WHERE id = ?", (run_id,))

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
