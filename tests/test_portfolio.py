"""Reading holdings files, the portfolio commands and the profit and loss."""

from __future__ import annotations

import asyncio
import io
import time
import zipfile

import openpyxl
import pytest

from sharesathi import messages, portfolio
from sharesathi.bot import Bot
from sharesathi.portfolio import (
    Holding,
    NoHoldingsTable,
    UnreadableFile,
    find_holdings,
    read_rows,
)
from sharesathi.telegram_setup import TelegramConfig

from .helpers import CHAT_ID, TOKEN, index_data, ist, quote

NOW = ist(2026, 11, 25, 15, 50)
ISINS = {"INE467B01029": "TCS", "INE040A01034": "HDFCBANK", "INE009A01021": "INFY"}
NAMES = {
    "TCS": "Tata Consultancy Services Limited",
    "HDFCBANK": "HDFC Bank Limited",
    "INFY": "Infosys Limited",
}

# Laid out like a broker's statement: a few lines about the account, then the table.
STATEMENT = [
    ["Stock Holding Statement"],
    ["Name", "Test User"],
    ["Client code", "ABC123"],
    ["Holdings as on", "25 Nov 2026"],
    [None],
    [
        "Stock Name",
        "ISIN",
        "Quantity",
        "Average buy price",
        "Buy value",
        "Closing price",
        "Closing value",
        "Unrealised P&L",
    ],
    ["Tata Consultancy Services Ltd.", "INE467B01029", 10, 3500, 35000, 4012.5, 40125, 5125],
    ["HDFC Bank Ltd.", "INE040A01034", 20, 1650.5, 33010, 1700, 34000, 990],
    ["Old Delisted Co Ltd", "INE000X01011", 5, 100, 500, None, None, None],
    ["Total", None, None, None, 68510, None, 74125, 6115],
]


def xlsx(rows: list[list[object]]) -> bytes:
    """A real Excel file, made by openpyxl."""
    book = openpyxl.Workbook()
    sheet = book.active
    for row in rows:
        sheet.append(row)
    buffer = io.BytesIO()
    book.save(buffer)
    return buffer.getvalue()


def find(rows: list[list[str]]) -> portfolio.ImportResult:
    return find_holdings(rows, isin_symbols=ISINS, symbols=set(NAMES), names=NAMES)


# ---------- reading files ----------


def test_statement_from_an_excel_file():
    result = find(read_rows(xlsx(STATEMENT)))

    assert result.holdings == [Holding("HDFCBANK", 20, 1650.5), Holding("TCS", 10, 3500)]
    assert result.unknown == ["INE000X01011 / Old Delisted Co Ltd"]


def test_csv_with_company_names_only():
    data = b"Company Name,Qty,Avg Price\nHDFC Bank Limited,5,\"1,600.00\"\nInfosys Ltd,3,1450\n"
    assert find(read_rows(data)).holdings == [Holding("HDFCBANK", 5, 1600), Holding("INFY", 3, 1450)]


def test_kite_style_csv_with_symbols():
    data = b"Instrument,Qty.,Avg. cost,LTP,Cur. val,P&L\nTCS,10,3500,4012.5,40125,5125\n"
    assert find(read_rows(data)).holdings == [Holding("TCS", 10, 3500)]


def test_two_lots_of_one_share_are_added_up():
    rows = [["Symbol", "Quantity", "Avg Price"], ["TCS", "10", "3500"], ["TCS", "10", "4000"]]
    assert find(rows).holdings == [Holding("TCS", 20, 3750)]


