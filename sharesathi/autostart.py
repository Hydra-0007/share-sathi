"""Autostart on Windows: the second half of start.bat, and autostart_off.bat.

After the first-time setup, start.bat adds the task "Share Sathi" to Windows
Task Scheduler and starts the app with it, so the app runs in the background
from then on. The task starts the app without a window:
- when you log in to Windows, so the app runs again after a restart
- at 8:30 AM from Monday to Friday, and it wakes the computer from Sleep for that

The task starts the app even when it runs already. That second copy sees the
lock and ends at once, so then the 8:30 run only wakes the computer and the
running app carries on. The app keeps the computer awake while it has work
(awake.py).

Windows wakes a computer for a task only while the power setting "Allow wake
timers" is on, so start.bat turns it on, on charger and on battery.
autostart_off.bat removes the task, puts that setting back the way it was, and
stops the app. Running start.bat again sets everything up again.

A computer that is shut down cannot be woken like this. Sleep works, and on
most computers Hibernate too.
"""

from __future__ import annotations

import asyncio
import csv
import ctypes
import json
import logging
import os
import subprocess
import sys
import time
import uuid
import xml.etree.ElementTree as ET
from collections.abc import Callable
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx

from . import messages
from .awake import WAKE_AT, kept_awake
from .config import PROJECT_DIR, Settings
from .market_hours import IST, now_ist
from .stopper import app_is_running, request_stop
from .telegram_api import TelegramApi, TelegramError, TelegramTokenError
from .telegram_setup import load

log = logging.getLogger(__name__)

TASK_NAME = "Share Sathi"
TEST_TASK_NAME = "Share Sathi wake test"
TASK_NS = "http://schemas.microsoft.com/windows/2004/02/mit/task"
WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday")
TEST_AFTER = timedelta(minutes=3)
TEST_TRIES_FOR = 300.0  # seconds: after waking up, the WiFi can take a while to connect
TEST_RETRY_EVERY = 10.0
START_WAIT = 60.0  # seconds for the app to start in the background
DISABLED = 2  # exit code when SHARESATHI_AUTOSTART=0: start.bat then runs the app in its window

# "Allow wake timers" in Power Options. Its values: 0 off, 1 on, 2 only important timers.
SLEEP_GROUP = "238c9fa8-0aad-41ed-83f4-97be242c8f20"
WAKE_TIMERS = "bd3b718a-0680-4d9d-8ab2-e1d2b4ac806d"
WAKE_TIMERS_ON = 1

WAKE_TIME = f"{WAKE_AT.hour}:{WAKE_AT.minute:02d}"
SETTING_PATH = (
    "Control Panel → Power Options → Change plan settings → Change advanced power settings"
    " → Sleep → Allow wake timers"
)
ON_TEXT = f"""
Share Sathi ab background me chalta rahega. start.bat dobara chalane ki zaroorat nahi:
- Laptop restart ho to login karte hi Share Sathi apne aap chalega, bina kaali window ke.
- Monday se Friday subah {WAKE_TIME} baje laptop Sleep me ho to Windows use jagayega, aur app chalega.
- Raat ko laptop Sleep karo, Shut down nahi. Shut down kiya laptop apne aap on nahi hota.
- Laptop bag me rakhna ho to pehle Shut down karo. Sleep wala laptop bag me bhi jaag jayega.
- Abhi ke liye band karna ho to stop.bat. Hamesha ke liye band karna ho to autostart_off.bat.
"""
NOT_STARTED_TEXT = (
    "Share Sathi background me chalu nahi hua. Ab ye isi window me chalega.\n"
    r"Wajah data\sharesathi.log me ho sakti hai."
)
WAKE_TIMERS_BY_HAND = (
    '"Allow wake timers" setting nahi badal paye. Iske bina laptop time par nahi jaagega. Ise khud chalu karo:\n'
    f"{SETTING_PATH} → On battery aur Plugged in, dono par Enable."
)
MODERN_STANDBY_TEXT = (
    '\nDhyan do: is laptop me "Modern Standby" wala sleep hai. Aise kuch laptop timer se nahi jaagte,\n'
    "ya jaag kar internet se nahi judte. Isliye neeche wala test zaroor karo."
)
TEST_QUESTION = (
    "\nTest karna hai? Laptop 3 minute baad apne aap jaagega aur Telegram par test message bhejega.\n"
    "Test ke liye h likh kar Enter dabao. Nahi karna ho to sirf Enter dabao."
)
TEST_STEPS = """
Test {at} baje chalega. Ab laptop ko Sleep karo: Start → Power → Sleep.
{at} ke 2 minute baad phone par Telegram dekho:
- "Wake test" message aaya: laptop time par jaagta hai. Subah {wake} wala wake bhi chalega.
- Message nahi aaya: README me "Subah laptop apne aap nahi jaaga" dekho.
"""


