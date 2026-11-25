"""Texts of the Telegram messages, in Telegram's HTML format."""

from __future__ import annotations

import html
from datetime import datetime, timedelta
from typing import Any

from .collector import Collector
from .market_hours import IST, MarketStatus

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
    heading: str, now: datetime, status: MarketStatus, collector: Collector, watchlist: list[str]
) -> str:
    top = f"<b>{heading}</b>\n{status_block(status, now)}"
    if not collector.indices.data:
        return _join(top, NO_DATA)
    return _join(
        top,
        overview_lines(collector),
        mover_lines(collector),
        sector_lines(collector),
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
    lines = [
        f"⚠️ NSE se {' aur '.join(stale)} ka naya data nahi aa raha ({since}). "
        "App khud dobara koshish kar raha hai."
    ]
    if "shares" in stale:
        lines.append("Tab tak price alerts aur watchlist alerts nahi aayenge.")
    if warning:  # today may be a holiday that holidays.json does not know
        lines.append(f"Ho sakta hai aaj chhutti ho. {esc(warning)}")
    return "\n".join(lines)


def outage_over(names: list[str]) -> str:
    return f"✅ NSE ka {' aur '.join(names)} data phir se aane laga."


def startup_message(now: datetime, status: MarketStatus) -> str:
    return _join("✅ <b>Share Sathi chalu ho gaya.</b>", status_block(status, now), "Commands dekhne ke liye /help bhejo.")


def help_text(move_threshold: float) -> str:
    move = f"{move_threshold:g}%" if move_threshold > 0 else "band"
    return _join(
        [
            "<b>Share Sathi commands</b>",
            "/market – abhi market ka haal",
            "/price TCS – kisi share ka price. Sirf <code>TCS</code> likhna bhi chalega",
            "/watchlist – aapki list ke shares",
            "/add TCS INFY – list me share jodo",
            "/remove TCS – list se share hatao",
            "/alert TCS above 4000 – price alert (above ya below)",
            "/alerts – aapke saare price alerts",
            "/delalert 3 – alert number 3 hatao",
            f"/move 3 – watchlist ka share kitne % hile to alert aaye (abhi: {move})",
        ],
        [
            "<b>Apne aap aane wale messages</b>",
            "8:45 AM – subah ki report",
            "9:20 AM – market khulne ke baad ka haal",
            "3:45 PM – market band hone ki report",
            f"Market time me – watchlist share {move} hile, NIFTY 50 har 1% hile, ya aapka price alert lage",
        ],
        "<i>Data NSE ka hai, 1–3 minute late. Ye investment advice nahi hai.</i>",
    )