def test_excel_file_with_inline_text_cells():
    """Some programs write text into the cells themselves instead of a shared list."""
    sheet = (
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>'
        '<row r="1"><c r="A1" t="inlineStr"><is><t>Symbol</t></is></c>'
        '<c r="C1" t="inlineStr"><is><t>Qty</t></is></c>'
        '<c r="D1" t="inlineStr"><is><t>Avg. Price</t></is></c></row>'
        '<row r="2"><c r="A2" t="inlineStr"><is><t>INFY</t></is></c>'
        '<c r="C2"><v>7</v></c><c r="D2"><v>1500.25</v></c></row>'
        "</sheetData></worksheet>"
    )
    workbook = (
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        '<sheets><sheet name="Holdings" sheetId="1" r:id="rId1"/></sheets></workbook>'
    )
    links = (
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="worksheet" Target="/xl/worksheets/data.xml"/></Relationships>'
    )
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as book:
        book.writestr("xl/workbook.xml", workbook)
        book.writestr("xl/_rels/workbook.xml.rels", links)
        book.writestr("xl/worksheets/data.xml", sheet)

    rows = read_rows(buffer.getvalue())

    assert rows[0] == ["Symbol", "", "Qty", "Avg. Price"]  # column B is empty
    assert find(rows).holdings == [Holding("INFY", 7, 1500.25)]


@pytest.mark.parametrize(
    ("data", "hint"),
    [
        (b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 100, ".xlsx"),  # old .xls
        (b"%PDF-1.7 ...", "PDF"),
        (b"PK\x03\x04 not really a zip", "dobara download"),
        (b"\x00\x01\x02 random bytes", "padh nahi paya"),
    ],
)
def test_files_that_cannot_be_read(data, hint):
    with pytest.raises(UnreadableFile, match=hint):
        read_rows(data)


def test_file_without_a_holdings_table_shows_what_it_has():
    rows = read_rows(b"Date,Narration,Amount\n25-11-2026,Funds added,5000\n")
    with pytest.raises(NoHoldingsTable) as raised:
        find(rows)
    assert raised.value.preview[0] == ["Date", "Narration", "Amount"]
    text = messages.no_holdings_table(raised.value.preview)
    assert "<code>Date | Narration | Amount</code>" in text
    assert "Stock Holding Statement" in text


# ---------- profit and loss ----------


@pytest.fixture
def priced(collector):
    collector.indices.data = index_data(ist(2026, 11, 25, 15, 30))
    collector.quotes = {
        "TCS": {**quote("TCS", 4000.0, pct=1.0, at=NOW), "change": 40.0},
        "HDFCBANK": {**quote("HDFCBANK", 1600.0, pct=-1.0, at=NOW), "change": -16.0},
    }
    collector.names = dict(NAMES)
    return collector


def test_positions_and_totals(priced):
    holdings = [
        {"symbol": "TCS", "quantity": 10, "avg_price": 3500.0},
        {"symbol": "HDFCBANK", "quantity": 20, "avg_price": 1700.0},
        {"symbol": "NOPRICE", "quantity": 1, "avg_price": 10.0},
    ]
    rows = messages.positions(holdings, priced)
    total = portfolio.totals(rows)

    assert [p.symbol for p in rows] == ["TCS", "HDFCBANK", "NOPRICE"]  # biggest value first
    assert rows[0].pnl == 5000.0
    assert total.invested == 69000.0  # the share without a price is left out
    assert total.value == 72000.0
    assert total.day_change == 400.0 - 320.0
    assert (total.priced, total.count) == (2, 3)

    text = messages.portfolio_text(rows, NOW)
    assert "Lagaya: ₹69,000 · Abhi: ₹72,000" in text
    assert "Kul P&amp;L: <b>+₹3,000</b> (+4.35%)" in text
    assert "<b>TCS</b> 10 × ₹3,500.00 → ₹4,000.00 · +₹5,000 (+14.29%)" in text
    assert "<b>HDFCBANK</b> 20 × ₹1,700.00 → ₹1,600.00 · −₹2,000 (−5.88%)" in text
    assert "1 share ka price nahi mila" in text
    assert "koi order nahi lagta" in text


