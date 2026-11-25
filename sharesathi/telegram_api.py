"""A small client for the Telegram Bot API: https://core.telegram.org/bots/api"""

from __future__ import annotations

import asyncio
from typing import Any

import httpx

LONG_POLL_SECONDS = 50  # Telegram holds getUpdates open until a message arrives or this ends
MAX_MESSAGE_LENGTH = 4096


class TelegramError(Exception):
    """Telegram did not accept a request."""


class TelegramTokenError(TelegramError):
    """The bot token is wrong or was revoked in BotFather."""


class FileTooLarge(TelegramError):
    """A file sent to the bot is bigger than the caller allows."""


class TelegramApi:
    def __init__(self, http: httpx.AsyncClient, token: str, api_url: str) -> None:
        self._http = http
        # The token is part of every URL, so never log URLs or httpx errors as text.
        self._base = f"{api_url.rstrip('/')}/bot{token}"
        self._file_base = f"{api_url.rstrip('/')}/file/bot{token}"

    async def get_me(self) -> dict[str, Any]:
        return await self._call("getMe")

    async def delete_webhook(self) -> None:
        # A webhook stops getUpdates from working, so make sure none is set.
        await self._call("deleteWebhook", drop_pending_updates=False)

    async def set_commands(self, commands: list[tuple[str, str]]) -> None:
        await self._call(
            "setMyCommands",
            commands=[{"command": name, "description": text} for name, text in commands],
        )

    async def get_updates(self, offset: int | None) -> list[dict[str, Any]]:
        params: dict[str, Any] = {"timeout": LONG_POLL_SECONDS, "allowed_updates": ["message"]}
        if offset is not None:
            params["offset"] = offset
        result = await self._call(
            "getUpdates", http_timeout=LONG_POLL_SECONDS + 15, retries=0, **params
        )
        return result if isinstance(result, list) else []

    async def send_message(self, chat_id: int, text: str) -> None:
        for part in split_message(text):
            await self._call(
                "sendMessage",
                chat_id=chat_id,
                text=part,
                parse_mode="HTML",
                link_preview_options={"is_disabled": True},
            )

    async def download_file(self, file_id: str, max_bytes: int) -> bytes:
        """Download a file that was sent to the bot, if it is at most `max_bytes`."""
        info = await self._call("getFile", file_id=file_id)
        path = info.get("file_path") if isinstance(info, dict) else None
        if not isinstance(path, str) or not path:
            raise TelegramError("Telegram did not say where the file is")
        try:
            async with self._http.stream("GET", f"{self._file_base}/{path}", timeout=60.0) as response:
                if response.status_code != 200:
                    raise TelegramError(f"file download failed: HTTP {response.status_code}")
                data = bytearray()
                async for chunk in response.aiter_bytes():
                    data += chunk
                    if len(data) > max_bytes:
                        raise FileTooLarge()
                return bytes(data)
        except httpx.TransportError as exc:
            raise TelegramError(f"network error ({exc.__class__.__name__})") from None

    async def _call(
        self, method: str, *, http_timeout: float = 30.0, retries: int = 2, **params: Any
    ) -> Any:
        for attempt in range(retries + 1):
            last_try = attempt == retries
            try:
                response = await self._http.post(
                    f"{self._base}/{method}", json=params, timeout=http_timeout
                )
            except httpx.TransportError as exc:
                if last_try:
                    raise TelegramError(f"network error ({exc.__class__.__name__})") from None
                await asyncio.sleep(2 + 3 * attempt)
                continue
            try:
                data = response.json()
            except ValueError:
                data = {}
            if data.get("ok"):
                return data.get("result")
            code = data.get("error_code") or response.status_code
            description = str(data.get("description") or f"HTTP {response.status_code}")
            if code in (401, 404):
                raise TelegramTokenError(description)
            if (code == 429 or code >= 500) and not last_try:
                retry_after = (data.get("parameters") or {}).get("retry_after", 3)
                await asyncio.sleep(min(float(retry_after), 60.0))
                continue
            raise TelegramError(f"Telegram error {code}: {description}")
        raise TelegramError(f"{method} failed")


def split_message(text: str) -> list[str]:
    """Split long text at line breaks to fit Telegram's message limit."""
    if len(text) <= MAX_MESSAGE_LENGTH:
        return [text]
    parts, current = [], ""
    for line in text.split("\n"):
        line = line[:MAX_MESSAGE_LENGTH]
        if current and len(current) + 1 + len(line) > MAX_MESSAGE_LENGTH:
            parts.append(current)
            current = line
        else:
            current = f"{current}\n{line}" if current else line
    if current:
        parts.append(current)
    return parts
