"""start.bat and stop.bat themselves, on Windows only.

They use the .venv in the project folder, the same one start.bat makes, so these
tests run only where it exists, as in CI.
"""

from __future__ import annotations

import subprocess
import sys

import pytest

from sharesathi.stopper import InstanceLock

from .helpers import REPO, app_env, write_paired_config

pytestmark = pytest.mark.skipif(
    sys.platform != "win32" or not (REPO / ".venv" / "Scripts" / "python.exe").exists(),
    reason="needs Windows and the project's .venv",
)


def _batch(name: str, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    """Run a .bat file to the end. Its stdin is empty, so `pause` does not wait."""
    return subprocess.run(
        ["cmd", "/c", str(REPO / name)],
        cwd=REPO,
        env=env,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=300,
        check=False,
    )


def test_start_bat_then_stop_bat(tmp_path, telegram, background):
    data = tmp_path / "data"
    write_paired_config(data)
    env = app_env(data, telegram.url)
    start = background(["cmd", "/c", str(REPO / "start.bat")], env)
    start.wait_for_message(telegram, "Share Sathi chalu ho gaya", timeout=300)

    stop = _batch("stop.bat", env)

    assert stop.returncode == 0, stop.stdout + stop.stderr
    assert "band ho gaya" in stop.stdout, stop.stdout
    # start.bat ends with exit code 0, so its window closes by itself.
    assert start.process.wait(timeout=60) == 0, start.output()


def test_start_bat_keeps_its_window_open_when_already_running(tmp_path):
    data = tmp_path / "data"
    write_paired_config(data)
    lock = InstanceLock(data / "sharesathi.lock")
    assert lock.acquire()  # as if the app were running in another window
    try:
        result = _batch("start.bat", app_env(data))
    finally:
        lock.release()

    assert "pehle se chal raha hai" in result.stdout, result.stdout + result.stderr
    assert "Press any key" in result.stdout  # pause ran: the window waits for a key
