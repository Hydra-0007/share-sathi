"""Start Share Sathi: python -m sharesathi"""

from __future__ import annotations

import argparse
import json
import logging
import socket
import sys
import threading
import time
import urllib.request
import webbrowser
from dataclasses import replace
from logging.handlers import RotatingFileHandler
from pathlib import Path

import uvicorn

from . import __version__
from .config import load_settings
from .web import APP_ID, create_app

log = logging.getLogger("sharesathi")


def main(argv: list[str] | None = None) -> int:
    settings = load_settings()
    parser = argparse.ArgumentParser(prog="python -m sharesathi", description="Share Sathi")
    parser.add_argument("--port", type=int, default=settings.port, help="web port (default %(default)s)")
    parser.add_argument("--no-browser", action="store_true", help="do not open the browser")
    args = parser.parse_args(argv)
    url = f"http://127.0.0.1:{args.port}"

    if _port_in_use(args.port):
        if _is_share_sathi(url):
            print(f"Share Sathi pehle se chal raha hai: {url}")
            if not args.no_browser:
                webbrowser.open(url)
            return 0
        print(
            f"Port {args.port} par koi aur program chal raha hai. Use band karo, ya "
            "SHARESATHI_PORT environment variable se doosra port chuno."
        )
        return 1

    _setup_logging(settings.log_path)
    _disable_console_quick_edit()
    log.info("Share Sathi %s starting at %s", __version__, url)
    if not args.no_browser:
        threading.Thread(target=_open_browser_when_ready, args=(args.port, url), daemon=True).start()
    app = create_app(replace(settings, port=args.port))
    try:
        # 127.0.0.1 means only this computer can open the dashboard.
        uvicorn.run(app, host="127.0.0.1", port=args.port, log_config=None, access_log=False)
    except KeyboardInterrupt:  # Ctrl+C after a clean shutdown
        pass
    return 0


def _setup_logging(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    formatter = logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s", "%Y-%m-%d %H:%M:%S")
    console = logging.StreamHandler()
    log_file = RotatingFileHandler(path, maxBytes=1_000_000, backupCount=3, encoding="utf-8")
    for handler in (console, log_file):
        handler.setFormatter(formatter)
    root = logging.getLogger()
    root.handlers[:] = [console, log_file]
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


def _port_in_use(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.5)
        return sock.connect_ex(("127.0.0.1", port)) == 0


def _is_share_sathi(url: str) -> bool:
    try:
        with urllib.request.urlopen(f"{url}/api/health", timeout=2) as response:
            return json.load(response).get("app") == APP_ID
    except (OSError, ValueError):
        return False


def _open_browser_when_ready(port: int, url: str) -> None:
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        if _port_in_use(port):
            webbrowser.open(url)
            return
        time.sleep(0.3)


if __name__ == "__main__":
    raise SystemExit(main())