def test_reports_include_the_portfolio(priced, calendar):
    holdings = [{"symbol": "TCS", "quantity": 10, "avg_price": 3500.0}]
    text = messages.market_report("Aaj ka market band hua", NOW, calendar.status(NOW), priced, [], holdings)
    assert "💼 <b>Aapka portfolio</b>" in text
    assert "Aaj: +₹400 (+1.01%) · Kul P&amp;L: +₹5,000 (+14.29%)" in text

    assert "Aapka portfolio" not in messages.market_report("x", NOW, calendar.status(NOW), priced, [])


# ---------- the bot ----------


class FakeApi:
    def __init__(self, file_data: bytes = b"") -> None:
        self.file_data = file_data
        self.downloads: list[str] = []
        self.sent: list[str] = []

    async def download_file(self, file_id: str, max_bytes: int) -> bytes:
        self.downloads.append(file_id)
        return self.file_data

    async def send_message(self, chat_id: int, text: str) -> None:
        self.sent.append(text)


@pytest.fixture
def bot(tmp_path, store, priced, calendar):
    store.replace_stocks(
        [
            {"symbol": symbol, "name": NAMES[symbol], "series": "EQ", "isin": isin}
            for isin, symbol in ISINS.items()
        ],
        NOW,
    )
    config = TelegramConfig(token=TOKEN, chat_id=CHAT_ID)
    return Bot(FakeApi(), config, tmp_path / "telegram.json", store, priced, calendar)  # type: ignore[arg-type]


def _send_file(bot, chat_id=CHAT_ID):
    update = {
        "message": {
            "chat": {"id": chat_id},
            "date": int(time.time()),
            "document": {"file_id": "file-1", "file_name": "holdings.xlsx", "file_size": 5000},
        }
    }
    asyncio.run(bot._handle(update))


def test_sending_a_statement_replaces_the_record(bot, store):
    store.record_buy("INFY", 1, 1000.0, NOW)  # sold since: not in the new statement
    bot._api.file_data = xlsx(STATEMENT)

    _send_file(bot)

    (reply,) = bot._api.sent
    assert "2 share record me aa gaye" in reply
    assert "Old Delisted Co Ltd" in reply  # reported as not found on NSE
    assert [h["symbol"] for h in store.holdings()] == ["HDFCBANK", "TCS"]


def test_files_from_other_accounts_are_ignored(bot, store):
    _send_file(bot, chat_id=999)
    assert bot._api.downloads == []
    assert bot._api.sent == []


def test_a_file_without_shares_keeps_the_old_record(bot, store):
    store.record_buy("INFY", 1, 1000.0, NOW)
    bot._api.file_data = b"Symbol,Quantity,Avg Price\nNOSUCH,1,10\n"

    _send_file(bot)

    assert "purana record nahi badla" in bot._api.sent[0]
    assert [h["symbol"] for h in store.holdings()] == ["INFY"]


def test_buy_and_sell_commands(bot, store):
    assert "Stock Holding Statement" in bot.reply("/portfolio")  # nothing recorded yet

    assert "koi order nahi lagta" in bot.reply("/buy TCS 10 3500")
    assert "average ₹3,750.00" in bot.reply("/buy TCS 10 4000")

    reply = bot.reply("/sell TCS 5 4100")
    assert "Bache: 15" in reply
    assert "P&amp;L: +₹1,750 (average ₹3,750.00 tha)" in reply
    [held] = store.holdings()
    assert (held["symbol"], held["quantity"], held["avg_price"]) == ("TCS", 15.0, 3750.0)

    assert "saare 15 share" in bot.reply("/sell TCS all")
    assert store.holdings() == []

    assert "record me nahi hai" in bot.reply("/sell INFY 1")
    assert "nahi mila" in bot.reply("/buy NOPE 1 10")
    assert "Aise likho" in bot.reply("/buy TCS ten 3500")
    assert "Aise likho" in bot.reply("/sell TCS")  # "all" has to be said
