from __future__ import annotations

import asyncio
import json
from collections.abc import Awaitable, Callable
from typing import Any

import httpx
import pytest

from sharesathi.nse_client import McpClient, NseError


class FakeMcp:
    """Answers like NSE's MCP server: a session id after initialize, 404 for an unknown one."""

    def __init__(self, *, stream: bool = False) -> None:
        self.stream = stream  # reply as text/event-stream, as NSE does for some calls
        self.sessions: set[str] = set()
        self.methods: list[str] = []
        self._count = 0

    def __call__(self, request: httpx.Request) -> httpx.Response:
        message = json.loads(request.content)
        method = message["method"]
        self.methods.append(method)
        if method == "initialize":
            self._count += 1
            session = f"session-{self._count}"
            self.sessions.add(session)
            result = {"protocolVersion": "2025-06-18"}
            return httpx.Response(
                200,
                headers={"Mcp-Session-Id": session},
                json={"jsonrpc": "2.0", "id": message["id"], "result": result},
            )
        if request.headers.get("mcp-session-id") not in self.sessions:
            return httpx.Response(404, json={"error": "Session not found"})
        if method == "notifications/initialized":
            return httpx.Response(202)
        text = json.dumps({"tool": message["params"]["name"]})
        reply = {
            "jsonrpc": "2.0",
            "id": message["id"],
            "result": {"content": [{"type": "text", "text": text}]},
        }
        if self.stream:
            body = f"event:message\ndata:{json.dumps(reply)}\n\n"
            return httpx.Response(200, headers={"Content-Type": "text/event-stream"}, text=body)
        return httpx.Response(200, json=reply)


def _with_client(fake: FakeMcp, use: Callable[[McpClient], Awaitable[Any]]) -> Any:
    async def go() -> Any:
        async with httpx.AsyncClient(transport=httpx.MockTransport(fake)) as http:
            return await use(McpClient(http, "https://nse.test/mcp"))

    return asyncio.run(go())


@pytest.mark.parametrize("stream", [False, True])
def test_tool_call_after_the_handshake(stream):
    fake = FakeMcp(stream=stream)

    result = _with_client(fake, lambda client: client.call_tool("cm_get_live_indices"))

    assert result == {"tool": "cm_get_live_indices"}
    assert fake.methods == ["initialize", "notifications/initialized", "tools/call"]


def test_reconnects_after_nse_drops_the_session():
    fake = FakeMcp()

    async def use(client: McpClient) -> list[Any]:
        first = await client.call_tool("cm_get_live_indices")
        fake.sessions.clear()  # NSE forgets the session
        with pytest.raises(NseError):
            await client.call_tool("cm_get_live_indices")  # this update is lost...
        third = await client.call_tool("cm_get_live_indices")  # ...and the next one reconnects
        return [first, third]

    assert _with_client(fake, use) == [{"tool": "cm_get_live_indices"}] * 2
    assert fake.methods.count("initialize") == 2