# ---------- start.bat: autostart on ----------


def turn_on(settings: Settings, ask: Callable[[str], str] = input) -> int:
    """Add or refresh the autostart task, and make sure the app runs in the background.

    The exit code is 0 when the app runs in the background. Otherwise start.bat runs
    it in its own window, as before.
    """
    if sys.platform != "win32":
        print("Autostart sirf Windows par chalta hai.")
        return 1
    if not settings.autostart:
        return DISABLED
    config = load(settings.telegram_file)
    if config is None or config.chat_id is None:
        print("Pehle Telegram setup poora karo: start.bat chalao.")
        return 1
    pythonw = Path(sys.executable).with_name("pythonw.exe")  # Python without a window
    if not pythonw.exists():
        print(f"{pythonw} nahi mila.")
        return 1
    first_time = not is_on()
    user = _windows_user()
    # Made again every time, so the task follows the folder if it was moved.
    xml = app_task_xml(user, pythonw, PROJECT_DIR, first_wake(now_ist()))
    if not _create_task(TASK_NAME, xml, settings.data_dir):
        return 1
    wake_timers = _turn_on_wake_timers(settings.autostart_file)
    if first_time:
        print(ON_TEXT)
    if wake_timers or first_time:
        print(wake_timers or '"Allow wake timers" setting pehle se chalu hai.')
    if app_is_running(settings.lock_path):
        print("Share Sathi pehle se chal raha hai, aur chalta rahega.")
    elif not _start_in_background(settings):
        print(NOT_STARTED_TEXT)
        return 1
    else:
        print('Share Sathi background me chalu ho gaya. Telegram par "chalu ho gaya" message aayega.')
    if first_time:
        if _has_modern_standby():
            print(MODERN_STANDBY_TEXT)
        _offer_wake_test(settings, user, pythonw, ask)
    return 0


def is_on() -> bool:
    """True when the autostart task is in Task Scheduler."""
    return sys.platform == "win32" and _schtasks("/query", "/tn", TASK_NAME).returncode == 0


def _start_in_background(settings: Settings) -> bool:
    """Start the app with the task, the same way as at login. True once it runs."""
    if _schtasks("/run", "/tn", TASK_NAME).returncode != 0:
        return False
    deadline = time.monotonic() + START_WAIT
    while not app_is_running(settings.lock_path):
        if time.monotonic() > deadline:
            return False
        time.sleep(0.5)
    return True


def _offer_wake_test(settings: Settings, user: str, pythonw: Path, ask: Callable[[str], str]) -> None:
    print(TEST_QUESTION)
    try:
        answer = ask("> ").strip().lower()
    except EOFError:
        answer = ""
    if answer not in ("h", "ha", "haan", "y", "yes"):
        return
    at = (now_ist() + TEST_AFTER).replace(second=0, microsecond=0) + timedelta(minutes=1)
    if _create_task(TEST_TASK_NAME, wake_test_task_xml(user, pythonw, PROJECT_DIR, at), settings.data_dir):
        print(TEST_STEPS.format(at=messages.clock(at), wake=WAKE_TIME))


