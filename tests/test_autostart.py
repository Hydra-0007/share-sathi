"""Autostart: the first-time setup, the Task Scheduler tasks, the app in the
background, and the wake test.

Adding the real tasks on Windows is tested in test_windows_scripts.py.
"""

from __future__ import annotations

import json
import re
import sys
import time
import xml.etree.ElementTree as ET
from datetime import date
from pathlib import PureWindowsPath

import pytest

from sharesathi import autostart
from sharesathi.__main__ import main
from sharesathi.stopper import InstanceLock
from sharesathi.store import Store

from .helpers import CHAT_ID, REPO, TOKEN, app_env, ist, run_sharesathi, write_paired_config

NS = {"t": autostart.TASK_NS}
USER = "S-1-5-21-1111111111-2222222222-3333333333-1001"
PROJECT = PureWindowsPath(r"C:\Users\Asha & Ravi\share sathi")
PYTHONW = PROJECT / ".venv" / "Scripts" / "pythonw.exe"


def parse(xml: str) -> ET.Element:
    assert xml.startswith('<?xml version="1.0" encoding="UTF-16"?>')
    return ET.fromstring(xml.encode("utf-16"))  # the way autostart.py saves it for schtasks


def text(task: ET.Element, path: str) -> str | None:
    found = task.find(path, NS)
    return None if found is None else found.text


def test_app_task():
    task = parse(autostart.app_task_xml(USER, PYTHONW, PROJECT, date(2026, 11, 25)))  # type: ignore[arg-type]

    assert text(task, "t:Triggers/t:LogonTrigger/t:UserId") == USER
    weekly = "t:Triggers/t:CalendarTrigger"
    assert text(task, f"{weekly}/t:StartBoundary") == "2026-11-25T08:30:00+05:30"
    days = task.find(f"{weekly}/t:ScheduleByWeek/t:DaysOfWeek", NS)
    assert days is not None
    assert [day.tag.split("}")[1] for day in days] == ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday"]
    assert text(task, "t:Principals/t:Principal/t:UserId") == USER
    assert text(task, "t:Principals/t:Principal/t:LogonType") == "InteractiveToken"
    found = task.find("t:Settings", NS)
    assert found is not None
    settings = {child.tag.split("}")[1]: child.text for child in found}
    assert settings["WakeToRun"] == "true"
    assert settings["DisallowStartIfOnBatteries"] == "false"  # on battery too
    assert settings["StopIfGoingOnBatteries"] == "false"
    assert settings["ExecutionTimeLimit"] == "PT0S"  # never stopped after 3 days
    assert settings["MultipleInstancesPolicy"] == "Parallel"  # the 8:30 run wakes the computer even then
    assert settings["StartWhenAvailable"] == "true"
    assert "DeleteExpiredTaskAfter" not in settings
    assert text(task, "t:Actions/t:Exec/t:Command") == rf'"{PYTHONW}"'
    assert text(task, "t:Actions/t:Exec/t:Arguments") == "-m sharesathi --background"
    assert text(task, "t:Actions/t:Exec/t:WorkingDirectory") == str(PROJECT)


def test_wake_test_task():
    task = parse(autostart.wake_test_task_xml(USER, PYTHONW, PROJECT, ist(2026, 11, 25, 22, 4)))  # type: ignore[arg-type]

    assert text(task, "t:Triggers/t:TimeTrigger/t:StartBoundary") == "2026-11-25T22:04:00+05:30"
    assert text(task, "t:Triggers/t:TimeTrigger/t:EndBoundary") == "2026-11-25T22:34:00+05:30"
    assert text(task, "t:Settings/t:WakeToRun") == "true"
    assert text(task, "t:Settings/t:StartWhenAvailable") == "false"  # no test message hours later
    assert text(task, "t:Settings/t:DeleteExpiredTaskAfter") == "PT0S"  # Windows removes it after
    assert text(task, "t:Actions/t:Exec/t:Arguments") == "-m sharesathi --wake-test"


@pytest.mark.parametrize(
    ("now", "first"),
    [
        (ist(2026, 11, 25, 7, 0), date(2026, 11, 25)),
        (ist(2026, 11, 25, 8, 30), date(2026, 11, 26)),
        (ist(2026, 11, 25, 23, 0), date(2026, 11, 26)),
    ],
)
def test_first_wake_is_never_in_the_past(now, first):
    assert autostart.first_wake(now) == first


@pytest.mark.skipif(sys.platform == "win32", reason="the message for other systems")
@pytest.mark.parametrize("switch", ["on", "off"])
def test_autostart_is_only_for_windows(tmp_path, switch):
    result = run_sharesathi("--autostart", switch, env=app_env(tmp_path / "data"))

    assert result.returncode == 1, result.stdout + result.stderr
    assert "sirf Windows par" in result.stdout


