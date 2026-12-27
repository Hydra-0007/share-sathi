"""start.bat, stop.bat and the autostart files themselves, on Windows only.

They use the .venv in the project folder, the same one start.bat makes, so these
tests run only where it exists, as in CI.
"""

from __future__ import annotations

import os
import subprocess
import sys

import pytest

from sharesathi import autostart
from sharesathi.stopper import InstanceLock

from .helpers import REPO, app_env, run_sharesathi, write_paired_config

pytestmark = pytest.mark.skipif(
    sys.platform != "win32" or not (REPO / ".venv" / "Scripts" / "python.exe").exists(),
    reason="needs Windows and the project's .venv",
)


def _batch(name: str, env: dict[str, str], typed: str = "") -> subprocess.CompletedProcess[str]:
    """Run a .bat file to the end. Its input ends after `typed`, so `pause` does not wait."""
    return subprocess.run(
        ["cmd", "/c", str(REPO / name)],
        cwd=REPO,
        env=env,
        input=typed,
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


def test_pythonw_runs_the_app_in_the_background(tmp_path, telegram, background):
    """The way the autostart task starts the app: no window, nothing asked."""
    data = tmp_path / "data"
    write_paired_config(data)
    env = app_env(data, telegram.url)
    pythonw = REPO / ".venv" / "Scripts" / "pythonw.exe"
    app = background([str(pythonw), "-m", "sharesathi", "--background"], env)
    app.wait_for_message(telegram, "Share Sathi chalu ho gaya", timeout=300)

    stop = _batch("stop.bat", env)

    assert stop.returncode == 0, stop.stdout + stop.stderr
    assert "band ho gaya" in stop.stdout, stop.stdout
    assert app.process.wait(timeout=60) == 0, app.output()


@pytest.mark.skipif(
    os.environ.get("GITHUB_ACTIONS") != "true",
    reason="changes this computer's scheduled tasks and power settings, so it runs only in CI",
)
def test_start_bat_sets_up_autostart_and_autostart_off_bat_removes_it(tmp_path):
    data = tmp_path / "data"
    write_paired_config(data)
    env = app_env(data)
    del env["SHARESATHI_AUTOSTART"]  # this test adds the real task
    before = autostart.read_wake_timers()
    assert before is not None
    # As if the app ran already, so start.bat does not start it with the task. That
    # copy would use the project's own data folder, not this test's.
    lock = InstanceLock(data / "sharesathi.lock")
    assert lock.acquire()
    try:
        start = _batch("start.bat", env, typed="h\n")  # h: the wake test too

        assert start.returncode == 0, start.stdout + start.stderr
        assert "background me chalta rahega" in start.stdout, start.stdout
        assert "pehle se chal raha hai, aur chalta rahega" in start.stdout, start.stdout
        assert "baje chalega" in start.stdout, start.stdout  # the wake test
        task = autostart._schtasks("/query", "/tn", autostart.TASK_NAME, "/xml")
        assert task.returncode == 0, task.stdout + task.stderr
        assert "<WakeToRun>true</WakeToRun>" in task.stdout, task.stdout
        assert "<LogonTrigger>" in task.stdout and "<CalendarTrigger>" in task.stdout, task.stdout
        assert "--background" in task.stdout, task.stdout
        test_task = autostart._schtasks("/query", "/tn", autostart.TEST_TASK_NAME, "/xml")
        assert test_task.returncode == 0, test_task.stdout + test_task.stderr
        assert "--wake-test" in test_task.stdout, test_task.stdout
        now = autostart.read_wake_timers()
        assert now is not None and now[1:] == (1, 1), start.stdout

        again = _batch("start.bat", env)  # nothing to ask or explain the second time

        assert again.returncode == 0, again.stdout + again.stderr
        assert "pehle se chal raha hai, aur chalta rahega" in again.stdout, again.stdout
        assert "background me chalta rahega" not in again.stdout, again.stdout
        assert "Test karna hai" not in again.stdout, again.stdout

        lock.release()  # the app "stopped", so autostart_off.bat finds nothing to stop
        off = _batch("autostart_off.bat", env)

        assert off.returncode == 0, off.stdout + off.stderr
        assert "Autostart band ho gaya" in off.stdout, off.stdout
        assert autostart._schtasks("/query", "/tn", autostart.TASK_NAME).returncode != 0
        assert autostart._schtasks("/query", "/tn", autostart.TEST_TASK_NAME).returncode != 0
        assert autostart.read_wake_timers() == before
    finally:
        lock.release()
        run_sharesathi("--autostart", "off", env=env)  # never leave the tasks behind
