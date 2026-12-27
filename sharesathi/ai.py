"""Your local AI model (Ollama), which puts the rule's numbers into plain words.

The model only writes. Every number and every buy or sell signal comes from the
rule in strategy.py. The model gets those as facts and is told to use only them,
never to predict prices, and never to tell you to buy or sell. Its text is
always marked as the AI's opinion. Without Ollama the bot works the same, just
without these notes.

Ollama runs on this computer and answers at http://127.0.0.1:11434. The model
is found by itself: SHARESATHI_OLLAMA_MODEL if that is set, else a model that
Ollama has loaded already (it answers fastest), else the one downloaded last.
Models that only make embeddings are skipped.
"""

from __future__ import annotations

import asyncio
import logging
import re
import time
from datetime import date
from typing import Any

import httpx

from . import messages
from .portfolio import Position, totals
from .signals import Status
from .strategy import Summary

log = logging.getLogger(__name__)

LOOK_EVERY = 300.0  # seconds between looks for a model
LOOK_TIMEOUT = httpx.Timeout(5.0)
# Without a GPU, a laptop can take minutes to write, more so the first time it loads the model.
WRITE_TIMEOUT = httpx.Timeout(300.0, connect=5.0)
MAX_WORDS = 350  # the most the model may write (Ollama's num_predict counts tokens, roughly words)
MAX_CHARS = 1500
NOT_FOR_WRITING = ("embed", "minilm", "rerank")  # in the names of embedding models
EMBEDDING_FAMILIES = {"bert", "nomic-bert"}

SYSTEM = (
    "You write short notes for a personal stock market bot in India. The reader is one person "
    "who follows NSE shares.\n"
    "- Write in simple Hinglish: Hindi words in Roman letters, like the facts are written.\n"
    "- Use only the facts you are given. Never add numbers, news, targets or reasons that are not in the facts.\n"
    "- Do not predict prices. Do not tell the reader to buy, sell or hold. You may explain what the "
    "fixed rule says, and why.\n"
    "- 3 to 5 short sentences. Plain text: no headings, no lists, no bold."
)
CHECK_TASK = "Explain in 3 to 5 short sentences what these facts mean for this share, and what the rule says."
SUMMARY_TASK = (
    "Sum up the day of the reader's shares in 3 to 5 short sentences. "
    "Mention the rule's sell signals, if there are any."
)


class LocalModel:
    """Talks to Ollama on this computer."""

    def __init__(self, http: httpx.AsyncClient, url: str, model: str = "") -> None:
        self._http = http
        self.url = url.rstrip("/")
        self._fixed = model.strip()  # SHARESATHI_OLLAMA_MODEL
        self.model: str | None = None  # the model found at the last look
        self._looked_at: float | None = None
        self._writing = asyncio.Lock()  # one note at a time: Ollama would only queue them

    async def find_model(self, *, fresh: bool = False) -> str | None:
        """The model to write with, or None when Ollama is not running or has no model."""
        now = time.monotonic()
        if fresh or self._looked_at is None or now - self._looked_at >= LOOK_EVERY:
            self._looked_at = now
            self.model = await self._look()
        return self.model

    async def write(self, task: str, facts: str) -> str | None:
        """The model's note on `facts`, or None if there is no model or it failed."""
        model = await self.find_model()
        if model is None:
            return None
        payload = {
            "model": model,
            "messages": [
                {"role": "system", "content": SYSTEM},
                {"role": "user", "content": f"{facts}\n\n{task}"},
            ],
            "stream": False,
            "options": {"temperature": 0.3, "num_predict": MAX_WORDS},
        }
        async with self._writing:
            try:
                response = await self._http.post(f"{self.url}/api/chat", json=payload, timeout=WRITE_TIMEOUT)
            except httpx.HTTPError as exc:
                log.warning("Ollama did not answer: %s", exc.__class__.__name__)
                self._looked_at = None  # look for the model again next time
                return None
        if response.status_code != 200:
            log.warning("Ollama said HTTP %s: %s", response.status_code, response.text[:200])
            self._looked_at = None
            return None
        try:
            content = (response.json().get("message") or {}).get("content")
        except ValueError:
            content = None
        return clean(content) if isinstance(content, str) else None

    async def _look(self) -> str | None:
        installed = await self._models("/api/tags")
        if installed is None:
            return None  # Ollama is not running
        if self._fixed:
            return self._fixed
        loaded = await self._models("/api/ps") or []
        for model in loaded:
            if _writes_text(model):
                return str(model["name"])
        usable = [m for m in installed if _writes_text(m)]
        usable.sort(key=lambda m: str(m.get("modified_at") or ""), reverse=True)
        return str(usable[0]["name"]) if usable else None

    async def _models(self, path: str) -> list[dict[str, Any]] | None:
        try:
            response = await self._http.get(f"{self.url}{path}", timeout=LOOK_TIMEOUT)
            models = response.json().get("models") if response.status_code == 200 else None
        except (httpx.HTTPError, ValueError, AttributeError):
            return None
        if not isinstance(models, list):
            return None
        return [m for m in models if isinstance(m, dict) and isinstance(m.get("name"), str)]


