"""The Telegram bot: connects your Telegram account and answers your commands."""

from __future__ import annotations

import asyncio
import logging
import re
import secrets
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from . import ai, messages, portfolio, signals
from .ai import LocalModel
from .collector import Collector
from .market_hours import MarketCalendar, now_ist
from .messages import esc, num, quantity, rupees
from .research import NotReady, Research
from .store import Store
from .telegram_api import FileTooLarge, TelegramApi, TelegramError, TelegramTokenError
from .telegram_setup import TelegramConfig
from .telegram_setup import save as save_config

log = logging.getLogger(__name__)

COMMANDS = [
    ("market", "Abhi market ka haal"),
    ("price", "Share ka price, jaise /price TCS"),
    ("picks", "Hafte ki buy list"),
    ("rule", "Buy list ka rule aur purane data par test"),
    ("paper", "Paper trading: nakli paise se rule aazmao"),
    ("portfolio", "Aapke shares aur P&L"),
    ("buy", "Record me share jodo, jaise /buy TCS 10 3500"),
    ("sell", "Record se share hatao, jaise /sell TCS 5"),
    ("watchlist", "Aapki watchlist ke shares"),
    ("add", "Watchlist me jodo, jaise /add TCS INFY"),
    ("remove", "Watchlist se hatao, jaise /remove TCS"),
    ("alert", "Price alert, jaise /alert TCS above 4000"),
    ("alerts", "Aapke price alerts"),
    ("delalert", "Alert hatao, jaise /delalert 3"),
    ("move", "Kitne % move par alert aaye, jaise /move 3"),
    ("check", "Share rule ke hisaab se kaisa hai, jaise /check TCS"),
    ("ai", "Aapka AI model (Ollama) mila ya nahi"),
    ("help", "Saare commands"),
]

STALE_AFTER_SECONDS = 600  # skip messages sent long before the app started
MAX_WATCHLIST = 50
MAX_ALERTS = 50
MAX_PAIRING_TRIES = 10  # wrong codes allowed from one Telegram chat
DEFAULT_MOVE_THRESHOLD = 3.0
ABOVE_WORDS = {"above", "upar", "over", ">", ">="}
BELOW_WORDS = {"below", "neeche", "niche", "under", "<", "<="}
_PRICE = re.compile(r"(?:rs\.?|₹)?\s*([0-9][0-9,]*(?:\.[0-9]+)?)", re.IGNORECASE)


def move_threshold(store: Store) -> float:
    """How big a % move of a watchlist share triggers an alert. 0 means off."""
    try:
        return float(store.get_meta("move_threshold") or DEFAULT_MOVE_THRESHOLD)
    except ValueError:
        return DEFAULT_MOVE_THRESHOLD


