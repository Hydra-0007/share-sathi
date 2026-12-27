"""Texts of the Telegram messages, in Telegram's HTML format."""

from __future__ import annotations

import html
import math
from datetime import date, datetime, timedelta
from typing import Any

from .collector import Collector
from .market_hours import IST, MarketStatus
from .portfolio import ImportResult, Position
from .portfolio import positions as portfolio_positions
from .portfolio import totals as portfolio_totals
from .signals import Status
from .strategy import PAPER_WEEKS, Result, Session, Summary, max_drop

KEY_INDICES = (
    ("NIFTY 50", "NIFTY 50"),
    ("NIFTY BANK", "NIFTY BANK"),
    ("NIFTY MIDCAP 100", "MIDCAP 100"),
    ("NIFTY SMLCAP 100", "SMALLCAP 100"),
)
VIX = "INDIA VIX"

# Sector and theme indices: (NSE index name, label).
SECTORS = (
    ("NIFTY BANK", "Bank"),
    ("NIFTY PVT BANK", "Private Bank"),
    ("NIFTY PSU BANK", "PSU Bank"),
    ("NIFTY FIN SERVICE", "Financial Services"),
    ("NIFTY CAPITAL MKT", "Capital Market"),
    ("NIFTY IT", "IT"),
    ("NIFTY AUTO", "Auto"),
    ("NIFTY EV", "EV"),
    ("NIFTY PHARMA", "Pharma"),
    ("NIFTY HEALTHCARE", "Healthcare"),
    ("NIFTY FMCG", "FMCG"),
    ("NIFTY CONSUMPTION", "Consumption"),
    ("NIFTY CONSR DURBL", "Consumer Durables"),
    ("NIFTY METAL", "Metal"),
    ("NIFTY COMMODITIES", "Commodities"),
    ("NIFTY OIL AND GAS", "Oil & Gas"),
    ("NIFTY ENERGY", "Energy"),
    ("NIFTY REALTY", "Realty"),
    ("NIFTY HOUSING", "Housing"),
    ("NIFTY INFRA", "Infra"),
    ("NIFTY CEMENT", "Cement"),
    ("NIFTY CHEMICALS", "Chemicals"),
    ("NIFTY MEDIA", "Media"),
    ("NIFTY IND DIGITAL", "Digital"),
    ("NIFTY IND DEFENCE", "Defence"),
    ("NIFTY RAILWAYSPSU", "Railway PSU"),
    ("NIFTY PSE", "Govt Companies (PSE)"),
    ("NIFTY IND TOURISM", "Tourism"),
)

TOP_N = 5
# Share data this much older than the index data gets a note in reports. Normally
# the gap is a few minutes, since all shares are read every 2 minutes.
SHARES_LAG = timedelta(minutes=10)
_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
_WEEKDAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")


# ---------- number and time formats ----------


def esc(text: Any) -> str:
    return html.escape(str(text), quote=False)


def num(value: float | None, decimals: int = 2) -> str:
    """Indian digit grouping: 1,23,45,678.90"""
    if value is None:
        return "–"
    text = f"{abs(value):.{decimals}f}"
    whole, _, fraction = text.partition(".")
    if len(whole) > 3:
        head, groups = whole[:-3], [whole[-3:]]
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        groups.insert(0, head)
        whole = ",".join(groups)
    sign = "−" if value < 0 and float(text) != 0 else ""
    return sign + whole + (f".{fraction}" if fraction else "")


def signed(value: float | None) -> str:
    if value is None:
        return "–"
    return ("+" if value > 0 else "") + num(value)


def pct(value: float | None) -> str:
    return "–" if value is None else f"{signed(value)}%"


def dot(value: float | None) -> str:
    if value is None or value == 0:
        return "⚪"
    return "🟢" if value > 0 else "🔴"


def count(value: float) -> str:
    """Share counts in lakh (L) and crore (Cr)."""
    if value >= 1e7:
        return f"{value / 1e7:.2f} Cr"
    if value >= 1e5:
        return f"{value / 1e5:.2f} L"
    return num(value, 0)


def clock(moment: datetime) -> str:
    moment = moment.astimezone(IST)
    hour = moment.hour % 12 or 12
    return f"{hour}:{moment.minute:02d} {'AM' if moment.hour < 12 else 'PM'}"


def day(moment: datetime) -> str:
    moment = moment.astimezone(IST)
    return f"{_WEEKDAYS[moment.weekday()]} {moment.day} {_MONTHS[moment.month - 1]}"


def when(moment: datetime) -> str:
    moment = moment.astimezone(IST)
    return f"{moment.day} {_MONTHS[moment.month - 1]}, {clock(moment)}"


