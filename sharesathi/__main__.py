"""Start Share Sathi: python -m sharesathi"""

from __future__ import annotations

import argparse
import asyncio
import logging
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path

from . import __version__, autostart
from .app import pair, run
from .config import Settings, load_settings
from .market_hours import MarketCalendar
from .stopper import (
    InstanceLock,
    StopRequested,
    remove_pid_file,
    request_stop,
    write_pid_file,
)
from .telegram_api import TelegramTokenError
from .telegram_setup import TelegramConfig, ensure_config, load

log = logging.getLogger("sharesathi")

# Exit code when another copy is running. start.bat keeps its window open for it,
# so the message can be read.
ALREADY_RUNNING = 3


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m sharesathi", description="Share Sathi: NSE market updates on Telegram"
    )
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument(
        "--stop", action="store_true", help="stop the running app (stop.bat uses this)"
    )
    modes.add_argument(
        "--setup",
        action="store_true",
        help="only the first-time Telegram setup, then end (start.bat uses this)",
    )
    modes.add_argument(
        "--background",
        action="store_true",
        help="run without a window and ask nothing (the autostart task uses this)",
    )
    modes.add_argument(
        "--autostart",
        choices=("on", "off"),
        help="on Windows, run the app in the background from now on: at login, and at 8:30 AM "
        "on weekdays after waking the computer from Sleep (start.bat uses this). "
        "off undoes that and stops the app (autostart_off.bat)",
    )
    modes.add_argument(
        "--wake-test",
        action="store_true",
        help="send a test message on Telegram (the wake test task uses this)",
    )
    args = parser.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        # pythonw.exe, which the autostart task uses, has no console, and then these are None.
        if stream is not None:
            # Never crash on a character the console cannot show, such as an emoji in a name.
            stream.reconfigure(errors="replace")  # type: ignore[union-attr]

    settings = load_settings()
    if args.stop:
        code = request_stop(settings.lock_path, settings.pid_path, settings.stop_request_path)
        if code == 0 and autostart.is_on():
            print(
                "Autostart chalu hai, isliye agle login par, ya agli subah 8:30 baje, ye phir chalu ho jayega.\n"
                "Hamesha ke liye band karna ho to autostart_off.bat chalao."
            )
        return code
    if args.autostart == "on":
        return autostart.turn_on(settings)
    if args.autostart == "off":
        return autostart.turn_off(settings)
    if args.wake_test:
        return autostart.wake_test(settings)

    if args.setup and _telegram_ready(settings):
        return 0  # set up already: start.bat goes on to start the app
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    lock = InstanceLock(settings.lock_path)
    if not lock.acquire():
        if args.background:
            # The autostart task ran while the app runs already, at 8:30 just to wake
            # the computer. The running app carries on.
            return 0
        print(
            "Share Sathi pehle se chal raha hai. Doosri kaali window dekho, ya Telegram par /market bhejo.\n"
            "Autostart chalu ho to app bina window ke chalta hai. Use band karne ke liye stop.bat chalao."
        )
        return ALREADY_RUNNING
    # A stop file left over from last time must not stop us right away.
    settings.stop_request_path.unlink(missing_ok=True)
    # Written right after taking the lock, so stop.bat can trust the process id in
    # it for as long as the lock is held, even during the first-time Telegram setup.
    write_pid_file(settings.pid_path)
    try:
        return _run_app(settings, background=args.background, setup_only=args.setup)
    except Exception:
        # Without this, the reason for a crash would be only in the console window.
        log.exception("Share Sathi stopped because of an unexpected error")
        return 1
    finally:
        remove_pid_file(settings.pid_path)
        lock.release()


def _telegram_ready(settings: Settings) -> bool:
    """True once the bot token is saved and your Telegram account is connected."""
    saved = load(settings.telegram_file)
    return saved is not None and saved.chat_id is not None


def _run_app(settings: Settings, *, background: bool = False, setup_only: bool = False) -> int:
    _setup_logging(settings.log_path)
    try:
        calendar = MarketCalendar.from_file(settings.holidays_file)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        log.error("Could not read %s: %s", settings.holidays_file.name, exc)
        print(f"{settings.holidays_file.name} padhne me dikkat: {exc}")
        return 1
    if background:
        # There is no window to ask for a token in, so the setup must be done already.
        saved = load(settings.telegram_file)
        if saved is None or saved.chat_id is None:
            log.error("Telegram is not set up yet, so the app cannot start in the background. Run start.bat once.")
            return 1
        config = saved
        log.info("Share Sathi %s starting in the background", __version__)
    else:
        config = ensure_config(settings.telegram_file, settings.telegram_api_url)
        _disable_console_quick_edit()
    if setup_only:
        return _connect_telegram(settings, calendar, config)
    if not background:
        log.info("Share Sathi %s starting", __version__)
        print(
            "Share Sathi chal raha hai. Ye window khuli rehne do. Minimize kar sakte ho.\n"
            "Band karne ke liye stop.bat chalao, ya is window me Ctrl+C dabao.\n"
        )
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
    return 0


def _connect_telegram(settings: Settings, calendar: MarketCalendar, config: TelegramConfig) -> int:
    """start.bat's first-time setup: wait in this window until your Telegram is connected."""
    try:
        asyncio.run(pair(settings, calendar, config))
    except KeyboardInterrupt:
        print("\nSetup beech me ruk gaya. start.bat dobara chalao.")
        return 1
    except TelegramTokenError:
        log.error("Telegram rejected the bot token")
        print(
            "\nTelegram ne bot token mana kar diya. Shayad BotFather me token badal gaya hai.\n"
            f"{settings.telegram_file} file delete karo aur start.bat dobara chalao."
        )
        return 1
    return 0


def _setup_logging(path: Path) -> None:
    formatter = logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s", "%Y-%m-%d %H:%M:%S")
    handlers: list[logging.Handler] = [
        RotatingFileHandler(path, maxBytes=1_000_000, backupCount=3, encoding="utf-8")
    ]
    if sys.stderr is not None:  # None under pythonw.exe, which has no window
        console = logging.StreamHandler()
        console.setLevel(logging.WARNING)  # the window shows only problems; the file has everything
        handlers.append(console)
    for handler in handlers:
        handler.setFormatter(formatter)
    root = logging.getLogger()
    root.handlers[:] = handlers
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
