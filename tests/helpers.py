"""Helpers shared by the tests: times, sample NSE data, and a fake Telegram server."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Self

from sharesathi.market_hours import IST

REPO = Path(__file__).resolve().parent.parent
TOKEN = "123456789:" + "A" * 35
CHAT_ID = 42
NOWHERE = "http://127.0.0.1:9"  # for tests where the app must not call any server


def ist(*parts: int) -> datetime:
    """A time in India, for example ist(2026, 11, 25, 9, 15)."""
    return datetime(*parts, tzinfo=IST)


def index_data(nse_time: datetime, nifty_pct: float = 0.5) -> dict[str, Any]:
    """What Collector.indices.data looks like after an update."""
    row = {
        "name": "NIFTY 50",
        "group": "broad",
        "last": 26000.0,
        "prev_close": 25870.0,
        "change": 130.0,
        "pct": nifty_pct,
        "open": None,
        "high": None,
        "low": None,
    }
    return {"nse_time": nse_time.isoformat(), "indices": [row]}


def quote(symbol: str, ltp: float, *, pct: float = 0.0, at: datetime | None = None) -> dict[str, Any]:
    """One stock quote, in the shape nse_data._quote() makes."""
    return {
        "symbol": symbol,
        "series": "EQ",
        "ltp": ltp,
        "open": None,
        "high": None,
        "low": None,
        "prev_close": None,
        "change": None,
        "pct": pct,
        "volume": 1000,
        "value_cr": 5.0,
        "high_52w": None,
        "low_52w": None,
        "time": at.isoformat() if at else None,
    }


# ---------- running the real app in a separate process ----------


def write_paired_config(data_dir: Path) -> None:
    """A telegram.json for a bot that is already connected, so the app asks no questions."""
    data_dir.mkdir(parents=True, exist_ok=True)
    config = {"token": TOKEN, "chat_id": CHAT_ID, "owner_name": "Test"}
    (data_dir / "telegram.json").write_text(json.dumps(config), encoding="utf-8")


def app_env(data_dir: Path, telegram_url: str = NOWHERE) -> dict[str, str]:
    env = dict(os.environ)
    env.update(
        {
            "SHARESATHI_DATA_DIR": str(data_dir),
            "SHARESATHI_TELEGRAM_API_URL": telegram_url,
            # FakeTelegram answers everything that is not a Telegram call with HTTP 503,
            # so the app just sees "NSE is down" and a test never calls the real NSE.
            "SHARESATHI_NSE_LIVE_URL": f"{telegram_url}/nse/mcp",
            "SHARESATHI_STOCK_LIST_URL": f"{telegram_url}/nse/EQUITY_L.csv",
            "SHARESATHI_NSE_HISTORY_URL": f"{telegram_url}/nse/history/mcp",
            "SHARESATHI_INDEX_MEMBERS_URL": f"{telegram_url}/nse/nifty100.csv",
            "SHARESATHI_SYMBOL_CHANGES_URL": f"{telegram_url}/nse/symbolchange.csv",
            # start.bat would add a real Windows scheduled task. Only the CI test of that turns it on.
            "SHARESATHI_AUTOSTART": "0",
            # Never a real Ollama on the computer running the tests: the fake answers 503.
            "SHARESATHI_OLLAMA_URL": f"{telegram_url}/ollama",
            "PYTHONIOENCODING": "utf-8",
            "PYTHONUNBUFFERED": "1",
        }
    )
    return env


def run_sharesathi(
    *args: str, env: dict[str, str], timeout: float = 90
) -> subprocess.CompletedProcess[str]:
    """Run `python -m sharesathi ...` to the end, the way stop.bat does."""
    return subprocess.run(
        [sys.executable, "-m", "sharesathi", *args],
        cwd=REPO,
        env=env,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        check=False,
    )


class Background:
    """A process a test leaves running, with its output saved to a file."""

    def __init__(self, command: list[str], env: dict[str, str], output_path: Path) -> None:
        self._output_path = output_path
        with open(output_path, "ab") as output:  # the child keeps its own copy open
            self.process = subprocess.Popen(
                command,
                cwd=REPO,
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=output,
                stderr=subprocess.STDOUT,
            )

    def output(self) -> str:
        return self._output_path.read_bytes().decode("utf-8", errors="replace")

    def wait_for_message(self, telegram: FakeTelegram, text: str, timeout: float) -> None:
        """Wait until the app has sent `text` on Telegram. Fails early if it crashed."""
        deadline = time.monotonic() + timeout
        while not telegram.wait_for(text, 0.5):
            if self.process.poll() is not None:
                raise AssertionError(
                    f"The app ended early (exit code {self.process.returncode}):\n{self.output()}"
                )
            if time.monotonic() > deadline:
                raise AssertionError(f"No {text!r} message after {timeout:.0f} s:\n{self.output()}")

    def close(self) -> None:
        kill_tree(self.process)


def kill_tree(process: subprocess.Popen[Any]) -> None:
    """End a test's process if it still runs, together with everything it started.

    On Windows, a venv's python.exe is only a launcher and the real Python runs as
    its child, so ending just the launcher would leave the app running.
    """
    if process.poll() is not None:
        return
    if sys.platform == "win32":
        subprocess.run(
            ["taskkill", "/PID", str(process.pid), "/T", "/F"], capture_output=True, check=False
        )
    else:
        process.kill()
    try:
        process.wait(timeout=15)
    except subprocess.TimeoutExpired:
        pass


class _QuietServer(ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request: Any, client_address: Any) -> None:
        pass  # the app hangs up in the middle of a long poll when it stops


class FakeTelegram:
    """A local stand-in for the Telegram Bot API that records the messages the app sends."""

    def __init__(self) -> None:
        self.sent: list[str] = []
        self._updates: list[dict[str, Any]] = []  # messages "you" sent the bot, not fetched yet
        self._next_update_id = 1
        self._changed = threading.Condition()
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:
                body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                prefix = f"/bot{TOKEN}/"
                if not self.path.startswith(prefix):
                    self._reply(503, {"error": "this fake only knows Telegram"})
                    return
                try:
                    params = json.loads(body or b"{}")
                except ValueError:
                    params = {}
                self._reply(200, fake.answer(self.path[len(prefix) :], params))

            def do_GET(self) -> None:
                self._reply(503, {"error": "this fake only knows Telegram"})

            def _reply(self, status: int, payload: dict[str, Any]) -> None:
                data = json.dumps(payload).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, format: str, *args: Any) -> None:
                pass  # keep test output quiet

        self._server = _QuietServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self._server.server_address[1]}"
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)

    def answer(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        if method == "getMe":
            return {"ok": True, "result": {"id": 1, "is_bot": True, "username": "test_bot"}}
        if method in ("deleteWebhook", "setMyCommands"):
            return {"ok": True, "result": True}
        if method == "sendMessage":
            with self._changed:
                self.sent.append(str(params.get("text", "")))
                self._changed.notify_all()
                return {"ok": True, "result": {"message_id": len(self.sent)}}
        if method == "getUpdates":
            time.sleep(0.3)  # a short long-poll, so the bot does not spin
            with self._changed:
                updates, self._updates = self._updates, []
            return {"ok": True, "result": updates}
        return {"ok": False, "error_code": 400, "description": f"Unknown method {method}"}

    def user_sends(self, text: str) -> None:
        """As if you sent `text` to the bot from your Telegram."""
        with self._changed:
            self._updates.append(
                {
                    "update_id": self._next_update_id,
                    "message": {
                        "chat": {"id": CHAT_ID},
                        "from": {"first_name": "Test"},
                        "date": int(time.time()),
                        "text": text,
                    },
                }
            )
            self._next_update_id += 1

    def wait_for(self, text: str, timeout: float) -> bool:
        """True once the app has sent a message containing `text`."""
        deadline = time.monotonic() + timeout
        with self._changed:
            while not any(text in message for message in self.sent):
                left = deadline - time.monotonic()
                if left <= 0:
                    return False
                self._changed.wait(left)
        return True

    def __enter__(self) -> Self:
        self._thread.start()
        return self

    def __exit__(self, *exc_info: object) -> None:
        self._server.shutdown()
        self._server.server_close()
