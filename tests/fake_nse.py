"""A stand-in for NSE's bhavcopy MCP server, answering the way the real one does.

- get_stock_history and get_index_history send one window of up to `months`
  months ending at endDate, plus next_end_date (the day before the window).
- A window with no rows for a symbol answers "Symbol not found", as the real
  server does before a symbol existed or before its 5-year window.
- get_corporate_actions answers from a list, or with a set error or warning.
"""

from __future__ import annotations

import json
from datetime import date, timedelta
from typing import Any

import httpx

from sharesathi.nse_client import McpClient
from sharesathi.strategy import Action, Candle

URL = "https://history.test/mcp"


def months_before(day: date, months: int) -> date:
    month = day.month - months
    year = day.year + (month - 1) // 12
    month = (month - 1) % 12 + 1
    for last_day in (day.day, 30, 29, 28):
        try:
            return date(year, month, last_day)
        except ValueError:
            continue
    raise ValueError(day)


class FakeHistory:
    def __init__(self, today: date) -> None:
        self.today = today
        self.stocks: dict[str, list[Candle]] = {}
        self.series: dict[str, str] = {}  # symbol -> series name in its rows
        self.indices: dict[str, list[Candle]] = {}
        self.actions: dict[str, list[Action]] = {}
        self.action_error: str | None = None
        self.action_warning: str | None = None
        self.calls: list[tuple[str, dict[str, Any]]] = []

    # ---------- the tools ----------

    def tool(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        self.calls.append((name, args))
        if name == "get_stock_history":
            return self._history(self.stocks, args["symbol"], args, 3, stock=True)
        if name == "get_index_history":
            return self._history(self.indices, args["indexName"].upper(), args, 12, stock=False)
        if name == "get_corporate_actions":
            if self.action_error:
                return {"error": self.action_error}
            start, end = date.fromisoformat(args["fromDate"]), date.fromisoformat(args["toDate"])
            rows = [
                {
                    "exDate": a.ex_day.isoformat(),
                    "actionType": a.kind,
                    "purpose": a.purpose,
                    "adjustmentFactor": a.factor,
                }
                for a in self.actions.get(args["symbol"], [])
                if start <= a.ex_day <= end
            ]
            answer: dict[str, Any] = {"symbol": args["symbol"], "count": len(rows), "actions": rows}
            if self.action_warning:
                answer["warning"] = self.action_warning
            return answer
        return {"error": f"unknown tool {name}"}

    def _history(
        self, table: dict[str, list[Candle]], key: str, args: dict[str, Any], most: int, *, stock: bool
    ) -> dict[str, Any]:
        months = min(int(args.get("months") or most), most)
        raw_end = args.get("endDate") or "today"
        end = self.today if raw_end == "today" else date.fromisoformat(raw_end)
        start = months_before(end, months)
        rows = [c for c in table.get(key, []) if start <= c.day <= end]
        if not rows:
            return {"error": f"Symbol not found: {key}"}
        data = []
        for c in rows:
            row: dict[str, Any] = {
                "date": c.day.isoformat(),
                "open": c.open,
                "high": c.high,
                "low": c.low,
                "close": c.close,
                "volume": c.volume,
            }
            if stock:
                row.update({"symbol": key, "series": self.series.get(key, "EQ"), "prevClose": 0.0})
            else:
                row["indexName"] = key.title()
            data.append(row)
        return {
            "from_date": rows[0].day.isoformat(),
            "to_date": rows[-1].day.isoformat(),
            "data": data,
            "next_end_date": (start - timedelta(days=1)).isoformat(),
        }

    # ---------- MCP over HTTP ----------

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if request.method != "POST":
            return httpx.Response(404)  # file downloads, such as NSE's CSV lists
        message = json.loads(request.content)
        method = message["method"]
        if method == "initialize":
            result = {"protocolVersion": "2025-06-18"}
            return httpx.Response(
                200,
                headers={"Mcp-Session-Id": "s1"},
                json={"jsonrpc": "2.0", "id": message["id"], "result": result},
            )
        if method == "notifications/initialized":
            return httpx.Response(202)
        params = message["params"]
        answer = self.tool(params["name"], params.get("arguments") or {})
        result = {"content": [{"type": "text", "text": json.dumps(answer)}]}
        return httpx.Response(200, json={"jsonrpc": "2.0", "id": message["id"], "result": result})

    def client(self, http: httpx.AsyncClient) -> McpClient:
        return McpClient(http, URL)

    def http(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.MockTransport(self))
