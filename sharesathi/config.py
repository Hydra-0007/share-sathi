"""App settings.

The defaults work as they are. Each value can be changed with an environment
variable, for example SHARESATHI_PORT=8766.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

PACKAGE_DIR = Path(__file__).resolve().parent
PROJECT_DIR = PACKAGE_DIR.parent


@dataclass(frozen=True)
class Settings:
    port: int
    data_dir: Path
    holidays_file: Path
    nse_live_url: str
    stock_list_url: str
    indices_interval: int  # seconds between index updates in market hours
    stocks_interval: int  # seconds between full stock scans in market hours
    idle_interval: int  # seconds between updates while the market is closed

    @property
    def db_path(self) -> Path:
        return self.data_dir / "sharesathi.db"

    @property
    def log_path(self) -> Path:
        return self.data_dir / "sharesathi.log"


def load_settings() -> Settings:
    return Settings(
        port=_env_int("SHARESATHI_PORT", 8765, minimum=1024, maximum=65535),
        data_dir=Path(os.environ.get("SHARESATHI_DATA_DIR") or PROJECT_DIR / "data"),
        holidays_file=PACKAGE_DIR / "holidays.json",
        nse_live_url=os.environ.get("SHARESATHI_NSE_LIVE_URL")
        or "https://mcp.nseindia.in/cmmkt/mcp",
        stock_list_url=os.environ.get("SHARESATHI_STOCK_LIST_URL")
        or "https://nsearchives.nseindia.com/content/equities/EQUITY_L.csv",
        # The minimums stop a typo from flooding NSE with requests.
        indices_interval=_env_int("SHARESATHI_INDICES_INTERVAL", 60, minimum=30),
        stocks_interval=_env_int("SHARESATHI_STOCKS_INTERVAL", 120, minimum=60),
        idle_interval=_env_int("SHARESATHI_IDLE_INTERVAL", 1800, minimum=300),
    )


def _env_int(name: str, default: int, *, minimum: int, maximum: int | None = None) -> int:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        raise SystemExit(f"{name} must be a whole number, not {raw!r}") from None
    if maximum is not None and value > maximum:
        raise SystemExit(f"{name} must be {maximum} or less, not {value}")
    return max(minimum, value)
