"""A small client for NSE's MCP data servers.

MCP (Model Context Protocol) sends JSON-RPC 2.0 messages over HTTP. NSE's
servers answer each request directly, so a few plain HTTP calls are enough:
one "initialize" handshake, then "tools/call" for every data request.
"""

from __future__ import annotations

import asyncio
import itertools
import json
import logging
import time
from collections.abc import Iterator
from typing import Any

import httpx

from . import __version__

log = logging.getLogger(__name__)

PROTOCOL_VERSION = "2025-06-18"
RETRY_DELAYS = (1.0, 3.0)  # seconds to wait before the second and third attempts


class NseError(Exception):
    """NSE did not return usable data."""


class NseBlocked(NseError):
    """NSE's firewall refused us (HTTP 403), usually after too many requests in a short time."""


class McpClient:
    def __init__(self, http: httpx.AsyncClient, url: str, *, min_interval: float = 0.0) -> None:
        self._http = http
        self._url = url
        self._ids = itertools.count(1)
        self._init_lock = asyncio.Lock()
        self._ready = False
        self._session_id: str | None = None
        self._protocol: str | None = None
        # The least time between two requests, for long downloads: NSE's
        # firewall blocks a computer that asks too fast.
        self._min_interval = min_interval
        self._pace_lock = asyncio.Lock()
        self._last_request = 0.0

    async def call_tool(
        self, name: str, arguments: dict[str, Any] | None = None, *, check_error: bool = True
    ) -> Any:
        """Run one NSE tool and return its JSON result.

        With `check_error=False`, an "error" inside the result is returned to
        the caller instead of raised, for tools where it can mean "no data".
        """
        await self._ensure_initialized()
        result = await self._request("tools/call", {"name": name, "arguments": arguments or {}})
        text = "".join(
            part.get("text", "")
            for part in result.get("content") or []
            if isinstance(part, dict) and part.get("type") == "text"
        )
        if result.get("isError"):
            raise NseError(f"{name} failed: {text[:200] or 'no details'}")
        data = result.get("structuredContent")
        if data is None:
            try:
                data = json.loads(text)
            except json.JSONDecodeError:
                raise NseError(f"{name} did not return JSON: {text[:200]!r}") from None
        # Some tools report failures inside the result instead of setting isError.
        if check_error and isinstance(data, dict) and data.get("error"):
            raise NseError(f"{name} failed: {str(data['error'])[:200]}")
        return data

    async def _ensure_initialized(self) -> None:
        if self._ready:
            return
        async with self._init_lock:
            if self._ready:
                return
            result = await self._request(
                "initialize",
                {
                    "protocolVersion": PROTOCOL_VERSION,
                    "capabilities": {},
                    "clientInfo": {"name": "share-sathi", "version": __version__},
                },
            )
            self._protocol = result.get("protocolVersion") or PROTOCOL_VERSION
            await self._send({"jsonrpc": "2.0", "method": "notifications/initialized"})
            self._ready = True
            log.info("Connected to %s", self._url)

    async def _request(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        request_id = next(self._ids)
        response = await self._send(
            {"jsonrpc": "2.0", "id": request_id, "method": method, "params": params}
        )
        message = _read_reply(response, request_id)
        if "error" in message:
            error = message["error"]
            detail = error.get("message", error) if isinstance(error, dict) else error
            raise NseError(f"{method} failed: {detail}")
        result = message.get("result")
        return result if isinstance(result, dict) else {}

    async def _send(self, payload: dict[str, Any]) -> httpx.Response:
        headers = {"Accept": "application/json, text/event-stream"}
        if self._session_id:
            headers["Mcp-Session-Id"] = self._session_id
        if self._protocol:
            headers["MCP-Protocol-Version"] = self._protocol

        problem = "unknown error"
        for delay in (0.0, *RETRY_DELAYS):
            if delay:
                await asyncio.sleep(delay)
            await self._pace()
            try:
                response = await self._http.post(self._url, json=payload, headers=headers)
            except httpx.TransportError as exc:  # no internet, timeout, DNS failure
                problem = f"network error ({exc.__class__.__name__})"
                continue
            if response.status_code == 403:
                raise NseBlocked("NSE's firewall refused the request (HTTP 403)")
            if response.status_code == 429 or response.status_code >= 500:
                problem = f"HTTP {response.status_code}"
                continue
            if response.status_code == 404 and self._session_id:
                # The server dropped our session. Connect again on the next call.
                self._reset()
                raise NseError("NSE ended the session; reconnecting on the next update")
            if response.status_code >= 400:
                raise NseError(f"NSE returned HTTP {response.status_code}")
            session_id = response.headers.get("mcp-session-id")
            if session_id:
                self._session_id = session_id
            return response
        raise NseError(f"NSE server not reachable: {problem}")

    async def _pace(self) -> None:
        if self._min_interval <= 0:
            return
        async with self._pace_lock:
            wait = self._last_request + self._min_interval - time.monotonic()
            if wait > 0:
                await asyncio.sleep(wait)
            self._last_request = time.monotonic()

    def _reset(self) -> None:
        self._ready = False
        self._session_id = None
        self._protocol = None


def _read_reply(response: httpx.Response, request_id: int) -> dict[str, Any]:
    """Find the JSON-RPC reply for `request_id` in a JSON or event-stream body."""
    if response.headers.get("content-type", "").startswith("text/event-stream"):
        for message in _event_stream_messages(response.text):
            if message.get("id") == request_id:
                return message
        raise NseError("NSE's reply stream ended without an answer")
    try:
        message = response.json()
    except ValueError:
        raise NseError("NSE sent a reply that is not JSON") from None
    if isinstance(message, list):  # a batch of replies
        message = next(
            (m for m in message if isinstance(m, dict) and m.get("id") == request_id), None
        )
    if not isinstance(message, dict):
        raise NseError("NSE sent a reply in an unexpected format")
    return message


def _event_stream_messages(text: str) -> Iterator[dict[str, Any]]:
    data_lines: list[str] = []
    for line in [*text.splitlines(), ""]:
        if line.startswith("data:"):
            value = line[5:]
            data_lines.append(value[1:] if value.startswith(" ") else value)
        elif not line.strip() and data_lines:
            try:
                message = json.loads("\n".join(data_lines))
            except json.JSONDecodeError:
                message = None
            data_lines = []
            if isinstance(message, dict):
                yield message
