"""Start Share Sathi: python -m sharesathi"""

from __future__ import annotations

import argparse
import asyncio
import logging
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import IO

from . import __version__
from .app import run
from .config import load_settings
from .market_hours import MarketCalendar
from .stopper import StopRequested, remove_pid_file, request_stop, write_pid_file
from .telegram_api import TelegramTokenError
from .telegram_setup import ensure_config

log = logging.getLogger("sharesathi")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m sharesathi", description="Share Sathi: NSE market updates on Telegram"
    )
    parser.add_argument(
        "--stop", action="store_true", help="stop the running app (stop.bat uses this)"
    )
    args = parser.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        # Never crash on a character the console cannot show, such as an emoji in a name.
        stream.reconfigure(errors="replace")  # type: ignore[union-attr]

    settings = load_settings()
    if args.stop:
        return request_stop(settings.pid_path, settings.stop_request_path)

    settings.data_dir.mkdir(parents=True, exist_ok=True)
    lock = _InstanceLock(settings.lock_path)
    if not lock.acquire():
        print("Share Sathi pehle se chal raha hai. Doosri kaali window dekho, ya Telegram par /market bhejo.")
        return 0

    _setup_logging(settings.log_path)
    try:
        calendar = MarketCalendar.from_file(settings.holidays_file)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print(f"{settings.holidays_file.name} padhne me dikkat: {exc}")
        return 1
    config = ensure_config(settings.telegram_file, settings.telegram_api_url)
    _disable_console_quick_edit()
    log.info("Share Sathi %s starting", __version__)
    print(
        "Share Sathi chal raha hai. Ye window khuli rehne do. Minimize kar sakte ho.\n"
        "Band karne ke liye stop.bat chalao, ya is window me Ctrl+C dabao.\n"
    )
    # A stop file left over from last time must not stop us right away.
    settings.stop_request_path.unlink(missing_ok=True)
    write_pid_file(settings.pid_path)
    try:
        asyncio.run(run(settings, calendar, config))
    except (KeyboardInterrupt, StopRequested):
        print("\nShare Sathi band ho gaya.")
    except TelegramTokenError:
        log.error("Telegram rejected the bot token")
        print(
            "\nTelegram ne bot token mana kar diya. Shayad BotFather me token badal gaya hai.\n"
            f"{settings.telegram_file} file delete karo aur start.bat dobara chalao."
        )
        return 1
    finally:
        remove_pid_file(settings.pid_path)
    return 0


class _InstanceLock:
    """Lets only one copy of the app run. Windows releases the lock when the app closes."""

    def __init__(self, path: Path) -> None:
        self._path = path
        self._file: IO[bytes] | None = None

    def acquire(self) -> bool:
        handle = open(self._path, "a+b")  # noqa: SIM115 - stays open while the app runs
        try:
            if sys.platform == "win32":
                import msvcrt

                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            handle.close()
            return False
        self._file = handle
        return True


def _setup_logging(path: Path) -> None:
    formatter = logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s", "%Y-%m-%d %H:%M:%S")
    console = logging.StreamHandler()
    console.setLevel(logging.WARNING)  # the window shows only problems; the file has everything
    log_file = RotatingFileHandler(path, maxBytes=1_000_000, backupCount=3, encoding="utf-8")
    for handler in (console, log_file):
        handler.setFormatter(formatter)
    root = logging.getLogger()
    root.handlers[:] = [console, log_file]
    root.setLevel(logging.INFO)
    logging.getLogger("httpx").setLevel(logging.WARNING)  # it logs every request at INFO


def _disable_console_quick_edit() -> None:
    """Stop a mouse click in the black Windows console from freezing the app.

    With Quick Edit mode on, clicking in the console starts a text selection and
    Windows pauses the program until Esc or Enter is pressed.
    """
    if sys.platform != "win32":
        return
    import ctypes

    kernel32 = ctypes.windll.kernel32
    std_input = kernel32.GetStdHandle(-10)  # STD_INPUT_HANDLE
    mode = ctypes.c_uint32()
    if kernel32.GetConsoleMode(std_input, ctypes.byref(mode)):
        enable_quick_edit, enable_extended_flags = 0x0040, 0x0080
        kernel32.SetConsoleMode(std_input, (mode.value | enable_extended_flags) & ~enable_quick_edit)


if __name__ == "__main__":
    raise SystemExit(main())
