"""Stopping the app cleanly from another window (stop.bat).

How it works: while the app runs, it holds a lock on data/sharesathi.lock. The
operating system lets go of that lock when the app's process ends, even after a
crash, so "is the lock taken?" tells whether the app is running.

stop.bat creates data/stop.request. The running app sees that file within a
couple of seconds, deletes it, and shuts down on its own, so nothing is cut off
in the middle. If the app does not answer (it hung), the stop command ends the
process whose id is in data/sharesathi.pid. The app writes that file right
after it takes the lock, so while the lock is held the id belongs to the app
and not to some other program.

(Comparing program paths does not work for this on Windows: there, .venv's
python.exe only starts the real Python as a second process.)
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
from pathlib import Path
from typing import IO

log = logging.getLogger(__name__)

CHECK_EVERY = 2.0  # seconds between checks for the stop file
WAIT_FOR_CLEAN_EXIT = 20.0  # how long to wait for the app to stop on its own
WAIT_AFTER_FORCE = 8.0


class StopRequested(Exception):
    """stop.bat asked the app to shut down."""


class InstanceLock:
    """Lets only one copy of the app run, and tells stop.bat whether it runs."""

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

    def release(self) -> None:
        """Let go of the lock now, instead of whenever the operating system gets to it."""
        handle, self._file = self._file, None
        if handle is None:
            return
        try:
            if sys.platform == "win32":
                import msvcrt

                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl

                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        except OSError:
            pass  # closing the file below releases it anyway
        finally:
            handle.close()


def app_is_running(lock_path: Path) -> bool:
    """True while a copy of the app holds the lock."""
    if not lock_path.exists():
        return False  # the app creates the file when it starts
    probe = InstanceLock(lock_path)
    if probe.acquire():
        probe.release()
        return False
    return True


# ---------- used by the running app ----------


def write_pid_file(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps({"pid": os.getpid()}), encoding="utf-8")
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


def request_stop(lock_path: Path, pid_path: Path, stop_path: Path) -> int:
    """Stop the running app. Returns the exit code for stop.bat."""
    if not app_is_running(lock_path):
        print("Share Sathi chal nahi raha. Kuch band karne ki zaroorat nahi.")
        _clean_up(pid_path, stop_path)
        return 0

    print("Share Sathi ko band karne ko kaha ja raha hai...")
    try:
        stop_path.write_text("stop", encoding="utf-8")
    except OSError as exc:
        print(f"Stop file nahi bana paye: {exc}")
        return 1

    if _wait_until_stopped(lock_path, WAIT_FOR_CLEAN_EXIT):
        print("Share Sathi band ho gaya. Telegram par messages ab nahi aayenge.")
        _clean_up(pid_path, stop_path)
        return 0

    print("App jawab nahi de raha, isliye use rokna pad raha hai...")
    stop_path.unlink(missing_ok=True)
    pid = _read_pid(pid_path)
    # Check the lock again just before: if the app has ended in the meantime,
    # its process id may already belong to another program.
    if pid is not None and app_is_running(lock_path):
        _force_stop(pid, lock_path)
    if _wait_until_stopped(lock_path, WAIT_AFTER_FORCE):
        print("Share Sathi band ho gaya.")
        _clean_up(pid_path, stop_path)
        return 0
    print(
        "Band nahi kar paye. Share Sathi wali kaali window khud band kar do, "
        "ya usme Ctrl+C dabao."
    )
    return 1


def _read_pid(path: Path) -> int | None:
    try:
        pid = json.loads(path.read_text(encoding="utf-8")).get("pid")
    except (OSError, ValueError, AttributeError):
        return None
    return pid if isinstance(pid, int) and pid > 0 else None


def _force_stop(pid: int, lock_path: Path) -> None:
    """End the app's process when it does not shut down on its own."""
    if sys.platform == "win32":
        try:
            # /T also stops anything the app started. /F works even on a frozen app.
            subprocess.run(
                ["taskkill", "/PID", str(pid), "/T", "/F"],
                capture_output=True,
                timeout=20,
                check=False,
            )
        except (OSError, subprocess.SubprocessError):
            pass
        return
    try:
        os.kill(pid, signal.SIGTERM)
        if not _wait_until_stopped(lock_path, 5.0):
            os.kill(pid, signal.SIGKILL)  # frozen or ignoring us
    except OSError:
        pass


def _wait_until_stopped(lock_path: Path, seconds: float) -> bool:
    deadline = time.monotonic() + seconds
    while app_is_running(lock_path):
        if time.monotonic() >= deadline:
            return False
        time.sleep(0.25)
    return True


def _clean_up(pid_path: Path, stop_path: Path) -> None:
    pid_path.unlink(missing_ok=True)
    stop_path.unlink(missing_ok=True)