def _writes_text(model: dict[str, Any]) -> bool:
    name = str(model["name"]).lower()
    details = model.get("details") if isinstance(model.get("details"), dict) else {}
    family = str(details.get("family") or "").lower()
    return not any(word in name for word in NOT_FOR_WRITING) and family not in EMBEDDING_FAMILIES


def clean(text: str) -> str | None:
    """The model's text as plain lines: no thinking, no markdown, not too long."""
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL)
    text = re.sub(r"^.*?</think>", "", text, flags=re.DOTALL)  # thinking whose start was cut off
    text = re.sub(r"\*\*|__|`", "", text)
    text = re.sub(r"^\s*#+\s*", "", text, flags=re.MULTILINE)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    if len(text) > MAX_CHARS:
        text = text[:MAX_CHARS].rsplit(" ", 1)[0] + " …"
    return text or None


# ---------- the facts the model gets: plain text, every number worked out already ----------


def _rule_test(test: Summary | None) -> str | None:
    if test is None:
        return None
    if test.yearly_rate is not None and test.bench_yearly_rate is not None:
        rule, bench = f"har saal {messages.frac(test.yearly_rate)}", f"har saal {messages.frac(test.bench_yearly_rate)}"
    else:
        rule, bench = messages.frac(test.total), messages.frac(test.bench_total)
    return f"Is rule ka purane data par test: rule {rule}, NIFTY 50 {bench}."


def _sell_text(status: Status) -> str:
    if status.sell == "trend":
        return "rule ka bikri signal: 200 din ke average ke neeche band hua"
    if status.sell == "trailing":
        return "rule ka bikri signal: record me aane ke baad ke sabse upar ke bhaav se 15% se zyada neeche"
    return "rule ka bikri signal nahi"


def check_facts(
    status: Status, name: str, holding: dict[str, Any] | None, on_list: bool, test: Summary | None
) -> str:
    lines = [
        f"Share: {status.symbol}" + (f" ({name})" if name else ""),
        f"Band bhaav ({messages.long_day(status.day)}): {messages.rupees(status.close, 2)}",
    ]
    if status.sma is not None:
        lines.append(
            f"200 din ka average: {messages.rupees(status.sma, 2)}; band bhaav usse "
            f"{abs(status.close / status.sma - 1) * 100:.1f}% {'upar' if status.close > status.sma else 'neeche'}"
        )
    if status.change is not None and status.bench_change is not None:
        lines.append(
            f"6 mahine ka badlav: {messages.frac(status.change)}; NIFTY 50 ka: {messages.frac(status.bench_change)}"
        )
    lines.append(
        f"6 mahine ka sabse upar band bhaav: {messages.rupees(status.high, 2)}; abhi usse "
        f"{(1 - status.close / status.high) * 100:.1f}% neeche"
    )
    if not status.enough:
        lines.append("200 din ka poora data nahi, isliye rule faisla nahi karta.")
    elif status.buy_ok:
        lines.append("Rule ki kharid ki saari shartein poori hain.")
    else:
        lines.append("Rule ki kharid ki shartein poori nahi: " + ", ".join(messages.rule_problems(status)) + ".")
    lines.append(
        ("Is hafte ki buy list me hai." if on_list else "Is hafte ki buy list me nahi hai.")
        if status.member
        else "NIFTY 100 me nahi hai, isliye hafte ki buy list me nahi aa sakta."
    )
    if holding:
        lines.append(
            f"Reader ke paas: {messages.quantity(holding['quantity'])} share, average "
            f"{messages.rupees(holding['avg_price'], 2)}; {_sell_text(status)}."
        )
    else:
        lines.append("Reader ke paas ye share nahi hai.")
    if line := _rule_test(test):
        lines.append(line)
    return "\n".join(lines)


def portfolio_facts(
    day: date,
    rows: list[Position],
    statuses: dict[str, Status],
    bench_day_change: float | None,
    test: Summary | None,
) -> str:
    total = totals(rows)
    lines = [f"Reader ke shares, {messages.long_day(day)} ke band hone par:"]
    if total.priced:
        lines.append(
            f"Kul: lagaya {messages.rupees(total.invested)}, abhi {messages.rupees(total.value)}, "
            f"P&L {messages.rupees(total.pnl, sign=True)} ({messages.pct(total.pnl_pct)}); "
            f"aaj {messages.rupees(total.day_change, sign=True)} ({messages.pct(total.day_pct)})"
        )
    if bench_day_change is not None:
        lines.append(f"NIFTY 50 aaj: {messages.frac(bench_day_change)}")
    for row in rows:
        line = f"{row.symbol}: {messages.quantity(row.quantity)} share, average {messages.rupees(row.avg_price, 2)}"
        if row.ltp is not None:
            line += (
                f", abhi {messages.rupees(row.ltp, 2)}, P&L {messages.rupees(row.pnl, sign=True)} "
                f"({messages.pct(row.pnl_pct)})"
            )
        status = statuses.get(row.symbol)
        line += f"; {_sell_text(status)}" if status else "; rule ka data nahi"
        lines.append(line)
    if line := _rule_test(test):
        lines.append(line)
    return "\n".join(lines)