def wait(seconds: float) -> str:
    minutes = max(0, int(seconds // 60))
    if minutes >= 60:
        return f"{minutes // 60}h {minutes % 60:02d}m"
    return f"{minutes} min"


def parse_time(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        return datetime.fromisoformat(value).astimezone(IST)
    except ValueError:
        return None


# ---------- building blocks ----------


def status_line(status: MarketStatus, now: datetime) -> str:
    left = wait((status.next_event_at - now).total_seconds())
    opens = f"{day(status.next_event_at)}, {clock(status.next_event_at)}"
    if status.kind == "open":
        return f"🟢 <b>Market khula hai</b> · {clock(status.next_event_at)} par band hoga ({left} baaki)"
    if status.kind == "pre_open":
        return f"🟡 <b>Pre-open chal raha hai</b> · market {clock(status.next_event_at)} par khulega"
    if status.kind == "before_open":
        return f"🔴 <b>Market band hai</b> · aaj {clock(status.next_event_at)} par khulega ({left} baaki)"
    if status.kind == "holiday":
        return f"🏖️ <b>Aaj chhutti hai</b> ({esc(status.holiday)}) · market {opens} ko khulega"
    if status.kind == "weekend":
        return f"🔴 <b>Market band hai</b> (weekend) · {opens} ko khulega"
    return f"🔴 <b>Aaj ka market band ho gaya</b> · agli baar {opens} ko khulega"


def status_block(status: MarketStatus, now: datetime) -> str:
    """The status line, plus a warning when holidays.json lacks this year's holidays."""
    line = status_line(status, now)
    if status.warning:
        line += f"\n⚠️ {esc(status.warning)}"
    return line


def index_lines(collector: Collector) -> list[str]:
    lines = []
    for name, label in KEY_INDICES:
        row = collector.index(name)
        if row:
            lines.append(f"{dot(row['pct'])} {label}: <b>{num(row['last'])}</b> ({pct(row['pct'])})")
    vix = collector.index(VIX)
    if vix:
        lines.append(f"🌡️ INDIA VIX (dar ka meter): {num(vix['last'])} ({pct(vix['pct'])})")
    return lines


def breadth_line(collector: Collector) -> str | None:
    breadth = (collector.market.data or {}).get("breadth")
    if not breadth or not breadth.get("total"):
        return None
    up_share = breadth["advances"] / breadth["total"] * 100
    if up_share >= 60:
        mood = "zyadatar share upar"
    elif up_share <= 40:
        mood = "zyadatar share neeche"
    else:
        mood = "mila-jula market"
    return (
        f"📊 Breadth: {num(breadth['advances'], 0)} share upar, "
        f"{num(breadth['declines'], 0)} neeche ({mood})"
    )


def mover_lines(collector: Collector) -> list[str]:
    market = collector.market.data or {}
    lines = []
    for key, title in (("gainers", "🚀 <b>Top gainers</b>"), ("losers", "📉 <b>Top losers</b>")):
        rows = market.get(key) or []
        if rows:
            lines.append(title)
            lines += [f"• {esc(r['symbol'])} ₹{num(r['ltp'])} ({pct(r['pct'])})" for r in rows[:TOP_N]]
    active = market.get("active") or []
    if active:
        lines.append("💰 <b>Sabse zyada trading</b>")
        lines += [
            f"• {esc(r['symbol'])} ₹{num(r['value_cr'], 0)} Cr ({pct(r['pct'])})" for r in active[:3]
        ]
    return lines


def sector_lines(collector: Collector) -> list[str]:
    rows = []
    for name, label in SECTORS:
        row = collector.index(name)
        if row and row.get("pct") is not None:
            rows.append((row["pct"], label))
    if len(rows) < 6:
        return []
    rows.sort(reverse=True)
    best = ", ".join(f"{esc(label)} {pct(value)}" for value, label in rows[:3])
    worst = ", ".join(f"{esc(label)} {pct(value)}" for value, label in reversed(rows[-3:]))
    return ["🏭 <b>Sectors</b>", f"Aage: {best}", f"Peeche: {worst}"]


def watchlist_lines(symbols: list[str], collector: Collector) -> list[str]:
    if not symbols:
        return []
    lines = ["⭐ <b>Aapki watchlist</b>"]
    for symbol in symbols:
        quote = collector.quotes.get(symbol)
        if quote:
            lines.append(f"{dot(quote['pct'])} {esc(symbol)} ₹{num(quote['ltp'])} ({pct(quote['pct'])})")
        else:
            lines.append(f"⚪ {esc(symbol)}: abhi data nahi hai")
    return lines


def data_time_line(collector: Collector) -> str | None:
    """The time of the index data, plus a note when the share data is behind it."""
    moment = parse_time((collector.indices.data or {}).get("nse_time"))
    if not moment:
        return None
    line = f"<i>NSE data: {when(moment)}</i>"
    if not collector.market.data:
        return line + "\n⚠️ Shares ka data abhi tak nahi aaya."
    shares = parse_time(collector.market.data.get("nse_time")) or collector.market.fetched_at
    if shares and moment - shares > SHARES_LAG:
        return (
            line + f"\n⚠️ Shares ka data purana hai ({when(shares)} ka). "
            "Breadth, gainers, losers aur watchlist ke price tab ke hain."
        )
    return line


def overview_lines(collector: Collector) -> list[str]:
    """Key indices, VIX and breadth."""
    lines = index_lines(collector)
    breadth = breadth_line(collector)
    return lines + [breadth] if breadth else lines


def _join(*blocks: list[str] | str | None) -> str:
    """Join text blocks with a blank line between them, skipping empty ones."""
    parts = []
    for block in blocks:
        if block:
            parts.append(block if isinstance(block, str) else "\n".join(block))
    return "\n\n".join(parts)


NO_DATA = "NSE ka data abhi tak nahi aaya. Thodi der me dobara poochho."


# ---------- complete messages ----------


def market_report(
    heading: str,
    now: datetime,
    status: MarketStatus,
    collector: Collector,
    watchlist: list[str],
    holdings: list[dict[str, Any]] | None = None,
) -> str:
    top = f"<b>{heading}</b>\n{status_block(status, now)}"
    if not collector.indices.data:
        return _join(top, NO_DATA)
    return _join(
        top,
        overview_lines(collector),
        mover_lines(collector),
        sector_lines(collector),
        portfolio_summary(positions(holdings or [], collector), now),
        watchlist_lines(watchlist, collector),
        data_time_line(collector),
    )


def morning_brief(now: datetime, status: MarketStatus, collector: Collector, watchlist: list[str]) -> str:
    top = f"☀️ <b>Good morning!</b>\n{status_block(status, now)}"
    if not collector.indices.data:
        return _join(top, NO_DATA)
    last = parse_time(collector.indices.data.get("nse_time"))
    heading = f"<b>Pichla close ({day(last)})</b>" if last else "<b>Pichla close</b>"
    return _join(top, [heading, *overview_lines(collector)], watchlist_lines(watchlist, collector))


def holiday_note(now: datetime, status: MarketStatus) -> str:
    return _join("🏖️ <b>Aaj NSE band hai</b>", status_block(status, now))


def opening_update(now: datetime, status: MarketStatus, collector: Collector, watchlist: list[str]) -> str:
    return _join(
        f"🔔 <b>Market khul gaya</b>\n{status_block(status, now)}",
        overview_lines(collector),
        watchlist_lines(watchlist, collector),
        data_time_line(collector),
    )


def quote_text(symbol: str, quote: dict[str, Any], name: str) -> str:
    lines = [f"<b>{esc(symbol)}</b>" + (f" · {esc(name)}" if name else "")]
    lines.append(f"₹<b>{num(quote['ltp'])}</b>  {dot(quote['pct'])} {signed(quote['change'])} ({pct(quote['pct'])})")
    if quote.get("low") is not None and quote.get("high") is not None:
        lines.append(f"Aaj ka range: {num(quote['low'])} – {num(quote['high'])} · Open {num(quote.get('open'))}")
    if quote.get("low_52w") and quote.get("high_52w"):
        lines.append(f"52 hafte ka range: {num(quote['low_52w'])} – {num(quote['high_52w'])}")
    if quote.get("volume"):
        lines.append(f"Volume: {count(quote['volume'])} shares · ₹{num(quote['value_cr'])} Cr")
    moment = parse_time(quote.get("time"))
    if moment:
        lines.append(f"<i>NSE data: {when(moment)}</i>")
    return "\n".join(lines)


def price_alert_line(alert: dict[str, Any], quote: dict[str, Any]) -> str:
    side = "upar" if alert["direction"] == "above" else "neeche"
    return (
        f"🎯 <b>Price alert: {esc(alert['symbol'])}</b> ₹{num(quote['ltp'])} par hai. "
        f"Aapka level tha: ₹{num(alert['price'])} se {side}."
    )


def move_line(symbol: str, quote: dict[str, Any]) -> str:
    up = quote["pct"] > 0
    return (
        f"{'🚀' if up else '📉'} <b>{esc(symbol)}</b> aaj {pct(quote['pct'])} "
        f"{'upar' if up else 'neeche'} hai: ₹{num(quote['ltp'])}"
    )


def index_move_line(name: str, row: dict[str, Any]) -> str:
    up = row["pct"] > 0
    return (
        f"{'📈' if up else '📉'} <b>{esc(name)}</b> aaj {pct(row['pct'])} "
        f"{'upar' if up else 'neeche'} hai: {num(row['last'])}"
    )


def outage_alert(stale: dict[str, datetime | None], now: datetime, warning: str | None) -> str:
    """`stale` maps "index" and/or "shares" to when that data last changed, if known."""
    today = [moment for moment in stale.values() if moment and moment.date() == now.date()]
    since = f"{clock(min(today))} se" if len(today) == len(stale) else "aaj subah se"
    first = f"⚠️ NSE se {' aur '.join(stale)} ka naya data nahi aa raha ({since})."
    lines = [f"{first} App khud dobara koshish kar raha hai."]
    if "shares" in stale:
        lines.append("Tab tak price alerts aur watchlist alerts nahi aayenge.")
    if warning:  # today may be a holiday that holidays.json does not know
        lines.append(f"Ho sakta hai aaj chhutti ho. {esc(warning)}")
    return "\n".join(lines)


def outage_over(names: list[str]) -> str:
    return f"✅ NSE ka {' aur '.join(names)} data phir se aane laga."


def startup_message(now: datetime, status: MarketStatus) -> str:
    return _join("✅ <b>Share Sathi chalu ho gaya.</b>", status_block(status, now), "Commands dekhne ke liye /help bhejo.")


def wake_test(now: datetime) -> str:
    """Sent by the wake test that start.bat offers the first time."""
    return _join(
        f"⏰ <b>Wake test: {clock(now)}</b>",
        "Windows ne time par Share Sathi ka test chalaya, aur internet bhi mil gaya.",
        "Agar laptop us waqt Sleep me tha, to wo apne aap jaag gaya. Subah 8:30 wala wake bhi aise hi chalega.",
    )


# ---------- your shares ----------

NOT_AN_ORDER = "<i>Ye sirf aapka hisaab hai. Isse koi order nahi lagta.</i>"
HOLDINGS_FILE_STEPS = (
    "Groww app me Profile → Reports → Stock Holding Statement download karke yahan bhejo."
)
NO_HOLDINGS = (
    "Abhi aapke record me koi share nahi hai.\n"
    f"{HOLDINGS_FILE_STEPS}\n"
    "Ya ek-ek share likho: <code>/buy TCS 10 3500</code> (10 share, ₹3,500 ke bhaav par)."
)


def rupees(value: float | None, decimals: int = 0, *, sign: bool = False) -> str:
    """₹12,345, or with `sign` +₹12,345 and −₹12,345."""
    if value is None:
        return "–"
    shown = round(value, decimals)
    prefix = "−" if shown < 0 else ("+" if sign and shown > 0 else "")
    return f"{prefix}₹{num(abs(value), decimals)}"


def quantity(value: float) -> str:
    return num(value, 0) if value == int(value) else f"{value:g}"


def positions(holdings: list[dict[str, Any]], collector: Collector) -> list[Position]:
    return portfolio_positions(holdings, collector.quotes, parse_time)


def _day_label(rows: list[Position], now: datetime) -> str:
    """'Aaj' while prices are from today, else the day they are from."""
    times = [p.as_of for p in rows if p.as_of]
    latest = max(times) if times else None
    return "Aaj" if latest is None or latest.date() == now.date() else day(latest)


def portfolio_summary(rows: list[Position], now: datetime) -> list[str]:
    """Two lines for reports: today's change and the total profit or loss."""
    total = portfolio_totals(rows)
    if not total.priced:
        return []
    day_change = f"{rupees(total.day_change, sign=True)} ({pct(total.day_pct)})"
    overall = f"{rupees(total.pnl, sign=True)} ({pct(total.pnl_pct)})"
    line = f"{dot(total.day_change)} {_day_label(rows, now)}: {day_change} · Kul P&amp;L: {overall}"
    return ["💼 <b>Aapka portfolio</b>", line]


def position_line(row: Position) -> str:
    head = f"<b>{esc(row.symbol)}</b> {quantity(row.quantity)} × {rupees(row.avg_price, 2)}"
    if row.ltp is None:
        return f"⚪ {head} · abhi price nahi hai"
    return (
        f"{dot(row.pnl)} {head} → {rupees(row.ltp, 2)} · "
        f"{rupees(row.pnl, sign=True)} ({pct(row.pnl_pct)})"
    )


def portfolio_text(rows: list[Position], now: datetime, sells: dict[str, str] | None = None) -> str:
    """/portfolio. `sells` has the rule's sell signals by symbol, or is None before the rule has data."""
    if not rows:
        return NO_HOLDINGS
    total = portfolio_totals(rows)
    top = ["💼 <b>Aapka portfolio</b>"]
    if total.priced:
        day_change = f"{rupees(total.day_change, sign=True)} ({pct(total.day_pct)})"
        top += [
            f"Lagaya: {rupees(total.invested)} · Abhi: {rupees(total.value)}",
            f"{dot(total.pnl)} Kul P&amp;L: <b>{rupees(total.pnl, sign=True)}</b> ({pct(total.pnl_pct)})",
            f"{dot(total.day_change)} {_day_label(rows, now)}: {day_change}",
        ]
    if total.priced < total.count:
        top.append(f"{total.count - total.priced} share ka price nahi mila, wo total me nahi hain.")
    times = [p.as_of for p in rows if p.as_of]
    foot = [f"<i>Price: NSE, {when(max(times))}</i>"] if times else []
    lines = []
    for p in rows:
        lines.append(position_line(p))
        if sells and p.symbol in sells:
            lines.append(f"   ⚠️ Rule ka bikri signal: {SELL_TEXT.get(sells[p.symbol], sells[p.symbol])}")
    rule = []
    if sells:
        rule = ["⚠️ = rule ka bikri signal, pichle band bhaav par. Detail: <code>/check SYMBOL</code>"]
    elif sells is not None:
        rule = ["Rule ke hisaab se abhi kisi share par bikri signal nahi. Detail: <code>/check SYMBOL</code>"]
    return _join(top, lines, rule + foot + [NOT_AN_ORDER])


def import_summary(result: ImportResult, rows: list[Position]) -> str:
    total = portfolio_totals(rows)
    lines = [f"✅ <b>{len(result.holdings)} share record me aa gaye.</b> Purana record isse badal diya."]
    if total.priced:
        lines.append(
            f"Lagaya: {rupees(total.invested)} · Abhi: {rupees(total.value)} · "
            f"P&amp;L: {rupees(total.pnl, sign=True)} ({pct(total.pnl_pct)})"
        )
    if result.unknown:
        more = f" (aur {len(result.unknown) - 10})" if len(result.unknown) > 10 else ""
        lines.append(
            "Ye NSE par nahi mile, inhe chhod diya: " + esc(", ".join(result.unknown[:10])) + more
        )
    lines += ["Poora haal: /portfolio", NOT_AN_ORDER]
    return "\n".join(lines)


def no_holdings_table(preview: list[list[str]]) -> str:
    need = (
        "Is file me shares ki table nahi mili. Usme ye columns chahiye: "
        "share ka naam (ya ISIN ya symbol), quantity, aur average price."
    )
    lines = [need]
    if preview:
        lines.append("File ki pehli lines:")
        lines += [f"<code>{esc(' | '.join(row))}</code>" for row in preview]
    lines.append(HOLDINGS_FILE_STEPS)
    return "\n".join(lines)


def help_text(move_threshold: float) -> str:
    move = f"{move_threshold:g}%" if move_threshold > 0 else "band"
    return _join(
        [
            "<b>Share Sathi commands</b>",
            "/market – abhi market ka haal",
            "/price TCS – kisi share ka price. Sirf <code>TCS</code> likhna bhi chalega",
            "/picks – hafte ki buy list (NIFTY 100 me se, ek tay rule se)",
            "/rule – buy list ka rule, aur purane data par uska test",
            "/paper – paper trading: nakli paise se rule aazmao (<code>/paper start 50000</code>)",
            "/portfolio – aapke shares aur unka P&amp;L",
            "/buy TCS 10 3500 – record me share jodo (10 share, ₹3,500 par)",
            "/sell TCS 5 – record se share hatao (<code>/sell TCS all</code> se saare)",
            "Groww ka Stock Holding Statement file bhejo – saare shares ek saath record me",
            "/watchlist – aapki list ke shares",
            "/add TCS INFY – list me share jodo",
            "/remove TCS – list se share hatao",
            "/alert TCS above 4000 – price alert (above ya below)",
            "/alerts – aapke saare price alerts",
            "/delalert 3 – alert number 3 hatao",
            f"/move 3 – watchlist ka share kitne % hile to alert aaye (abhi: {move})",
            "/check TCS – share rule ke hisaab se kaisa hai, aur aapke AI model ki raay",
            "/ai – aapke laptop ka AI model (Ollama) mila ya nahi",
        ],
        [
            "<b>Apne aap aane wale messages</b>",
            "8:45 AM – subah ki report",
            "9:20 AM – market khulne ke baad ka haal",
            "3:45 PM – market band hone ki report, aapke portfolio ke saath",
            "Hafte ke aakhri trading day ki shaam – buy list, aur paper trading ka hisaab",
            "Roz shaam NSE ka data aane ke baad – aapke shares par rule ka bikri signal, watchlist me "
            "rule ka badlav, aur AI ka portfolio summary",
            f"Market time me – watchlist share {move} hile, NIFTY 50 har 1% hile, ya aapka price alert lage",
        ],
        "<i>Data NSE ka hai, 1–3 minute late. /buy aur /sell sirf hisaab rakhte hain, "
        "koi order nahi lagate. Ye investment advice nahi hai.</i>",
    )


# ---------- the buy list, its test, and paper trading ----------

LOADING = (
    "Buy list ke liye NSE se 5 saal ka data aa raha hai. Pehli baar isme 15–20 minute lagte hain, "
    "kyunki NSE ko dheere-dheere poochna padta hai. Thodi der baad dobara bhejo."
)
NOT_ADVICE = "<i>Ye pakka nahi hai aur investment advice nahi hai. Faisla aapka.</i>"
PAPER_NOTE = "<i>Ye nakli paisa hai. Koi order nahi lagta.</i>"
PAPER_USAGE = (
    "Aise likho: <code>/paper start 50000</code> (₹50,000 nakli paisa). "
    "Utna hi likho jitna asli me lagane ka soch rahe ho, ₹5,000 se ₹10 crore tak."
)
PAPER_NOT_RUNNING = (
    "Paper trading abhi chal nahi rahi. Isme app buy list ke shares nakli paise se khareedta aur bechta hai, "
    "taaki asli paisa lagane se pehle dikhe ki rule kaisa chalta hai.\n" + PAPER_USAGE
)
REASONS = {
    "trailing": "kharid ke baad ke sabse upar ke bhaav se 15% neeche band hua",
    "trend": "200 din ke average ke neeche band hua",
}
RULE_LINES = (
    "📐 <b>Buy list ka rule</b> (NIFTY 100 ke shares)",
    (
        "Kharid: share 200 din ke average se upar band ho, pichle 6 mahine me NIFTY 50 se zyada badha ho, "
        "aur 6 mahine ke sabse upar ke bhaav se 15% se kam neeche ho. Inme se jo NIFTY 50 se sabse aage "
        "hain, aise 5 shares."
    ),
    (
        "Bikri: kharid ke baad ke sabse upar ke bhaav se 15% neeche band ho, ya 200 din ke average ke "
        "neeche band ho."
    ),
    (
        "List har hafte ke aakhri trading day ki shaam aati hai. Kharid aur bikri agle trading day ke "
        "opening bhaav par."
    ),
)
SURVIVORSHIP = (
    "⚠️ Test aaj ki NIFTY 100 list par hai. Jo companies beech me NIFTY 100 se bahar hui, wo isme nahi hain, "
    "isliye result asli se thoda achha dikh sakta hai. Purana result aage ki guarantee nahi hai."
)


def frac(value: float | None) -> str:
    """A fraction as a signed percent: 0.123 -> +12.30%."""
    return pct(None if value is None else value * 100)


def long_day(moment: date) -> str:
    return f"{moment.day} {_MONTHS[moment.month - 1]} {moment.year}"


def _rates(test: Summary) -> str:
    if test.yearly_rate is not None and test.bench_yearly_rate is not None:
        return f"rule har saal {frac(test.yearly_rate)}, NIFTY 50 {frac(test.bench_yearly_rate)}"
    return f"rule {frac(test.total)}, NIFTY 50 {frac(test.bench_total)}"


def rule_is_behind(test: Summary) -> bool:
    if test.yearly_rate is not None and test.bench_yearly_rate is not None:
        return test.yearly_rate < test.bench_yearly_rate
    return test.total < test.bench_total


def test_line(test: Summary) -> str:
    since = f"{_MONTHS[test.start.month - 1]} {test.start.year}"
    line = f"Rule ka purane data par test ({since} se): {_rates(test)}."
    if rule_is_behind(test):
        line += " ❗ Is test me rule NIFTY 50 se peeche raha."
    return f"{line} Poora report: /rule"


def weekly_list(list_day: date, picks: list[dict[str, Any]], test: Summary | None) -> str:
    lines = [f"📋 <b>Hafte ki buy list</b> · {day(_noon(list_day))} ke close par"]
    if picks:
        lines.append("NIFTY 100 me se wo shares jo rule pass karte hain:")
        for n, p in enumerate(picks, start=1):
            sector = f" · {esc(p['sector'])}" if p.get("sector") else ""
            lines.append(
                f"{n}. <b>{esc(p['symbol'])}</b> {rupees(p['price'], 2)} · 6 mahine me {frac(p['change'])} "
                f"(NIFTY 50 {frac(p['bench_change'])}) · 200 din ke average se "
                f"{p['above_sma'] * 100:.1f}% upar{sector}"
            )
    else:
        lines.append("Is hafte koi share rule pass nahi karta. Rule ke hisaab se abhi naya kuch nahi kharidna.")
    if test:
        lines.append(test_line(test))
    lines += ["Nakli paise se aazmao: /paper", NOT_ADVICE]
    return "\n".join(lines)


def rule_report(test: Summary) -> str:
    capital = rupees(test.capital)
    if test.yearly_rate is not None and test.bench_yearly_rate is not None:
        rule_rate, bench_rate = f"har saal {frac(test.yearly_rate)}", f"har saal {frac(test.bench_yearly_rate)}"
    else:
        rule_rate, bench_rate = frac(test.total), frac(test.bench_total)
    verdict = (
        "❗ Is test me rule NIFTY 50 se peeche raha. Seedha NIFTY 50 index fund isse behtar raha."
        if rule_is_behind(test)
        else "✅ Is test me rule NIFTY 50 se aage raha."
    )
    if test.max_drop > test.bench_max_drop:
        verdict += " Rule me sabse badi girawat NIFTY 50 se zyada thi."
    period = f"{long_day(test.start)} se {long_day(test.end)} tak, {capital} se."
    bench_drop = frac(-test.bench_max_drop)
    bench_note = "NIFTY 50 ka hisaab NIFTYBEES ke bhaav se hai, jo NIFTY 50 ko follow karne wala ETF hai."
    test_block = [
        "🧪 <b>Purane data par test</b>",
        f"{period} Groww ke kharche ke saath, tax se pehle. {bench_note}",
        f"Rule: {capital} → {rupees(test.value)} · {rule_rate} · sabse badi girawat {frac(-test.max_drop)}",
        f"NIFTY 50: {capital} → {rupees(test.bench_value)} · {bench_rate} · sabse badi girawat {bench_drop}",
        verdict,
    ]
    years = ["Saal dar saal (rule / NIFTY 50):"]
    for n, year in enumerate(test.years):
        label = str(year.year)
        if n == 0 and (year.first.month, year.first.day) > (1, 7):
            label += f" ({year.first.day} {_MONTHS[year.first.month - 1]} se)"
        elif n == len(test.years) - 1 and (year.last.month, year.last.day) < (12, 24):
            label += f" ({year.last.day} {_MONTHS[year.last.month - 1]} tak)"
        years.append(f"{label}: {frac(year.rule)} / {frac(year.bench)}")
    trades = []
    if test.trades:
        held = f" · ek share average {test.average_days:.0f} din rakha" if test.average_days else ""
        trades.append(
            f"Trades: {test.trades} · munafe me {test.wins} ({test.wins / test.trades * 100:.0f}%)"
            f"{held} · kharche {rupees(test.charges)}"
        )
    return _join(list(RULE_LINES), test_block, years, trades + [SURVIVORSHIP])


def _noon(moment: date) -> datetime:
    return datetime(moment.year, moment.month, moment.day, 12, tzinfo=IST)


def _paper_week(start: date, end: date) -> int:
    return math.ceil((end - start).days / 7)


def _holding_line(h: Any) -> str:
    return (
        f"{dot(h.pnl)} <b>{esc(h.symbol)}</b> {h.quantity} × {rupees(h.price, 2)} → {rupees(h.last, 2)} · "
        f"{rupees(h.pnl, sign=True)} ({pct(h.pnl_pct)})"
    )


def _trade_line(t: Any) -> str:
    return (
        f"{dot(t.pnl)} <b>{esc(t.symbol)}</b> {t.quantity} × {rupees(t.sell_price, 2)} · "
        f"{rupees(t.pnl, sign=True)} ({pct(t.pnl_pct)}) · {REASONS.get(t.reason, t.reason)}"
    )


def _next_steps(result: Result) -> list[str]:
    lines = [
        f"Agle trading day subah bikega: <b>{esc(s)}</b> ({REASONS.get(r, r)})" for s, r in result.to_sell.items()
    ]
    if result.to_buy:
        lines.append("Agle trading day subah nakli kharid: " + ", ".join(f"<b>{esc(s)}</b>" for s in result.to_buy))
    return lines


def paper_status(start: date, result: Result, test: Summary | None, *, since: date | None = None) -> str:
    """Paper trading so far. With `since`, also what was sold after that day (for the weekly report)."""
    capital = result.capital
    week = _paper_week(start, result.end)
    head = (
        f"📝 <b>Paper trading</b> · hafta {week} / {PAPER_WEEKS} (nakli paisa)"
        if week
        else "📝 <b>Paper trading</b> (nakli paisa) · abhi shuru hui"
    )
    top = [head, f"Shuru: {rupees(capital)} ({day(_noon(start))}) · Abhi: {rupees(result.value)}"]
    if result.first_trade:
        pnl, bench_pnl = result.value - capital, result.bench_value - capital
        lead = (pnl - bench_pnl) / capital * 100
        top += [
            f"{dot(pnl)} Kharche ke baad: {rupees(pnl, sign=True)} ({pct(pnl / capital * 100)})",
            f"Utna hi NIFTY 50 me: {rupees(bench_pnl, sign=True)} ({pct(bench_pnl / capital * 100)})",
            f"{dot(lead)} NIFTY 50 se {abs(lead):.2f}% {'aage' if lead >= 0 else 'peeche'}",
            f"Sabse badi girawat: {frac(-max_drop([s.value for s in result.sessions]))}",
        ]
    holdings = sorted(result.holdings.values(), key=lambda h: -h.value)
    held = ["<b>Abhi ke nakli shares</b>", *map(_holding_line, holdings)] if holdings else []
    sold = [t for t in result.trades if since is not None and t.sold_on > since]
    week_sales = ["<b>Is hafte beche</b>", *map(_trade_line, sold)] if sold else []
    record = []
    if result.trades:
        wins = sum(1 for t in result.trades if t.pnl > 0)
        record.append(
            f"Ab tak {len(result.trades)} trades poore: {wins} munafe me, {len(result.trades) - wins} nuksaan me "
            f"· kharche {rupees(result.charges)}"
        )
    steps = _next_steps(result)
    if not result.first_trade and not result.to_buy:
        steps.append("Pehli nakli kharid hafte ki list ke baad, agle trading day subah hogi.")
    if week >= PAPER_WEEKS and test:
        steps.append(f"Purane test se milao: {_rates(test)}. /rule")
    return _join(top, held, week_sales, record + steps, PAPER_NOTE)


def paper_activity(sessions: list[Session]) -> str | None:
    """Paper trades and sell decisions of the given sessions. None if nothing happened."""
    lines = []
    for session in sessions:
        parts = []
        if session.bought:
            bought = ", ".join(f"<b>{esc(h.symbol)}</b> {h.quantity} × {rupees(h.price, 2)}" for h in session.bought)
            parts.append(f"Khareede: {bought}")
        parts += [f"Beche: {_trade_line(t)}" for t in session.sold]
        if session.skipped:
            parts.append("Paise kam the, nahi khareede: " + ", ".join(esc(s) for s in session.skipped))
        parts += [
            f"Agle trading day subah bikega: <b>{esc(s)}</b> ({REASONS.get(r, r)})" for s, r in session.sell_signals
        ]
        if parts:
            lines += [f"<b>{day(_noon(session.day))}</b>", *parts]
    if not lines:
        return None
    return "\n".join(["📝 <b>Paper trading</b> (nakli paisa)", *lines, PAPER_NOTE])


def paper_final(start: date, result: Result, test: Summary | None) -> str:
    capital = result.capital
    total, bench_total = result.value / capital - 1, result.bench_value / capital - 1
    drop = max_drop([s.value for s in result.sessions])
    lines = [
        f"🏁 <b>Paper trading: {PAPER_WEEKS} hafte poore</b> ({day(_noon(start))} se {day(_noon(result.end))} tak)",
        f"Rule: {frac(total)} · NIFTY 50: {frac(bench_total)} (same samay, same paisa, kharche ke baad)",
        f"{'✅' if total >= bench_total else '❌'} Kharche ke baad NIFTY 50 se aage",
    ]
    if test:
        lines.append(
            f"{'✅' if drop <= test.max_drop else '❌'} Sabse badi girawat ({frac(-drop)}) purane test ki "
            f"sabse badi girawat ({frac(-test.max_drop)}) se zyada nahi"
        )
    lines += [
        f"{PAPER_WEEKS} hafte chhota time hai. Ek achha ya bura daur kismat se bhi aa sakta hai.",
        "Asli paisa lagana hai ya nahi, faisla aapka. Lagao to chhoti raqam se shuru karna.",
        "Paper trading chalti rahegi. Band karne ke liye: /paper stop",
        PAPER_NOTE,
    ]
    return "\n".join(lines)


def paper_started(capital: float, result: Result, test: Summary | None) -> str:
    lines = [f"✅ <b>Paper trading shuru</b>: {rupees(capital)} nakli paisa."]
    if result.to_buy:
        lines.append(
            "Agle trading day subah in shares ki nakli kharid hogi: "
            + ", ".join(f"<b>{esc(s)}</b>" for s in result.to_buy)
        )
    else:
        lines.append("Pehli nakli kharid is hafte ki list ke baad, agle trading day subah hogi.")
    lines += [
        "Kharid ya bikri ke din message aayega, aur har hafte ke aakhri trading day ki shaam hisaab.",
        f"{PAPER_WEEKS} hafte baad report card aayega. Haal dekhne ke liye: /paper",
    ]
    if test:
        lines.append(f"Isi raqam par purana test: {_rates(test)}. Poora report: /rule")
    lines.append(PAPER_NOTE)
    return "\n".join(lines)


def paper_already_running(start: date) -> str:
    return (
        f"Paper trading pehle se chal rahi hai ({day(_noon(start))} se). Haal: /paper\n"
        "Nayi shuru karni hai to pehle <code>/paper stop</code> bhejo."
    )


def paper_stopped(start: date | None, result: Result | None) -> str:
    lines = ["⏹️ <b>Paper trading band ho gayi.</b>"]
    if start and result and result.first_trade:
        total = result.value / result.capital - 1
        bench_total = result.bench_value / result.capital - 1
        lines.append(
            f"{day(_noon(start))} se {day(_noon(result.end))} tak: rule {frac(total)}, NIFTY 50 {frac(bench_total)} "
            "(kharche ke baad)"
        )
    lines.append("Naya shuru karne ke liye: <code>/paper start 50000</code>")
    return "\n".join(lines)


# ---------- the rule for one share: /check, your shares, your watchlist ----------

SELL_TEXT = {
    "trend": "200 din ke average ke neeche band hua",
    "trailing": "record me aane ke baad ke sabse upar ke band bhaav se 15% se zyada neeche",
}
CHECK_USAGE = "Kaunsa share? Jaise: <code>/check TCS</code>"


def rule_problems(status: Status) -> list[str]:
    """Which of the buy list's conditions a share does not meet."""
    found = []
    if not status.above_sma:
        found.append("200 din ke average ke neeche")
    if not status.ahead:
        found.append("6 mahine me NIFTY 50 se peeche")
    if not status.near_high:
        found.append("6 mahine ke sabse upar ke bhaav se 15% se zyada neeche")
    return found


def _tick(ok: bool) -> str:
    return "✅" if ok else "❌"


def _verdict(status: Status, on_list: bool) -> str:
    if not status.enough:
        return "<b>Rule:</b> 200 din ka poora data nahi, isliye rule is share par kuch nahi kehta."
    if not status.buy_ok:
        return "<b>Rule:</b> kharid ki shartein poori nahi (" + ", ".join(rule_problems(status)) + ")."
    if not status.member:
        return "<b>Rule:</b> kharid ki saari shartein poori. Par ye NIFTY 100 me nahi, isliye hafte ki list me nahi aata."
    if on_list:
        return "<b>Rule:</b> kharid ki saari shartein poori, aur ye is hafte ki buy list me hai."
    return (
        "<b>Rule:</b> kharid ki saari shartein poori. Hafte ki list me inme se NIFTY 50 se sabse aage "
        "wale 5 shares aate hain: /picks"
    )


def check_text(
    status: Status, name: str, holding: dict[str, Any] | None, on_list: bool, test: Summary | None
) -> str:
    """/check: where one share stands against the rule, at its latest close."""
    head = f"🔎 <b>{esc(status.symbol)}</b>" + (f" · {esc(name)}" if name else "")
    lines = [head, f"{day(_noon(status.day))} ka band bhaav: {rupees(status.close, 2)}"]
    if status.sma is None:
        lines.append("❌ 200 din ka average: itne din ka data nahi")
    else:
        gap = status.close / status.sma - 1
        side = "upar" if gap > 0 else "neeche"
        lines.append(
            f"{_tick(status.above_sma)} 200 din ka average {rupees(status.sma, 2)}: "
            f"band bhaav usse {abs(gap) * 100:.1f}% {side}"
        )
    if status.change is not None and status.bench_change is not None:
        lines.append(f"{_tick(status.ahead)} 6 mahine me {frac(status.change)}, NIFTY 50 {frac(status.bench_change)}")
    lines.append(
        f"{_tick(status.near_high)} 6 mahine ke sabse upar ke bhaav {rupees(status.high, 2)} se "
        f"{(1 - status.close / status.high) * 100:.1f}% neeche (15% tak chalta hai)"
    )
    lines.append(_verdict(status, on_list))
    if holding:
        held = f"💼 Aapke paas {quantity(holding['quantity'])} share (average {rupees(holding['avg_price'], 2)})."
        if status.sell:
            lines.append(f"{held} ⚠️ <b>Rule ka bikri signal:</b> {SELL_TEXT.get(status.sell, status.sell)}.")
        elif status.peak:
            lines.append(
                f"{held} Rule ka bikri signal nahi. Record me aane ({long_day(holding['since'])}) ke baad "
                f"sabse upar band bhaav {rupees(status.peak, 2)}, abhi usse "
                f"{(1 - status.close / status.peak) * 100:.1f}% neeche (15% par signal)."
            )
    if test:
        lines.append(test_line(test))
    lines.append(NOT_ADVICE)
    return "\n".join(lines)


def check_download(symbol: str) -> str:
    return f"⏳ {esc(symbol)} ka 5 saal ka data NSE se aa raha hai. Isme 10–20 second lagte hain."


def rule_signals(day_: date, sells: list[Status], watch: list[Status], test: Summary | None) -> str:
    """The evening message: new sell signals on your shares, and watchlist shares that changed."""
    blocks: list[list[str] | str | None] = []
    if sells:
        lines = [f"⚠️ <b>Rule ka bikri signal</b> · {day(_noon(day_))} ke band bhaav par"]
        for st in sells:
            lines.append(f"<b>{esc(st.symbol)}</b> {rupees(st.close, 2)}: {SELL_TEXT.get(st.sell or '', st.sell)}")
        blocks.append(lines)
    if watch:
        lines = [f"👀 <b>Watchlist me rule ka badlav</b> · {day(_noon(day_))} ke band bhaav par"]
        for st in watch:
            if st.buy_ok:
                lines.append(f"📈 <b>{esc(st.symbol)}</b> ab rule ki kharid ki saari sharton me hai")
            else:
                why = ", ".join(rule_problems(st)) or "200 din ka poora data nahi"
                lines.append(f"📉 <b>{esc(st.symbol)}</b> ab kharid ki sharton me nahi: {why}")
        blocks.append(lines)
    first = (sells or watch)[0].symbol
    blocks.append([f"Detail: <code>/check {esc(first)}</code>"] + ([test_line(test)] if test else []) + [NOT_ADVICE])
    return _join(*blocks)


# ---------- your local AI model (Ollama) ----------

AI_THINKING = "🤖 Aapke AI model ki raay aa rahi hai. Laptop par isme ek-do minute lag sakte hain."
AI_FAILED = (
    "🤖 AI model ne jawab nahi diya. Upar ke numbers aur rule ka haal pakka hai. "
    "/ai se dekho model chal raha hai ya nahi."
)
AI_WARNING = "<i>Ye AI ki raay hai, galat ho sakti hai. Pakke numbers upar wale message me hain.</i>"


def ai_note(model: str | None, text: str) -> str:
    """The AI's note for /check."""
    return _join(f"🤖 <b>AI ki raay</b> · {esc(model or 'AI')}", esc(text), AI_WARNING)


def ai_summary(day_: date, model: str | None, text: str) -> str:
    """The evening portfolio summary written by the AI."""
    return _join(
        f"🤖 <b>Aapke shares, {day(_noon(day_))}</b> · AI ({esc(model or 'AI')})",
        esc(text),
        "<i>Ye AI ki raay hai, galat ho sakti hai. Pakke numbers: /portfolio</i>",
    )


def ai_status(url: str, model: str | None) -> str:
    """/ai"""
    if model:
        return _join(
            f"🤖 Aapka AI model mila: <b>{esc(model)}</b> (Ollama, {esc(url)})",
            "Ye /check ke saath share ka haal samjhata hai, aur roz shaam aapke shares ka chhota summary "
            "likhta hai. Buy ya sell ka faisla ye nahi karta. Wo rule karta hai, aur faisla aapka.",
            "Doosra model chahiye to SHARESATHI_OLLAMA_MODEL me uska naam likho.",
        )
    return _join(
        f"🤖 Ollama me koi AI model nahi mila ({esc(url)}).",
        "Ollama chal raha hai? Usme koi model download kiya hai? Command: "
        "<code>ollama pull MODEL_KA_NAAM</code>",
        "AI ke bina bhi /check aur saare signals chalte hain, bas AI ki raay nahi aati.",
    )
