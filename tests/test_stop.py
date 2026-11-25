"""Starting the real app and stopping it the way stop.bat does."""

from __future__ import annotations

import sys

from .helpers import app_env, run_sharesathi, write_paired_config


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
