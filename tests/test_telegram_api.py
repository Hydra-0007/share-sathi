from __future__ import annotations

import asyncio

import httpx
import pytest

from sharesathi.telegram_api import FileTooLarge, TelegramApi, split_message

from .helpers import TOKEN


def _download(content: bytes, max_bytes: int) -> bytes:
    seen: list[str] = []

    def answer(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.path)
        if request.url.path.endswith("/getFile"):
            return httpx.Response(200, json={"ok": True, "result": {"file_path": "documents/f.xlsx"}})
        return httpx.Response(200, content=content)

    async def go() -> bytes:
        async with httpx.AsyncClient(transport=httpx.MockTransport(answer)) as http:
            return await TelegramApi(http, TOKEN, "https://tg.test").download_file("abc", max_bytes)

    try:
        return asyncio.run(go())
    finally:
        assert seen[0] == f"/bot{TOKEN}/getFile"
        if len(seen) > 1:
            assert seen[1] == f"/file/bot{TOKEN}/documents/f.xlsx"


def test_download_file():
    assert _download(b"holdings", max_bytes=100) == b"holdings"


def test_download_stops_at_the_size_limit():
    with pytest.raises(FileTooLarge):
        _download(b"x" * 101, max_bytes=100)


def test_long_messages_are_split_at_line_breaks():
    text = "\n".join(f"line {i:04d} " + "x" * 90 for i in range(100))
    parts = split_message(text)
    assert len(parts) == 3
    assert all(len(part) <= 4096 for part in parts)
    assert "\n".join(parts) == text
