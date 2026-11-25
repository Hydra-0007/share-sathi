"""The real app in its own process: stopping it the way stop.bat does, a second copy, a crash."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time

from sharesathi import stopper

from .helpers import REPO, app_env, run_sharesathi, write_paired_config

# Takes the lock and writes the pid file like the app, then hangs and never
# looks at stop.request.
HUNG_APP = """
import sys, time
from pathlib import Path
from sharesathi.stopper import InstanceLock, write_pid_file
data = Path(sys.argv[1])
lock = InstanceLock(data / "sharesathi.lock")
assert lock.acquire()
write_pid_file(data / "sharesathi.pid")
time.sleep(300)
"""


def test_stop_command_ends_the_running_app(tmp_path, telegram, background):
    data = tmp_path / "data"
    write_paired_config(data)
    env = app_env(data, telegram.url)
    app = background([sys.executable, "-m", "sharesathi"], env)
    app.wait_for_message(telegram, "Share Sathi chalu ho gaya", timeout=60)

    stop = run_sharesathi("--stop", env=env)

    assert stop.returncode == 0, stop.stdout + stop.stderr
    assert "band ho gaya" in stop.stdout, stop.stdout
    assert app.process.wait(timeout=30) == 0, app.output()
    assert not (data / "sharesathi.pid").exists()


def test_stop_command_when_the_app_is_not_running(tmp_path):
    data = tmp_path / "data"
    data.mkdir()

    stop = run_sharesathi("--stop", env=app_env(data))

    assert stop.returncode == 0, stop.stdout + stop.stderr
    assert "chal nahi raha" in stop.stdout


def test_stop_command_leaves_other_programs_alone(tmp_path, background):
    """After a crash, the pid file may hold an id that now belongs to another program."""
    data = tmp_path / "data"
    data.mkdir()
    other = background([sys.executable, "-c", "import time; time.sleep(300)"], dict(os.environ))
    (data / "sharesathi.lock").touch()  # left behind by the crashed app, but not locked
    (data / "sharesathi.pid").write_text(json.dumps({"pid": other.process.pid}), encoding="utf-8")

    stop = run_sharesathi("--stop", env=app_env(data))

    assert stop.returncode == 0, stop.stdout + stop.stderr
    assert "chal nahi raha" in stop.stdout
    assert other.process.poll() is None  # still running
    assert not (data / "sharesathi.pid").exists()


def test_hung_app_is_stopped_by_force(tmp_path, background, monkeypatch, capsys):
    data = tmp_path / "data"
    data.mkdir()
    hung = background([sys.executable, "-c", HUNG_APP, str(data)], dict(os.environ))
    lock_path, pid_path = data / "sharesathi.lock", data / "sharesathi.pid"
    deadline = time.monotonic() + 30
    while not (pid_path.exists() and stopper.app_is_running(lock_path)):
        assert hung.process.poll() is None, hung.output()
        assert time.monotonic() < deadline, "the hung app did not start"
        time.sleep(0.1)
    monkeypatch.setattr(stopper, "WAIT_FOR_CLEAN_EXIT", 1.0)

    code = stopper.request_stop(lock_path, pid_path, data / "stop.request")

    assert code == 0, capsys.readouterr().out
    assert "rokna pad raha hai" in capsys.readouterr().out
    hung.process.wait(timeout=15)
    assert not stopper.app_is_running(lock_path)


def test_second_copy_says_it_is_already_running(tmp_path):
    data = tmp_path / "data"
    write_paired_config(data)
    lock = stopper.InstanceLock(data / "sharesathi.lock")
    assert lock.acquire()  # as if the app were running in another window
    try:
        result = run_sharesathi(env=app_env(data))
    finally:
        lock.release()

    assert result.returncode == 3, result.stdout + result.stderr  # start.bat pauses on 3
    assert "pehle se chal raha hai" in result.stdout


def test_crash_is_written_to_the_log_file(tmp_path):
    data = tmp_path / "data"
    write_paired_config(data)
    crashing_app = (
        "import sys, sharesathi.__main__ as app\n"
        "async def crash(*args):\n"
        "    raise RuntimeError('test crash')\n"
        "app.run = crash\n"
        "sys.exit(app.main([]))\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", crashing_app],
        cwd=REPO,
        env=app_env(data),
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )

    assert result.returncode == 1, result.stdout + result.stderr  # start.bat shows "App ruk gaya"
    log_text = (data / "sharesathi.log").read_text(encoding="utf-8")
    assert "Share Sathi stopped because of an unexpected error" in log_text
    assert "RuntimeError: test crash" in log_text
    assert not (data / "sharesathi.pid").exists()


def test_app_is_running_follows_the_lock(tmp_path):
    lock_path = tmp_path / "sharesathi.lock"
    assert not stopper.app_is_running(lock_path)  # no file yet

    lock = stopper.InstanceLock(lock_path)
    assert lock.acquire()
    assert stopper.app_is_running(lock_path)
    assert not stopper.InstanceLock(lock_path).acquire()  # a second copy cannot start

    lock.release()
    assert not stopper.app_is_running(lock_path)
