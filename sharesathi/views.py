"""Builds the JSON that the dashboard page shows."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from .collector import Collector
from .market_hours import IST, MarketStatus

KEY_INDICES = (
    ("NIFTY 50", "NIFTY 50"),
    ("NIFTY BANK", "NIFTY BANK"),
    ("INDIA VIX", "INDIA VIX"),
    ("NIFTY NEXT 50", "NIFTY NEXT 50"),
    ("NIFTY MIDCAP 100", "NIFTY MIDCAP 100"),
    ("NIFTY SMLCAP 100", "NIFTY SMALLCAP 100"),
)

# Sector and theme indices for the heatmap: (NSE index name, label).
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

STALE_AFTER = timedelta(minutes=10)
_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def market_now(now: datetime, status: MarketStatus, collector: Collector) -> dict[str, Any]:
    indices = collector.indices.data or {}
    by_name = {row["name"]: row for row in indices.get("indices", [])}
    key = [{**by_name[name], "label": label} for name, label in KEY_INDICES if name in by_name]
    sectors = sorted(
        (
            {**by_name[name], "label": label}
            for name, label in SECTORS
            if name in by_name and by_name[name].get("pct") is not None
        ),
        key=lambda row: row["pct"],
        reverse=True,
    )
    stock_list = collector.stock_list
    return {
        "now": now.isoformat(),
        "status": status.to_dict(),
        "warnings": _warnings(now, status, collector),
        "indices": {"nse_time": indices.get("nse_time"), "key": key, "sectors": sectors}
        if by_name
        else None,
        "market": collector.market.data or None,
        "feeds": {
            "indices": collector.indices.status(),
            "market": collector.market.status(),
            "stock_list": {
                **stock_list.status(),
                "count": (stock_list.data or {}).get("count", 0),
            },
        },
    }


def _warnings(now: datetime, status: MarketStatus, collector: Collector) -> list[str]:
    warnings = []
    if status.warning:
        warnings.append(status.warning)
    for feed in (collector.indices, collector.market):
        if feed.error and feed.data is None:
            warnings.append(f"{feed.label} abhi tak nahi aaya. Wajah: {feed.error}")
        elif feed.error:
            warnings.append(
                f"{feed.label} update nahi ho raha, isliye purana data dikh raha hai. "
                f"Wajah: {feed.error}"
            )
    if status.phase == "open" and collector.indices.data:
        nse_time = _parse(collector.indices.data.get("nse_time"))
        if nse_time and nse_time.date() != now.date():
            warnings.append(
                f"Market khula hona chahiye, par NSE ka data aaj ka nahi hai "
                f"(aakhri data: {_short(nse_time)}). Kya aaj koi chhutti hai?"
            )
        elif nse_time and now - nse_time > STALE_AFTER:
            minutes = int((now - nse_time).total_seconds() // 60)
            warnings.append(f"NSE ka index data {minutes} minute purana hai.")
    market = collector.market.data
    if market and not market.get("etfs_excluded"):
        warnings.append(
            "NSE ki company list abhi download nahi hui, isliye gainers, losers aur "
            "breadth me ETF bhi gine ja rahe hain."
        )
    return warnings


def _parse(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        return datetime.fromisoformat(value).astimezone(IST)
    except ValueError:
        return None


def _short(moment: datetime) -> str:
    """'25 Nov, 3:30 PM' without depending on the computer's language settings."""
    hour = moment.hour % 12 or 12
    half = "AM" if moment.hour < 12 else "PM"
    return f"{moment.day} {_MONTHS[moment.month - 1]}, {hour}:{moment.minute:02d} {half}"
