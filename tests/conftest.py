from __future__ import annotations

import dataclasses
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

from sharesathi.collector import Collector
from sharesathi.config import Settings, load_settings
from sharesathi.market_hours import MarketCalendar
from sharesathi.store import Store

from .helpers import Background, FakeTelegram


@pytest.fixture
def calendar() -> MarketCalendar:
    """The real holidays.json, which has the 2026 holidays."""
    return MarketCalendar.from_file(load_settings().holidays_file)


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return dataclasses.replace(load_settings(), data_dir=tmp_path / "data")


@pytest.fixture
def store(settings: Settings) -> Store:
    store = Store(settings.db_path)
    store.init()
    return store


@pytest.fixture
def collector(settings: Settings, calendar: MarketCalendar, store: Store) -> Collector:
    """A collector that never calls NSE. Tests put data into it directly."""
    return Collector(settings, calendar, None, None, store)  # type: ignore[arg-type]


@pytest.fixture
def telegram() -> Iterator[FakeTelegram]:
    with FakeTelegram() as fake:
        yield fake


@pytest.fixture
def background(tmp_path: Path) -> Iterator[Callable[..., Background]]:
    """Start processes that are always ended when the test finishes."""
    started: list[Background] = []

    def start(command: list[str], env: dict[str, str]) -> Background:
        process = Background(command, env, tmp_path / f"output-{len(started)}.txt")
        started.append(process)
        return process

    yield start
    for process in started:
        process.close()
