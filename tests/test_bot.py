from __future__ import annotations

import pytest

from sharesathi.bot import Bot
from sharesathi.telegram_setup import TelegramConfig

from .helpers import CHAT_ID, TOKEN, quote


@pytest.fixture
def bot(tmp_path, store, collector, calendar) -> Bot:
    collector.quotes = {
        "TCS": quote("TCS", 4000.0, pct=1.2),
        "HDFCBANK": quote("HDFCBANK", 1700.0, pct=-0.4),
    }
    collector.names = {
        "TCS": "Tata Consultancy Services Limited",
        "HDFCBANK": "HDFC Bank Limited",
    }
    config = TelegramConfig(token=TOKEN, chat_id=CHAT_ID)
    return Bot(None, config, tmp_path / "telegram.json", store, collector, calendar)  # type: ignore[arg-type]


def test_price_by_symbol_or_company_name(bot):
    assert "<b>TCS</b>" in bot.reply("TCS")
    assert "<b>HDFCBANK</b>" in bot.reply("/price hdfc bank")
    assert "nahi mila" in bot.reply("/price no such company")


def test_watchlist_add_and_remove(bot, store):
    reply = bot.reply("/add TCS NOPE")
    assert "joda: TCS" in reply
    assert "NOPE" in reply  # reported as unknown
    assert store.watchlist() == ["TCS"]

    assert "hataya: TCS" in bot.reply("/remove TCS")
    assert store.watchlist() == []


def test_price_alert(bot, store):
    assert "pehle se sach" in bot.reply("/alert TCS above 3900")  # TCS is at 4000 already
    assert "Alert #1" in bot.reply("/alert TCS above 4100")
    assert store.price_alerts()[0]["direction"] == "above"
    assert "#1" in bot.reply("/alerts")
    assert "Alert hataya: #1" in bot.reply("/delalert 1")
    assert store.price_alerts() == []


def test_unknown_command(bot):
    assert "/help" in bot.reply("/dance")