def test_stop_says_when_autostart_brings_the_app_back(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("SHARESATHI_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setattr(autostart, "is_on", lambda: True)

    assert main(["--stop"]) == 0

    out = capsys.readouterr().out
    assert "chal nahi raha" in out
    assert "agli subah 8:30 baje" in out and "autostart_off.bat" in out


# ---------- start.bat's first step (python -m sharesathi --setup) ----------


def test_setup_does_nothing_once_done(tmp_path):
    data = tmp_path / "data"
    write_paired_config(data)

    result = run_sharesathi("--setup", env=app_env(data))  # no Telegram server: it must not call one

    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout == ""


def test_setup_connects_telegram_then_ends(tmp_path, telegram, background):
    data = tmp_path / "data"
    data.mkdir()
    # The token was pasted already, but Telegram is not connected yet.
    (data / "telegram.json").write_text(json.dumps({"token": TOKEN}), encoding="utf-8")
    setup = background([sys.executable, "-m", "sharesathi", "--setup"], app_env(data, telegram.url))
    deadline = time.monotonic() + 60
    while not (found := re.search(r"/start (\d{6})", setup.output())):
        assert setup.process.poll() is None, setup.output()
        assert time.monotonic() < deadline, f"no pairing code shown:\n{setup.output()}"
        time.sleep(0.2)

    telegram.user_sends(f"/start {found.group(1)}")

    assert setup.process.wait(timeout=60) == 0, setup.output()  # start.bat goes on to autostart
    assert telegram.wait_for("Jud gaya", 5)
    assert json.loads((data / "telegram.json").read_text(encoding="utf-8"))["chat_id"] == CHAT_ID
    # The app in the background starts after this message, so it does not answer it again.
    assert Store(data / "sharesathi.db").get_meta("telegram_offset") == "2"


# ---------- the app in the background (python -m sharesathi --background) ----------

# Like pythonw.exe, which the autostart task uses: no console, so no stdin, stdout or stderr.
WITHOUT_CONSOLE = """
import sys
sys.stdin = sys.stdout = sys.stderr = None
from sharesathi.__main__ import main
raise SystemExit(main(["--background"]))
"""


def test_background_app_runs_without_a_console(tmp_path, telegram, background):
    data = tmp_path / "data"
    write_paired_config(data)
    env = app_env(data, telegram.url)
    app = background([sys.executable, "-c", WITHOUT_CONSOLE], env)
    app.wait_for_message(telegram, "Share Sathi chalu ho gaya", timeout=60)

    stop = run_sharesathi("--stop", env=env)

    assert stop.returncode == 0, stop.stdout + stop.stderr
    assert app.process.wait(timeout=30) == 0, app.output()
    assert "starting in the background" in (data / "sharesathi.log").read_text(encoding="utf-8")


def test_background_copy_ends_quietly_when_the_app_runs(tmp_path):
    data = tmp_path / "data"
    write_paired_config(data)
    lock = InstanceLock(data / "sharesathi.lock")
    assert lock.acquire()  # as if the app were running
    try:
        result = run_sharesathi("--background", env=app_env(data))
    finally:
        lock.release()

    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout == ""


def test_background_app_needs_the_telegram_setup(tmp_path):
    data = tmp_path / "data"  # no telegram.json: the app must not wait for a token

    result = run_sharesathi("--background", env=app_env(data))

    assert result.returncode == 1, result.stdout + result.stderr
    assert "Run start.bat once" in (data / "sharesathi.log").read_text(encoding="utf-8")


# ---------- the wake test (python -m sharesathi --wake-test) ----------


def test_wake_test_sends_a_message(tmp_path, telegram):
    data = tmp_path / "data"
    write_paired_config(data)

    result = run_sharesathi("--wake-test", env=app_env(data, telegram.url))

    assert result.returncode == 0, result.stdout + result.stderr
    assert telegram.wait_for("Wake test", 5)
    assert "Test message sent" in (data / "wake-test.log").read_text(encoding="utf-8")


def test_wake_test_without_the_telegram_setup(tmp_path):
    data = tmp_path / "data"

    result = run_sharesathi("--wake-test", env=app_env(data))

    assert result.returncode == 1, result.stdout + result.stderr
    assert "not set up" in (data / "wake-test.log").read_text(encoding="utf-8")


def test_batch_files_use_crlf():
    for name in ("start.bat", "stop.bat", "autostart_off.bat"):
        raw = (REPO / name).read_bytes()
        assert raw.count(b"\r\n") == raw.count(b"\n"), name
