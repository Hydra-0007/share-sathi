"""Stopping the app cleanly from another window (stop.bat).

How it works: while the app runs, it keeps data/sharesathi.pid with its own
process id. `stop.bat` creates data/stop.request. The running app sees that
file within a couple of seconds, deletes it, and shuts down on its own, so
nothing is cut off in the middle. If the app does not answer (it crashed or
hung), the stop command ends the process instead.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import signal
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

log = logging.getLogger(__name__)

CHECK_EVERY = 2.0  # seconds between checks for the stop file
WAIT_FOR_CLEAN_EXIT = 20.0  # how long to wait for the app to stop on its own
WAIT_AFTER_FORCE = 8.0


class StopRequested(Exception):
    """stop.bat asked the app to shut down."""


@dataclass(frozen=True)
class AppProcess:
    pid: int
    exe: str


# ---------- used by the running app ----------


def write_pid_file(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".tmp")
    temp.write_text(
        json.dumps({"pid": os.getpid(), "exe": sys.executable}), encoding="utf-8"
    )
    os.replace(temp, path)


def remove_pid_file(path: Path) -> None:
    path.unlink(missing_ok=True)


async def watch_for_stop(stop_path: Path) -> None:
    """Wait until stop.bat asks us to stop, then raise StopRequested."""
    while True:
        await asyncio.sleep(CHECK_EVERY)
        if stop_path.exists():
            stop_path.unlink(missing_ok=True)  # so the next start is not stopped too
            log.info("Stop requested by stop.bat")
            raise StopRequested()


# ---------- used by "python -m sharesathi --stop" ----------


def request_stop(pid_path: Path, stop_path: Path) -> int:
    """Stop the running app. Returns the exit code for stop.bat."""
    app = _read_pid_file(pid_path)
    if app is None or not _is_running(app):
        print("Share Sathi chal nahi raha. Kuch band karne ki zaroorat nahi.")
        _clean_up(pid_path, stop_path)
        return 0

    print(f"Share Sathi ko band karne ko kaha ja raha hai (PID {app.pid})...")
    try:
        stop_path.parent.mkdir(parents=True, exist_ok=True)
        stop_path.write_text("stop", encoding="utf-8")
    except OSError as exc:
        print(f"Stop file nahi bana paye: {exc}")
        return 1

    if _wait_until_gone(app, WAIT_FOR_CLEAN_EXIT):
        print("Share Sathi band ho gaya. Telegram par messages ab nahi aayenge.")
        _clean_up(pid_path, stop_path)
        return 0

    print("App jawab nahi de raha, isliye use rokna pad raha hai...")
    stop_path.unlink(missing_ok=True)
    if not _force_stop(app):
        print(
            "Band nahi kar paye. Share Sathi wali kaali window khud band kar do, "
            "ya usme Ctrl+C dabao."
        )
        return 1
    if _wait_until_gone(app, WAIT_AFTER_FORCE):
        print("Share Sathi band ho gaya.")
        _clean_up(pid_path, stop_path)
        return 0
    print("Band nahi kar paye. Share Sathi wali kaali window khud band kar do.")
    return 1


def _read_pid_file(path: Path) -> AppProcess | None:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    pid, exe = raw.get("pid"), raw.get("exe")
    if not isinstance(pid, int) or pid <= 0 or not isinstance(exe, str) or not exe:
        return None
    return AppProcess(pid=pid, exe=exe)


def _is_running(app: AppProcess) -> bool:
    """True only if that process id is still OUR app.

    Windows gives process ids to new programs after old ones end, so the id
    alone is not enough. We also check that the program behind it is the same
    python.exe that wrote the file.
    """
    running = _process_exe(app.pid)
    if running is None:
        return False
    try:
        return os.path.samefile(running, app.exe)
    except OSError:
        return running.lower() == app.exe.lower()


def _process_exe(pid: int) -> str | None:
    """The program file a running process id belongs to, or None if it is gone."""
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        access = 0x1000  # PROCESS_QUERY_LIMITED_INFORMATION
        handle = kernel32.OpenProcess(access, False, pid)
        if not handle:
            return None
        try:
            size = wintypes.DWORD(1024)
            buffer = ctypes.create_unicode_buffer(size.value)
            if not kernel32.QueryFullProcessImageNameW(handle, 0, buffer, ctypes.byref(size)):
                return None
            return buffer.value or None
        finally:
            kernel32.CloseHandle(handle)
    try:
        return os.readlink(f"/proc/{pid}/exe")
    except OSError:
        return None


def _force_stop(app: AppProcess) -> bool:
    """End the process when it does not shut down on its own."""
    if sys.platform == "win32":
        try:
            # /T also stops anything the app started. /F works even on a frozen app.
            result = subprocess.run(
                ["taskkill", "/PID", str(app.pid), "/T", "/F"], capture_output=True, timeout=20
            )
        except (OSError, subprocess.SubprocessError):
            return False
        return result.returncode == 0
    try:
        os.kill(app.pid, signal.SIGTERM)
        if _wait_until_gone(app, 5.0):
            return True
        os.kill(app.pid, signal.SIGKILL)  # frozen or ignoring us
    except OSError:
        return False
    return True


def _wait_until_gone(app: AppProcess, seconds: float) -> bool:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if not _is_running(app):
            return True
        time.sleep(0.25)
    return not _is_running(app)


def _clean_up(pid_path: Path, stop_path: Path) -> None:
    pid_path.unlink(missing_ok=True)
    stop_path.unlink(missing_ok=True)