def _turn_on_wake_timers(saved: Path) -> str | None:
    """Turn on "Allow wake timers". Returns what to tell you, or None if it was on already."""
    current = read_wake_timers()
    if current is None:
        return WAKE_TIMERS_BY_HAND
    scheme, ac, dc = current
    if not saved.exists():  # keep what it was before start.bat first changed it
        _write_json(saved, {"scheme": scheme, "ac": ac, "dc": dc})
    if ac == dc == WAKE_TIMERS_ON:
        return None
    if not write_wake_timers(scheme, WAKE_TIMERS_ON, WAKE_TIMERS_ON):
        return WAKE_TIMERS_BY_HAND
    return (
        '"Allow wake timers" setting chalu kar di, charger aur battery dono par.\n'
        "autostart_off.bat ise wapas pehle jaisa kar dega."
    )


# ---------- autostart_off.bat ----------


def turn_off(settings: Settings) -> int:
    """Remove the autostart tasks, put the wake timers setting back, and stop the app."""
    if sys.platform != "win32":
        print("Autostart sirf Windows par chalta hai.")
        return 1
    found = _delete_task(TASK_NAME)
    test_found = _delete_task(TEST_TASK_NAME)
    if found is None or test_found is None:
        return 1
    print("Autostart band ho gaya." if found else "Autostart pehle se band tha.")
    restored = _restore_wake_timers(settings.autostart_file)
    if restored is True:
        print('"Allow wake timers" setting wapas pehle jaisi kar di.')
    elif restored is False:
        print(f'"Allow wake timers" setting wapas nahi badal paye. Chaho to khud badlo: {SETTING_PATH}.')
    code = request_stop(settings.lock_path, settings.pid_path, settings.stop_request_path)
    print("Share Sathi dobara chalana ho to start.bat chalao. Wo autostart bhi wapas chalu kar dega.")
    return code


def _restore_wake_timers(saved: Path) -> bool | None:
    """True if put back, False if that failed, None if start.bat saved nothing."""
    try:
        raw = json.loads(saved.read_text(encoding="utf-8"))
        scheme, ac, dc = str(raw["scheme"]), int(raw["ac"]), int(raw["dc"])
    except (OSError, ValueError, KeyError, TypeError):
        return None
    if not write_wake_timers(scheme, ac, dc):
        return False
    saved.unlink(missing_ok=True)
    return True


# ---------- the wake test (python -m sharesathi --wake-test) ----------