class Bot:
    def __init__(
        self,
        api: TelegramApi,
        config: TelegramConfig,
        config_path: Path,
        store: Store,
        collector: Collector,
        calendar: MarketCalendar,
        research: Research | None = None,
        ai_model: LocalModel | None = None,
    ) -> None:
        self._api = api
        self._config = config
        self._config_path = config_path
        self._store = store
        self._collector = collector
        self._calendar = calendar
        self._research = research
        self._ai = ai_model
        self._background: set[asyncio.Task[None]] = set()  # AI notes being written
        self._username = ""
        # Until your Telegram is connected, the bot waits for this code.
        self._pair_code = None if config.chat_id else f"{secrets.randbelow(10**6):06d}"
        self._wrong_codes: dict[int, int] = {}
        self._ignored_chats: set[int] = set()
        self._handlers: dict[str, Callable[[list[str]], str]] = {
            "start": self._help,
            "help": self._help,
            "market": self._market,
            "price": self._price,
            "watchlist": self._watchlist,
            "list": self._watchlist,
            "add": self._add,
            "remove": self._remove,
            "alert": self._alert,
            "alerts": self._alerts,
            "delalert": self._delete_alert,
            "move": self._move,
            "portfolio": self._portfolio,
            "holdings": self._portfolio,
            "buy": self._buy,
            "sell": self._sell,
            "picks": self._picks,
            "buylist": self._picks,
            "rule": self._rule,
            "paper": self._paper,
        }

    async def send(self, text: str) -> bool:
        """Send a message to your Telegram. Returns False if it was not sent."""
        if self._config.chat_id is None:
            return False
        try:
            await self._api.send_message(self._config.chat_id, text)
        except TelegramTokenError:
            raise
        except TelegramError as exc:
            log.warning("Telegram message not sent: %s", exc)
            return False
        return True

    async def run(self, *, until_paired: bool = False) -> None:
        """Answer your messages, for as long as the app runs.

        With `until_paired` (start.bat's first-time setup), only connect your Telegram
        account, then return. The app in the background answers everything after that.
        """
        me = await self._connect()
        self._username = str(me.get("username") or "")
        if self._config.chat_id is None:
            self._show_pairing_steps()
        elif until_paired:
            return
        else:
            now = now_ist()
            await self.send(messages.startup_message(now, self._calendar.status(now)))
            print(f"Telegram bot @{self._username} se juda hai. Messages aapke Telegram par aayenge.")
        offset = self._load_offset()
        failures = 0
        while True:
            try:
                updates = await self._api.get_updates(offset)
                failures = 0
            except TelegramTokenError:
                raise
            except TelegramError as exc:
                failures += 1
                if failures == 1 or failures % 30 == 0:
                    log.warning("Telegram not reachable: %s", exc)
                await asyncio.sleep(min(60, 5 * failures))
                continue
            for update in updates:
                update_id = update.get("update_id")
                if isinstance(update_id, int):
                    offset = max(offset or 0, update_id + 1)
                try:
                    await self._handle(update)
                except TelegramTokenError:
                    raise
                except Exception:
                    log.exception("Could not answer a Telegram message")
                if until_paired and self._config.chat_id is not None:
                    break  # the rest is for the app in the background
            if updates and offset is not None:
                # Remember where we stopped, so a restart does not answer the
                # same messages twice.
                self._store.set_meta("telegram_offset", str(offset))
            if until_paired and self._config.chat_id is not None:
                return

    def _load_offset(self) -> int | None:
        try:
            return int(self._store.get_meta("telegram_offset") or "")
        except ValueError:
            return None

    async def _connect(self) -> dict[str, Any]:
        delay = 5
        while True:
            try:
                me = await self._api.get_me()
                await self._api.delete_webhook()
                await self._api.set_commands(COMMANDS)
                return me
            except TelegramTokenError:
                raise
            except TelegramError as exc:
                log.warning("Telegram not reachable: %s. Trying again in %d seconds", exc, delay)
                await asyncio.sleep(delay)
                delay = min(delay * 2, 300)

    def _show_pairing_steps(self) -> None:
        link = f"https://t.me/{self._username}?start={self._pair_code}"
        print(
            "\n================ Telegram se jodo (sirf pehli baar) ================\n"
            f"1. Phone ya computer par ye link kholo: {link}\n"
            "2. Telegram me START button dabao.\n"
            f"Link na khule to Telegram me @{self._username} kholo aur ye bhejo: /start {self._pair_code}\n"
            "Judte hi yahan aur Telegram par message aa jayega.\n"
        )
        log.info("Waiting for you to connect Telegram to bot @%s", self._username)

    async def _handle(self, update: dict[str, Any]) -> None:
        message = update.get("message")
        if not isinstance(message, dict):
            return
        chat_id = (message.get("chat") or {}).get("id")
        text = str(message.get("text") or "").strip()
        document = message.get("document")
        if not isinstance(chat_id, int) or not (text or isinstance(document, dict)):
            return
        if time.time() - float(message.get("date") or 0) > STALE_AFTER_SECONDS:
            log.info("Skipped an old Telegram message")
            return
        if self._config.chat_id is None:
            if text:
                await self._try_pairing(chat_id, text, message.get("from") or {})
            return
        if chat_id != self._config.chat_id:
            # The bot only talks to you. Anyone else who finds it gets no reply.
            if chat_id not in self._ignored_chats:
                self._ignored_chats.add(chat_id)
                log.info("Ignored a message from another Telegram account (chat %s)", chat_id)
            return
        if isinstance(document, dict):
            await self._api.send_message(chat_id, await self._import_holdings(document))
            return
        command, args = _command(text)
        if command == "check":
            await self._check_command(chat_id, args)
            return
        if command == "ai":
            model = await self._ai.find_model(fresh=True) if self._ai else None
            await self._api.send_message(chat_id, messages.ai_status(self._ai.url if self._ai else "", model))
            return
        await self._api.send_message(chat_id, self.reply(text))

    async def _import_holdings(self, document: dict[str, Any]) -> str:
        """Read your shares from a holdings file you sent, such as Groww's statement."""
        size = document.get("file_size")
        file_id = document.get("file_id")
        if (isinstance(size, int) and size > portfolio.MAX_FILE_BYTES) or not isinstance(file_id, str):
            return "Ye file bahut badi hai. Holdings statement ki Excel (.xlsx) ya CSV file bhejo."
        isin_symbols = self._store.isin_symbols()
        if not isin_symbols or not self._collector.quotes:
            return "NSE ki company list ya prices abhi tak nahi aaye. Thodi der baad file dobara bhejo."
        try:
            data = await self._api.download_file(file_id, portfolio.MAX_FILE_BYTES)
        except FileTooLarge:
            return "Ye file bahut badi hai. Holdings statement ki Excel (.xlsx) ya CSV file bhejo."
        except TelegramTokenError:
            raise
        except TelegramError as exc:
            log.warning("Could not download a file from Telegram: %s", exc)
            return "Telegram se file nahi le paya. Thodi der baad dobara bhejo."
        names = self._collector.names
        try:
            rows = await asyncio.to_thread(portfolio.read_rows, data)
            result = portfolio.find_holdings(
                rows,
                isin_symbols=isin_symbols,
                symbols=set(self._collector.quotes) | set(names),
                names=names,
            )
        except portfolio.UnreadableFile as exc:
            return esc(str(exc))
        except portfolio.NoHoldingsTable as exc:
            return messages.no_holdings_table(exc.preview)
        if not result.holdings:
            unknown = f" In naamon ka NSE share nahi mila: {esc(', '.join(result.unknown[:10]))}" if result.unknown else ""
            return "Is file me koi share nahi mila, isliye purana record nahi badla." + unknown
        self._store.replace_holdings(result.holdings, now_ist())
        log.info("Imported %d holdings from a file", len(result.holdings))
        return messages.import_summary(result, self._positions())

    async def _try_pairing(self, chat_id: int, text: str, sender: dict[str, Any]) -> None:
        if self._wrong_codes.get(chat_id, 0) >= MAX_PAIRING_TRIES:
            return
        words = text.split()
        is_start = bool(words) and words[0].split("@")[0].lower() == "/start"
        code = words[-1] if words and (len(words) == 1 or (is_start and len(words) == 2)) else None
        if code != self._pair_code:
            self._wrong_codes[chat_id] = self._wrong_codes.get(chat_id, 0) + 1
            if is_start:
                await self._api.send_message(
                    chat_id,
                    "Jodne ke liye computer ki kaali window me likha code bhejo, jaise: "
                    "<code>/start 123456</code>",
                )
            return
        self._config.chat_id = chat_id
        self._config.owner_name = str(sender.get("first_name") or "")
        save_config(self._config_path, self._config)
        self._pair_code = None
        print(f"Telegram jud gaya ({self._config.owner_name or 'aapka account'}). Ab messages Telegram par aayenge.")
        log.info("Telegram connected")
        await self._api.send_message(
            chat_id,
            "✅ <b>Jud gaya!</b> Ab Share Sathi ke messages yahan aayenge.\n\n"
            + messages.help_text(move_threshold(self._store)),
        )

    # ---------- commands ----------

    def reply(self, text: str) -> str:
        """The answer to one message from you."""
        command, args = _command(text)
        handler = self._handlers.get(command)
        if handler is None:
            return "Ye command samajh nahi aaya. Saare commands ke liye /help bhejo."
        return handler(args)

    def _help(self, args: list[str]) -> str:
        return messages.help_text(move_threshold(self._store))

    def _market(self, args: list[str]) -> str:
        now = now_ist()
        return messages.market_report(
            "Market abhi",
            now,
            self._calendar.status(now),
            self._collector,
            self._store.watchlist(),
            self._store.holdings(),
        )

    # ---------- the buy list and paper trading (no real orders) ----------

    def _picks(self, args: list[str]) -> str:
        return self._research.list_text() if self._research else messages.LOADING

    def _rule(self, args: list[str]) -> str:
        return self._research.rule_text() if self._research else messages.LOADING

    def _paper(self, args: list[str]) -> str:
        if self._research is None:
            return messages.LOADING
        word = args[0].lower() if args else ""
        if not word:
            return self._research.paper_text()
        if word in ("start", "shuru"):
            amount = _parse_price(args[1]) if len(args) == 2 else None
            if amount is None:
                return messages.PAPER_USAGE
            return self._research.start_paper(amount, now_ist())
        if word in ("stop", "band"):
            return self._research.stop_paper(now_ist())
        return messages.PAPER_USAGE

    # ---------- your shares (a record only; nothing here places an order) ----------

    def _positions(self) -> list[portfolio.Position]:
        return messages.positions(self._store.holdings(), self._collector)

    def _portfolio(self, args: list[str]) -> str:
        return messages.portfolio_text(self._positions(), now_ist(), self._sell_signals())

    def _sell_signals(self) -> dict[str, str] | None:
        """The rule's sell signals on your shares, at the latest close. None before the rule has data."""
        market = self._research.market if self._research else None
        if market is None:
            return None
        found = {}
        for holding in self._store.holdings():
            status = signals.status(market, holding["symbol"], holding["since"])
            if status is not None and status.day == market.days[-1] and status.sell:
                found[holding["symbol"]] = status.sell
        return found

    # ---------- /check ----------

    async def check(self, args: list[str]) -> tuple[str, str | None]:
        """The /check answer, and the facts for your AI model's note (None: nothing to explain)."""
        if not args:
            return messages.CHECK_USAGE, None
        research = self._research
        if research is None or research.market is None:
            return messages.LOADING, None
        symbol, suggestions = self._check_symbol(args, research)
        if symbol is None:
            query = esc(" ".join(args))
            if suggestions:
                listed = ", ".join(f"<code>{esc(s)}</code>" for s in suggestions)
                return f"'{query}' se ye share mile: {listed}\nJaise: <code>/check {esc(suggestions[0])}</code>", None
            return f"'{query}' naam ka koi NSE share nahi mila. NSE symbol likho, jaise TCS, INFY, RELIANCE.", None
        holding = next((h for h in self._store.holdings() if h["symbol"] == symbol), None)
        try:
            status = await research.check(symbol, holding["since"] if holding else None)
        except NotReady:
            return messages.LOADING, None
        if status is None:
            return f"{esc(symbol)} ka purana data NSE se nahi mila. Thodi der baad dobara bhejo.", None
        name = self._collector.names.get(symbol, "")
        on_list = research.on_latest_list(symbol)
        text = messages.check_text(status, name, holding, on_list, research.test)
        return text, ai.check_facts(status, name, holding, on_list, research.test)

    def _check_symbol(self, args: list[str], research: Research) -> tuple[str | None, list[str]]:
        exact = "".join(args).upper().strip(",")
        market = research.market
        known = self._collector.names.keys() | self._collector.quotes.keys()
        if exact in known or (market is not None and exact in market.stocks):
            return exact, []
        return self._find(" ".join(args))

    async def _check_command(self, chat_id: int, args: list[str]) -> None:
        research = self._research
        if args and research is not None:
            symbol, _ = self._check_symbol(args, research)
            if symbol is not None and research.needs_download(symbol):
                await self._api.send_message(chat_id, messages.check_download(symbol))
        text, facts = await self.check(args)
        model = await self._ai.find_model() if self._ai and facts else None
        await self._api.send_message(chat_id, text + (f"\n\n{messages.AI_THINKING}" if model else ""))
        if model and facts:
            task = asyncio.create_task(self._send_ai_note(chat_id, facts))
            self._background.add(task)  # keep a reference until it is done
            task.add_done_callback(self._background.discard)

    async def _send_ai_note(self, chat_id: int, facts: str) -> None:
        assert self._ai is not None
        try:
            note = await self._ai.write(ai.CHECK_TASK, facts)
            reply = messages.ai_note(self._ai.model, note) if note else messages.AI_FAILED
            await self._api.send_message(chat_id, reply)
        except Exception:
            log.exception("Could not send the AI's note")

    def _buy(self, args: list[str]) -> str:
        usage = "Aise likho: <code>/buy TCS 10 3500</code> (10 share, ₹3,500 ke bhaav par)"
        if len(args) != 3:
            return usage
        symbol = args[0].upper().strip(",")
        if symbol not in self._collector.quotes and symbol not in self._collector.names:
            return f"{esc(symbol)} naam ka NSE share nahi mila. {usage}"
        bought, price = _parse_quantity(args[1]), _parse_price(args[2])
        if bought is None or price is None:
            return usage
        holding = self._store.record_buy(symbol, bought, price, now_ist())
        return (
            f"📝 Record me joda: {esc(symbol)} {quantity(bought)} share, {rupees(price, 2)} par.\n"
            f"Ab {esc(symbol)}: {quantity(holding['quantity'])} share, "
            f"average {rupees(holding['avg_price'], 2)}.\n{messages.NOT_AN_ORDER}"
        )

    def _sell(self, args: list[str]) -> str:
        usage = (
            "Aise likho: <code>/sell TCS 5</code> (5 share), <code>/sell TCS all</code> (saare), "
            "ya bechne ka bhaav bhi: <code>/sell TCS 5 4100</code>"
        )
        if not 2 <= len(args) <= 3:
            return usage
        symbol = args[0].upper().strip(",")
        everything = args[1].lower() in ("all", "sab", "saare")
        sold = None if everything else _parse_quantity(args[1])
        price = _parse_price(args[2]) if len(args) == 3 else None
        if (sold is None and not everything) or (len(args) == 3 and price is None):
            return usage
        before = self._store.record_sale(symbol, sold, now_ist())
        if before is None:
            return f"{esc(symbol)} aapke record me nahi hai. Apne shares: /portfolio"
        taken = before["quantity"] if sold is None else min(sold, before["quantity"])
        left = before["quantity"] - taken
        if left > 0:
            lines = [f"📝 Record se hataya: {esc(symbol)} {quantity(taken)} share. Bache: {quantity(left)}."]
        else:
            lines = [f"📝 Record se hataya: {esc(symbol)} ke saare {quantity(taken)} share."]
        if price is not None:
            gain = (price - before["avg_price"]) * taken
            lines.append(
                f"{messages.dot(gain)} Is sale par P&amp;L: {rupees(gain, sign=True)} "
                f"(average {rupees(before['avg_price'], 2)} tha)"
            )
        lines.append(messages.NOT_AN_ORDER)
        return "\n".join(lines)

    def _price(self, args: list[str]) -> str:
        if not args:
            return "Kaunsa share? Jaise: <code>/price TCS</code>"
        if not self._collector.quotes:
            return "NSE ka data abhi tak nahi aaya. Thodi der me dobara poochho."
        symbols = [arg.upper().strip(",") for arg in args]
        if len(symbols) > 1 and all(symbol in self._collector.quotes for symbol in symbols):
            return "\n\n".join(self._quote(symbol) for symbol in symbols[:5])
        query = " ".join(args)
        symbol, suggestions = self._find(query)
        if symbol:
            return self._quote(symbol)
        if suggestions:
            listed = ", ".join(f"<code>{esc(s)}</code>" for s in suggestions)
            return f"'{esc(query)}' se ye share mile: {listed}\nJaise: <code>/price {esc(suggestions[0])}</code>"
        return f"'{esc(query)}' naam ka koi NSE share nahi mila. NSE symbol likho, jaise TCS, INFY, RELIANCE."

    def _quote(self, symbol: str) -> str:
        quote = self._collector.quotes.get(symbol)
        if quote is None:
            return f"{esc(symbol)} ka data nahi mila."
        return messages.quote_text(symbol, quote, self._collector.names.get(symbol, ""))

    def _find(self, query: str) -> tuple[str | None, list[str]]:
        """Match a symbol or company name. Returns (symbol, suggestions)."""
        quotes, names = self._collector.quotes, self._collector.names
        exact = query.strip().upper()
        for candidate in (exact, exact.replace(" ", "")):
            if candidate in quotes:
                return candidate, []
        words = query.lower().split()
        compact = exact.replace(" ", "")
        matches = {
            symbol
            for symbol, name in names.items()
            if symbol in quotes and all(word in name.lower() for word in words)
        }
        if len(compact) >= 2:
            matches |= {symbol for symbol in quotes if symbol.startswith(compact)}
        # The most traded shares first: they are the likely match.
        ranked = sorted(matches, key=lambda s: quotes[s].get("value_cr") or 0, reverse=True)
        if len(ranked) == 1:
            return ranked[0], []
        return None, ranked[:5]

    def _watchlist(self, args: list[str]) -> str:
        symbols = self._store.watchlist()
        if not symbols:
            return "Watchlist khali hai. Share jodne ke liye: <code>/add TCS INFY</code>"
        return "\n".join(messages.watchlist_lines(symbols, self._collector))

    def _add(self, args: list[str]) -> str:
        if not args:
            return "Kaunsa share jodna hai? Jaise: <code>/add TCS INFY</code>"
        current = self._store.watchlist()
        added, already, unknown, full = [], [], [], []
        for arg in args:
            symbol = arg.upper().strip(",")
            if symbol not in self._collector.quotes and symbol not in self._collector.names:
                unknown.append(arg)
            elif symbol in current or symbol in added:
                already.append(symbol)
            elif len(current) + len(added) >= MAX_WATCHLIST:
                full.append(symbol)
            else:
                self._store.add_to_watchlist(symbol, now_ist())
                added.append(symbol)
        lines = []
        if added:
            lines.append("✅ Watchlist me joda: " + ", ".join(added))
        if already:
            lines.append("Pehle se list me hai: " + ", ".join(already))
        if full:
            lines.append(f"Watchlist me {MAX_WATCHLIST} se zyada share nahi ho sakte. Nahi joda: " + ", ".join(full))
        if unknown:
            lines.append(
                "Ye NSE symbol nahi mile: " + esc(", ".join(unknown))
                + ". Symbol dhoondhne ke liye naam bhejo, jaise <code>/price hdfc bank</code>"
            )
        return "\n".join(lines)

    def _remove(self, args: list[str]) -> str:
        if not args:
            return "Kaunsa share hatana hai? Jaise: <code>/remove TCS</code>"
        removed, missing = [], []
        for arg in args:
            symbol = arg.upper().strip(",")
            (removed if self._store.remove_from_watchlist(symbol) else missing).append(symbol)
        lines = []
        if removed:
            lines.append("🗑️ Watchlist se hataya: " + ", ".join(removed))
        if missing:
            lines.append("Ye list me the hi nahi: " + esc(", ".join(missing)))
        return "\n".join(lines)

    def _alert(self, args: list[str]) -> str:
        usage = "Aise likho: <code>/alert TCS above 4000</code> ya <code>/alert TCS below 3500</code>"
        if len(args) not in (2, 3):
            return usage
        symbol = args[0].upper()
        quote = self._collector.quotes.get(symbol)
        if quote is None:
            return f"{esc(symbol)} naam ka NSE share nahi mila. {usage}"
        price = _parse_price(args[-1])
        if price is None:
            return usage
        ltp = quote["ltp"]
        if len(args) == 3:
            word = args[1].lower()
            if word in ABOVE_WORDS:
                direction = "above"
            elif word in BELOW_WORDS:
                direction = "below"
            else:
                return usage
            if (direction == "above" and ltp >= price) or (direction == "below" and ltp <= price):
                return f"{esc(symbol)} abhi ₹{num(ltp)} par hai, to ye baat pehle se sach hai. Alert nahi banaya."
        else:
            if price == ltp:
                return f"{esc(symbol)} abhi ₹{num(ltp)} par hi hai. Koi aur price do. {usage}"
            direction = "above" if price > ltp else "below"
        if len(self._store.price_alerts()) >= MAX_ALERTS:
            return f"{MAX_ALERTS} se zyada alert nahi ban sakte. Purane alert /delalert se hatao."
        alert_id = self._store.add_price_alert(symbol, direction, price, now_ist())
        side = "upar" if direction == "above" else "neeche"
        return (
            f"✅ Alert #{alert_id} bana: {esc(symbol)} ₹{num(price)} se {side} gaya to message aayega. "
            f"Abhi ka price: ₹{num(ltp)}"
        )

    def _alerts(self, args: list[str]) -> str:
        alerts = self._store.price_alerts()
        if not alerts:
            return "Koi price alert nahi hai. Banane ke liye: <code>/alert TCS above 4000</code>"
        lines = ["🎯 <b>Aapke price alerts</b>"]
        for alert in alerts:
            quote = self._collector.quotes.get(alert["symbol"])
            side = "upar" if alert["direction"] == "above" else "neeche"
            current = f" (abhi ₹{num(quote['ltp'])})" if quote else ""
            lines.append(f"#{alert['id']} {esc(alert['symbol'])} ₹{num(alert['price'])} se {side}{current}")
        lines.append("Hatane ke liye: <code>/delalert number</code>")
        return "\n".join(lines)

    def _delete_alert(self, args: list[str]) -> str:
        ids = [int(arg.lstrip("#")) for arg in args if arg.lstrip("#").isdigit()]
        if not ids:
            return "Kaunsa alert hatana hai? Number /alerts me dikhta hai. Jaise: <code>/delalert 3</code>"
        deleted = [alert_id for alert_id in ids if self._store.delete_price_alert(alert_id)]
        missing = [alert_id for alert_id in ids if alert_id not in deleted]
        lines = []
        if deleted:
            lines.append("🗑️ Alert hataya: " + ", ".join(f"#{i}" for i in deleted))
        if missing:
            lines.append("Ye alert number nahi mile: " + ", ".join(f"#{i}" for i in missing))
        return "\n".join(lines)

    def _move(self, args: list[str]) -> str:
        if not args:
            current = move_threshold(self._store)
            state = f"{current:g}% hile to alert aata hai" if current > 0 else "move alerts band hain"
            return (
                f"Abhi watchlist ka share {state}. Badalne ke liye: <code>/move 2</code>. "
                "Band karne ke liye: <code>/move off</code>"
            )
        word = args[0].lower().rstrip("%")
        if word in ("off", "band", "0"):
            self._store.set_meta("move_threshold", "0")
            return "Watchlist move alerts band kar diye. Chalu karne ke liye: <code>/move 3</code>"
        try:
            value = float(word)
        except ValueError:
            value = -1.0
        if not 0.5 <= value <= 20:
            return "0.5 se 20 ke beech number do, jaise <code>/move 3</code>"
        self._store.set_meta("move_threshold", f"{value:g}")
        return f"✅ Ab watchlist ka share {value:g}% hile to alert aayega."


def _command(text: str) -> tuple[str, list[str]]:
    """The command and its words. A plain share name means "show its price"."""
    if text.startswith("/"):
        parts = text[1:].split(maxsplit=1)
        command = parts[0].split("@")[0].lower() if parts else ""
        return command, parts[1].split() if len(parts) > 1 else []
    return "price", text.split()


def _parse_quantity(text: str) -> float | None:
    try:
        value = float(text.replace(",", ""))
    except ValueError:
        return None
    return value if 0 < value < 1e9 else None  # also rejects nan and infinity


def _parse_price(text: str) -> float | None:
    match = _PRICE.fullmatch(text.strip())
    if not match:
        return None
    try:
        value = float(match.group(1).replace(",", ""))
    except ValueError:
        return None
    return value if value > 0 else None
