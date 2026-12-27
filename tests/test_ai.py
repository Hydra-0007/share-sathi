"""Your local AI model: finding it in Ollama, asking it to write, and what it is told."""

from __future__ import annotations

import asyncio
import json
from datetime import date
from typing import Any

import httpx

from sharesathi import ai
from sharesathi.ai import LocalModel, clean
from sharesathi.portfolio import Position
from sharesathi.signals import Status

URL = "http://ollama.test"


class FakeOllama:
    """Answers like Ollama's API: /api/tags, /api/ps and /api/chat."""

    def __init__(self, installed: list[dict[str, Any]], loaded: list[dict[str, Any]] | None = None) -> None:
        self.installed = installed
        self.loaded = loaded or []
        self.reply = "TCS 200 din ke average ke neeche hai, isliye rule kharid nahi kehta."
        self.status = 200
        self.down = False
        self.chats: list[dict[str, Any]] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if self.down:
            raise httpx.ConnectError("Ollama is not running", request=request)
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": self.installed})
        if request.url.path == "/api/ps":
            return httpx.Response(200, json={"models": self.loaded})
        if request.url.path == "/api/chat":
            self.chats.append(json.loads(request.content))
            if self.status != 200:
                return httpx.Response(self.status, json={"error": "model crashed"})
            return httpx.Response(200, json={"message": {"role": "assistant", "content": self.reply}, "done": True})
        return httpx.Response(404)


def model(name: str, modified: str = "2026-01-01T00:00:00Z", family: str = "llama") -> dict[str, Any]:
    return {"name": name, "modified_at": modified, "details": {"family": family}}


def run(fake: FakeOllama, steps, fixed: str = "") -> Any:
    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(fake)) as http:
            return await steps(LocalModel(http, URL, fixed))

    return asyncio.run(go())


def test_finds_the_model_by_itself():
    fake = FakeOllama(
        [
            model("nomic-embed-text:latest", "2026-12-20T00:00:00Z", family="nomic-bert"),  # embeddings only
            model("llama3.1:8b", "2026-11-01T00:00:00Z"),
            model("qwen2.5:7b", "2026-12-01T00:00:00Z"),
        ]
    )

    async def steps(local):
        return await local.find_model()

    assert run(fake, steps) == "qwen2.5:7b"  # the one downloaded last that writes text


def test_prefers_a_model_ollama_has_loaded_already():
    fake = FakeOllama([model("qwen2.5:7b", "2026-12-01T00:00:00Z"), model("llama3.1:8b")], loaded=[model("llama3.1:8b")])

    async def steps(local):
        return await local.find_model()

    assert run(fake, steps) == "llama3.1:8b"


def test_a_model_set_by_name_wins():
    fake = FakeOllama([model("qwen2.5:7b")])

    async def steps(local):
        return await local.find_model()

    assert run(fake, steps, fixed="mistral:7b") == "mistral:7b"


def test_no_model_when_ollama_is_not_running_or_empty():
    down = FakeOllama([model("qwen2.5:7b")])
    down.down = True
    empty = FakeOllama([model("all-minilm:latest", family="bert")])

    async def steps(local):
        return await local.find_model(), await local.write(ai.CHECK_TASK, "facts")

    assert run(down, steps) == (None, None)
    assert run(empty, steps) == (None, None)


def test_writes_with_the_rules_and_only_the_given_facts():
    fake = FakeOllama([model("qwen2.5:7b")])

    async def steps(local):
        return await local.write(ai.CHECK_TASK, "Share: TCS")

    assert run(fake, steps) == fake.reply
    [chat] = fake.chats
    assert chat["model"] == "qwen2.5:7b" and chat["stream"] is False
    system, user = chat["messages"]
    assert system["role"] == "system" and "Use only the facts" in system["content"]
    assert "Do not tell the reader to buy, sell or hold" in system["content"]
    assert user["content"].startswith("Share: TCS") and ai.CHECK_TASK in user["content"]


def test_a_failed_answer_is_none_and_the_model_is_looked_for_again():
    fake = FakeOllama([model("qwen2.5:7b")])
    fake.status = 500

    async def steps(local):
        first = await local.write(ai.CHECK_TASK, "facts")
        fake.installed = [model("llama3.1:8b")]  # say the model was swapped meanwhile
        fake.status = 200
        return first, await local.write(ai.CHECK_TASK, "facts")

    assert run(fake, steps) == (None, fake.reply)
    assert [c["model"] for c in fake.chats] == ["qwen2.5:7b", "llama3.1:8b"]


def test_clean_drops_thinking_and_markdown():
    text = "<think>Let me look at the numbers first.</think>\n## Haal\n**TCS** `neeche` hai.\n\n\n\nBas."
    assert clean(text) == "Haal\nTCS neeche hai.\n\nBas."
    assert clean("<think>only thinking</think>   ") is None
    assert clean("cut off thinking</think>Jawab.") == "Jawab."
    long = clean("shabd " * 600)
    assert long is not None and len(long) <= ai.MAX_CHARS + 2 and long.endswith("…")


def _status(**changes: Any) -> Status:
    values: dict[str, Any] = {
        "symbol": "TCS",
        "day": date(2026, 12, 24),
        "close": 3410.0,
        "sma": 3520.0,
        "change": -0.042,
        "bench_change": 0.05,
        "high": 3900.0,
        "member": True,
        "enough": True,
    }
    values.update(changes)
    return Status(**values)


def test_check_facts_carry_the_worked_out_numbers():
    holding = {"symbol": "TCS", "quantity": 10.0, "avg_price": 3600.0, "since": date(2026, 6, 1)}

    facts = ai.check_facts(_status(sell="trend", peak=3900.0), "Tata Consultancy Services", holding, False, None)

    assert "Share: TCS (Tata Consultancy Services)" in facts
    assert "₹3,410.00" in facts and "₹3,520.00" in facts and "3.1% neeche" in facts
    assert "-4.20%" in facts or "−4.20%" in facts
    assert "kharid ki shartein poori nahi: 200 din ke average ke neeche, 6 mahine me NIFTY 50 se peeche" in facts
    assert "Reader ke paas: 10 share" in facts and "bikri signal: 200 din ke average ke neeche" in facts


def test_portfolio_facts():
    rows = [Position("TCS", 10, 3600.0, ltp=3410.0, day_change=-150.0), Position("INFY", 5, 1500.0)]

    facts = ai.portfolio_facts(date(2026, 12, 24), rows, {"TCS": _status(sell="trend")}, 0.004, None)

    assert facts.startswith("Reader ke shares, 24 Dec 2026 ke band hone par:")
    assert "NIFTY 50 aaj: +0.40%" in facts
    assert "TCS: 10 share" in facts and "bikri signal: 200 din ke average ke neeche" in facts
    assert "INFY: 5 share, average ₹1,500.00; rule ka data nahi" in facts
