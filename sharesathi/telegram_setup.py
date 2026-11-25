"""First-time Telegram setup in the console window, and the saved bot settings.

The bot token and your Telegram chat are saved in data/telegram.json.
Delete that file to set up a new bot.
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import httpx

TOKEN_PATTERN = re.compile(r"\d{5,15}:[A-Za-z0-9_-]{30,64}")

SETUP_TEXT = """
================ Telegram setup (sirf pehli baar) ================
Share Sathi aapko Telegram par messages bhejega. Iske liye apna ek bot banao:
  1. Telegram me @BotFather search karke kholo.
  2. Use /newbot bhejo.
  3. Bot ka naam likho, jaise: Share Sathi
  4. Bot ka username likho. Ye "bot" par khatam hona chahiye, jaise: hydra_sharesathi_bot
  5. BotFather ek token dega, kuch aisa: 123456789:AAHk3...xyz
Wo token copy karke yahan paste karo aur Enter dabao.
(Paste karne ke liye is window me right-click karo, ya Ctrl+V dabao.)
"""


@dataclass
class TelegramConfig:
    token: str
    chat_id: int | None = None  # your chat with the bot, saved when you connect
    owner_name: str = ""


class TokenRejected(Exception):
    """Telegram says the token is not valid."""


def load(path: Path) -> TelegramConfig | None:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None  # missing or broken file: run the setup again
    token = raw.get("token") if isinstance(raw, dict) else None
    if not isinstance(token, str) or not TOKEN_PATTERN.fullmatch(token):
        return None
    chat_id = raw.get("chat_id")
    return TelegramConfig(
        token=token,
        chat_id=chat_id if isinstance(chat_id, int) else None,
        owner_name=str(raw.get("owner_name") or ""),
    )


def save(path: Path, config: TelegramConfig) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(asdict(config), indent=2), encoding="utf-8")
    os.replace(temp, path)  # never leaves a half-written file behind


def ensure_config(path: Path, api_url: str) -> TelegramConfig:
    """Return the saved settings, or ask for a bot token in the console."""
    config = load(path)
    if config:
        return config
    print(SETUP_TEXT)
    while True:
        try:
            token = input("Token: ").strip().strip("\"'")
        except EOFError:
            raise SystemExit("Token nahi mila. start.bat ko double-click karke chalao.") from None
        if not TOKEN_PATTERN.fullmatch(token):
            print("Ye poora token nahi lag raha. Token kuch aisa hota hai: 123456789:AAHk3...xyz\n")
            continue
        try:
            bot = check_token(token, api_url)
        except TokenRejected:
            print("Telegram ne ye token nahi maana. BotFather se token dobara copy karke paste karo.\n")
            continue
        except httpx.HTTPError:
            print("Telegram se connect nahi ho paya. Internet check karke token dobara paste karo.\n")
            continue
        config = TelegramConfig(token=token)
        save(path, config)
        print(f"\nToken sahi hai. Aapka bot: @{bot.get('username', '?')}\n")
        return config


def check_token(token: str, api_url: str) -> dict[str, Any]:
    with httpx.Client(timeout=20) as client:
        response = client.get(f"{api_url.rstrip('/')}/bot{token}/getMe")
    try:
        data = response.json()
    except ValueError:
        data = {}
    if data.get("ok"):
        return data.get("result") or {}
    if data.get("error_code") in (401, 404) or response.status_code in (401, 404):
        raise TokenRejected()
    raise httpx.HTTPError(f"Telegram returned HTTP {response.status_code}")