def wake_test(settings: Settings) -> int:
    """Run by the wake test task: send a Telegram message, so you know the computer woke up.

    What happened is written to data/wake-test.log.
    """
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    handler = logging.FileHandler(settings.data_dir / "wake-test.log", mode="w", encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s: %(message)s", "%Y-%m-%d %H:%M:%S"))
    log.addHandler(handler)
    log.setLevel(logging.INFO)
    try:
        config = load(settings.telegram_file)
        if config is None or config.chat_id is None:
            log.error("Telegram is not set up, so the test message has nowhere to go")
            return 1
        log.info("Wake test started")
        # Without this, Windows would put the computer back to sleep 2 minutes after it woke up.
        with kept_awake():
            sent = asyncio.run(_send_test_message(settings, config.token, config.chat_id))
        print("Test message bhej diya." if sent else r"Test message nahi gaya. data\wake-test.log dekho.")
        return 0 if sent else 1
    finally:
        log.removeHandler(handler)
        handler.close()


async def _send_test_message(settings: Settings, token: str, chat_id: int) -> bool:
    deadline = time.monotonic() + TEST_TRIES_FOR
    async with httpx.AsyncClient(timeout=httpx.Timeout(30.0, connect=10.0)) as http:
        api = TelegramApi(http, token, settings.telegram_api_url)
        while True:
            try:
                await api.send_message(chat_id, messages.wake_test(now_ist()))
            except TelegramTokenError:
                log.error("Telegram rejected the bot token")
                return False
            except TelegramError as exc:
                if time.monotonic() >= deadline:
                    log.error("Gave up, Telegram was not reachable: %s", exc)
                    return False
                log.info("Telegram not reachable yet (%s), trying again", exc)
                await asyncio.sleep(TEST_RETRY_EVERY)
                continue
            log.info("Test message sent")
            return True


# ---------- the tasks ----------


def first_wake(now: datetime) -> date:
    """The first day of the 8:30 runs: today if 8:30 is still ahead, else tomorrow.

    A start in the past could count as a missed run, and Windows would start it right away.
    """
    today = now.astimezone(IST).date()
    return today if now.astimezone(IST).time() < WAKE_AT else today + timedelta(days=1)


def app_task_xml(user: str, pythonw: Path, project: Path, first_day: date) -> str:
    """The task that starts the app at login, and at 8:30 AM on weekdays after waking the computer."""
    task, triggers, settings = _task(
        f"Share Sathi ko login par, aur Monday se Friday {WAKE_TIME} baje chalata hai. "
        "Laptop Sleep me ho to use jagata hai. Hatane ke liye autostart_off.bat chalao.",
        user,
    )
    logon = _el(triggers, "LogonTrigger")
    _el(logon, "Enabled", "true")
    _el(logon, "UserId", user)
    weekly = _el(triggers, "CalendarTrigger")
    # In India time, like the rest of the app, even if Windows is set to another time zone.
    _el(weekly, "StartBoundary", _task_time(datetime.combine(first_day, WAKE_AT, IST)))
    _el(weekly, "Enabled", "true")
    by_week = _el(weekly, "ScheduleByWeek")
    days = _el(by_week, "DaysOfWeek")
    for name in WEEKDAYS:
        _el(days, name)
    _el(by_week, "WeeksInterval", "1")
    # Parallel: a run while the app is running already must still start, to wake the
    # computer. The second copy of the app ends by itself.
    _settings(settings, instances="Parallel", start_when_available=True, time_limit="PT0S")
    _action(task, pythonw, "-m sharesathi --background", project)
    return _xml_text(task)


def wake_test_task_xml(user: str, pythonw: Path, project: Path, at: datetime) -> str:
    """A task that wakes the computer once at `at` and sends a test message. Windows deletes it after."""
    task, triggers, settings = _task(
        "Share Sathi ka ek baar ka wake test. Ye apne aap hat jata hai.", user
    )
    once = _el(triggers, "TimeTrigger")
    _el(once, "StartBoundary", _task_time(at))
    _el(once, "EndBoundary", _task_time(at + timedelta(minutes=30)))
    _el(once, "Enabled", "true")
    # Not started late: a test message hours later would only confuse.
    _settings(settings, instances="IgnoreNew", start_when_available=False, time_limit="PT10M", delete_after_end=True)
    _action(task, pythonw, "-m sharesathi --wake-test", project)
    return _xml_text(task)


def _task(description: str, user: str) -> tuple[ET.Element, ET.Element, ET.Element]:
    """A task without triggers, settings and actions yet. Returns it, its triggers and its settings."""
    task = ET.Element("Task", {"version": "1.2", "xmlns": TASK_NS})
    _el(_el(task, "RegistrationInfo"), "Description", description)
    triggers = _el(task, "Triggers")
    principal = _el(_el(task, "Principals"), "Principal", id="Author")
    _el(principal, "UserId", user)
    # Runs as you, in your Windows session, while you are logged in. No password needed.
    _el(principal, "LogonType", "InteractiveToken")
    _el(principal, "RunLevel", "LeastPrivilege")
    return task, triggers, _el(task, "Settings")


def _settings(
    parent: ET.Element,
    *,
    instances: str,
    start_when_available: bool,
    time_limit: str,
    delete_after_end: bool = False,
) -> None:
    _el(parent, "MultipleInstancesPolicy", instances)
    _el(parent, "DisallowStartIfOnBatteries", "false")  # run on battery too
    _el(parent, "StopIfGoingOnBatteries", "false")
    _el(parent, "AllowHardTerminate", "true")
    _el(parent, "StartWhenAvailable", "true" if start_when_available else "false")
    _el(parent, "RunOnlyIfNetworkAvailable", "false")  # the app waits for the internet itself
    idle = _el(parent, "IdleSettings")
    _el(idle, "StopOnIdleEnd", "false")
    _el(idle, "RestartOnIdle", "false")
    _el(parent, "AllowStartOnDemand", "true")
    _el(parent, "Enabled", "true")
    _el(parent, "Hidden", "false")
    _el(parent, "RunOnlyIfIdle", "false")
    _el(parent, "WakeToRun", "true")
    # PT0S is no limit. Windows' default would end the app after 3 days.
    _el(parent, "ExecutionTimeLimit", time_limit)
    if delete_after_end:
        _el(parent, "DeleteExpiredTaskAfter", "PT0S")


def _action(task: ET.Element, program: Path, arguments: str, folder: Path) -> None:
    run = _el(_el(task, "Actions", Context="Author"), "Exec")
    _el(run, "Command", f'"{program}"')  # quoted, for a folder name with spaces
    _el(run, "Arguments", arguments)
    _el(run, "WorkingDirectory", str(folder))  # never quoted: Windows does not accept that here


def _el(parent: ET.Element, tag: str, text: str | None = None, **attributes: str) -> ET.Element:
    child = ET.SubElement(parent, tag, attributes)
    if text is not None:
        child.text = text
    return child


def _task_time(moment: datetime) -> str:
    return moment.astimezone(IST).replace(microsecond=0).isoformat()


def _xml_text(task: ET.Element) -> str:
    return '<?xml version="1.0" encoding="UTF-16"?>\n' + ET.tostring(task, encoding="unicode")


# ---------- Windows: Task Scheduler ----------


def _schtasks(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["schtasks", *args],
        capture_output=True,
        text=True,
        encoding="oem",  # the console's code page, which schtasks writes in
        errors="replace",
        timeout=60,
        check=False,
    )


def _create_task(name: str, xml: str, folder: Path) -> bool:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "autostart-task.xml"
    path.write_text(xml, encoding="utf-16")  # what the XML says, and what schtasks reads
    try:
        result = _schtasks("/create", "/tn", name, "/xml", str(path), "/f")
    finally:
        path.unlink(missing_ok=True)
    if result.returncode == 0:
        return True
    print(f'Windows Task Scheduler me "{name}" task nahi ban paya:')
    print((result.stderr or result.stdout).strip())
    if not _is_admin():
        print('Autostart ke liye start.bat par right-click karke "Run as administrator" chuno.')
    return False


def _delete_task(name: str) -> bool | None:
    """True if the task was removed, False if there was none, None if removing failed."""
    if _schtasks("/query", "/tn", name).returncode != 0:
        return False
    result = _schtasks("/delete", "/tn", name, "/f")
    if result.returncode == 0:
        return True
    print(f'Windows Task Scheduler se "{name}" task nahi hata paye:')
    print((result.stderr or result.stdout).strip())
    if not _is_admin():
        print('autostart_off.bat par right-click karke "Run as administrator" chuno, aur dobara koshish karo.')
    return None


def _windows_user() -> str:
    """Your Windows account, as its SID (S-1-5-21-...), or as DOMAIN\\name if whoami fails."""
    try:
        result = subprocess.run(
            ["whoami", "/user", "/fo", "csv", "/nh"],
            capture_output=True,
            text=True,
            encoding="oem",
            errors="replace",
            timeout=30,
            check=False,
        )
        for row in csv.reader(line for line in result.stdout.splitlines() if line.strip()):
            if row and row[-1].strip().startswith("S-1-"):
                return row[-1].strip()
    except (OSError, subprocess.SubprocessError):
        pass
    return f"{os.environ.get('USERDOMAIN', '')}\\{os.environ.get('USERNAME', '')}"


def _is_admin() -> bool:
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())  # type: ignore[attr-defined]
    except (AttributeError, OSError):
        return False


