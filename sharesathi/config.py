"""App settings.

The defaults work as they are. Each value can be changed with an environment
variable, for example SHARESATHI_STOCKS_INTERVAL=180.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

PACKAGE_DIR = Path(__file__).resolve().parent
PROJECT_DIR = PACKAGE_DIR.parent


@dataclass(frozen=True)
class Settings:
    data_dir: Path
    holidays_file: Path
    nse_live_url: str
    stock_list_url: str
    nse_history_url: str  # NSE's end-of-day history, for the buy list
    index_members_url: str  # NSE's NIFTY 100 list
    symbol_changes_url: str  # NSE's list of symbol changes
    telegram_api_url: str
    ollama_url: str  # your local AI model, for /check notes and the evening summary
    ollama_model: str  # empty: the app picks the model by itself
    indices_interval: int  # seconds between index updates in market hours
    stocks_interval: int  # seconds between full stock scans in market hours
    idle_interval: int  # seconds between checks while the market is closed
    # start.bat sets up autostart on Windows. SHARESATHI_AUTOSTART=0 turns that off,
    # so the tests never change the computer's scheduled tasks.
    autostart: bool

    @property
    def db_path(self) -> Path:
        return self.data_dir / "sharesathi.db"

    @property
    def log_path(self) -> Path:
        return self.data_dir / "sharesathi.log"

    @property
    def telegram_file(self) -> Path:
        return self.data_dir / "telegram.json"

    @property
    def lock_path(self) -> Path:
        return self.data_dir / "sharesathi.lock"

    @property
    def pid_path(self) -> Path:
        return self.data_dir / "sharesathi.pid"

    @property
    def stop_request_path(self) -> Path:
        return self.data_dir / "stop.request"

    @property
    def autostart_file(self) -> Path:
        """The power setting start.bat changed, so autostart_off.bat can put it back."""
        return self.data_dir / "autostart.json"


def load_settings() -> Settings:
    return Settings(
        data_dir=Path(os.environ.get("SHARESATHI_DATA_DIR") or PROJECT_DIR / "data"),
        holidays_file=PACKAGE_DIR / "holidays.json",
        nse_live_url=os.environ.get("SHARESATHI_NSE_LIVE_URL")
        or "https://mcp.nseindia.in/cmmkt/mcp",
        stock_list_url=os.environ.get("SHARESATHI_STOCK_LIST_URL")
        or "https://nsearchives.nseindia.com/content/equities/EQUITY_L.csv",
        nse_history_url=os.environ.get("SHARESATHI_NSE_HISTORY_URL")
        or "https://mcp.nseindia.in/bhavcopy/cm/mcp",
        index_members_url=os.environ.get("SHARESATHI_INDEX_MEMBERS_URL")
        or "https://nsearchives.nseindia.com/content/indices/ind_nifty100list.csv",
        symbol_changes_url=os.environ.get("SHARESATHI_SYMBOL_CHANGES_URL")
        or "https://nsearchives.nseindia.com/content/equities/symbolchange.csv",
        telegram_api_url=os.environ.get("SHARESATHI_TELEGRAM_API_URL") or "https://api.telegram.org",
        ollama_url=os.environ.get("SHARESATHI_OLLAMA_URL") or "http://127.0.0.1:11434",
        ollama_model=os.environ.get("SHARESATHI_OLLAMA_MODEL", "").strip(),
        # The minimums stop a typo from flooding NSE with requests.
        indices_interval=_env_int("SHARESATHI_INDICES_INTERVAL", 60, minimum=30),
        stocks_interval=_env_int("SHARESATHI_STOCKS_INTERVAL", 120, minimum=60),
        idle_interval=_env_int("SHARESATHI_IDLE_INTERVAL", 1800, minimum=300),
        autostart=os.environ.get("SHARESATHI_AUTOSTART", "").strip() != "0",
    )


def _env_int(name: str, default: int, *, minimum: int) -> int:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        raise SystemExit(f"{name} must be a whole number, not {raw!r}") from None
    return max(minimum, value)
