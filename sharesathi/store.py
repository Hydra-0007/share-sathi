"""Saves data in a SQLite file, so the dashboard has data right after a restart."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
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
"""


class Store:
    def __init__(self, path: Path) -> None:
        self._path = path

    def init(self) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as db:
            db.executescript(SCHEMA)

    def save_snapshot(self, name: str, payload: dict[str, Any], fetched_at: datetime) -> None:
        with self._connect() as db:
            db.execute(
                "INSERT OR REPLACE INTO snapshots (name, fetched_at, payload) VALUES (?, ?, ?)",
                (name, fetched_at.isoformat(), json.dumps(payload, separators=(",", ":"))),
            )

    def load_snapshot(self, name: str) -> tuple[dict[str, Any], datetime] | None:
        with self._connect() as db:
            row = db.execute(
                "SELECT payload, fetched_at FROM snapshots WHERE name = ?", (name,)
            ).fetchone()
        if row is None:
            return None
        return json.loads(row[0]), datetime.fromisoformat(row[1])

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

    def stocks_updated_at(self) -> datetime | None:
        with self._connect() as db:
            row = db.execute("SELECT value FROM meta WHERE key = 'stocks_updated_at'").fetchone()
        return datetime.fromisoformat(row[0]) if row else None

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        db = sqlite3.connect(self._path, timeout=10)
        try:
            with db:  # commits on success, rolls back on error
                yield db
        finally:
            db.close()