# ---------- Windows: power settings ----------


class _Guid(ctypes.Structure):
    _fields_ = [
        ("data1", ctypes.c_uint32),
        ("data2", ctypes.c_uint16),
        ("data3", ctypes.c_uint16),
        ("data4", ctypes.c_ubyte * 8),
    ]

    @classmethod
    def parse(cls, text: str) -> _Guid:
        return cls.from_buffer_copy(uuid.UUID(text).bytes_le)

    def text(self) -> str:
        return str(uuid.UUID(bytes_le=bytes(self)))


class _PowerCapabilities(ctypes.Structure):
    """SYSTEM_POWER_CAPABILITIES (76 bytes), named up to AoAc."""

    _fields_ = [
        (name, ctypes.c_ubyte)
        for name in (
            "PowerButtonPresent", "SleepButtonPresent", "LidPresent", "SystemS1", "SystemS2",
            "SystemS3", "SystemS4", "SystemS5", "HiberFilePresent", "FullWake", "VideoDimPresent",
            "ApmPresent", "UpsPresent", "ThermalControl", "ProcessorThrottle",
            "ProcessorMinThrottle", "ProcessorMaxThrottle", "FastSystemS4", "Hiberboot",
            "WakeAlarmPresent", "AoAc",
        )
    ] + [("rest", ctypes.c_ubyte * 55)]


def _powrprof() -> Any:
    return ctypes.WinDLL("powrprof")  # type: ignore[attr-defined]


def _active_scheme(powrprof: Any) -> _Guid | None:
    """The active power plan."""
    found = ctypes.POINTER(_Guid)()
    if powrprof.PowerGetActiveScheme(None, ctypes.byref(found)) != 0:
        return None
    try:
        return _Guid.from_buffer_copy(found.contents)
    finally:
        ctypes.windll.kernel32.LocalFree(found)  # type: ignore[attr-defined]


def read_wake_timers() -> tuple[str, int, int] | None:
    """The active power plan, and its "Allow wake timers" values on charger and on battery."""
    if sys.platform != "win32":
        return None
    powrprof = _powrprof()
    scheme = _active_scheme(powrprof)
    if scheme is None:
        return None
    group, setting = _Guid.parse(SLEEP_GROUP), _Guid.parse(WAKE_TIMERS)
    refs = (ctypes.byref(scheme), ctypes.byref(group), ctypes.byref(setting))
    ac, dc = ctypes.c_uint32(), ctypes.c_uint32()
    if powrprof.PowerReadACValueIndex(None, *refs, ctypes.byref(ac)) != 0:
        return None
    if powrprof.PowerReadDCValueIndex(None, *refs, ctypes.byref(dc)) != 0:
        return None
    return scheme.text(), ac.value, dc.value


def write_wake_timers(scheme_text: str, ac: int, dc: int) -> bool:
    """Set "Allow wake timers" in a power plan, on charger and on battery. False if that failed."""
    if sys.platform != "win32":
        return False
    powrprof = _powrprof()
    try:
        scheme = _Guid.parse(scheme_text)
    except ValueError:
        return False
    group, setting = _Guid.parse(SLEEP_GROUP), _Guid.parse(WAKE_TIMERS)
    refs = (ctypes.byref(scheme), ctypes.byref(group), ctypes.byref(setting))
    if powrprof.PowerWriteACValueIndex(None, *refs, ctypes.c_uint32(ac)) != 0:
        return False
    if powrprof.PowerWriteDCValueIndex(None, *refs, ctypes.c_uint32(dc)) != 0:
        return False
    active = _active_scheme(powrprof)
    if active is not None and active.text() == scheme.text():
        # A change to the active plan counts only after it is made active again.
        return powrprof.PowerSetActiveScheme(None, ctypes.byref(scheme)) == 0
    return True


def _has_modern_standby() -> bool:
    """True on computers whose Sleep is "Modern Standby" (S0 low power idle) instead of S3."""
    if sys.platform != "win32":
        return False
    capabilities = _PowerCapabilities()
    try:
        get_capabilities = _powrprof().GetPwrCapabilities
        get_capabilities.restype = ctypes.c_ubyte  # BOOLEAN: only the low byte is set
        if not get_capabilities(ctypes.byref(capabilities)):
            return False
    except OSError:
        return False
    return bool(capabilities.AoAc)


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(payload), encoding="utf-8")
    os.replace(temp, path)
