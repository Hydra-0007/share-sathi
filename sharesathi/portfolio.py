"""Your shares: reading a holdings file from your broker, and profit and loss.

Send Groww's "Stock Holding Statement" (Excel or CSV) to the bot. Other
brokers' holdings files work too, if they have a column for the stock (ISIN,
symbol or company name), one for the quantity and one for the average price.
Only the standard library is used, so no extra package is needed.
"""

from __future__ import annotations

import csv
import io
import math
import re
import zipfile
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any
from xml.etree import ElementTree

MAX_FILE_BYTES = 2_000_000  # a holdings statement is a few kilobytes
_MAX_PART_BYTES = 20_000_000  # unpacked size limit for one part of an .xlsx file
_MAX_ROWS = 5000
_MAX_COLUMNS = 100
_HEADER_SEARCH_ROWS = 60  # statements start with a few lines about the account
_ISIN = re.compile(r"IN[A-Z0-9]{9}[0-9]")


class UnreadableFile(Exception):
    """The file cannot be read. The message, in plain text, is for the user."""


class NoHoldingsTable(Exception):
    """The file opened, but has no table with stock, quantity and average price columns."""

    def __init__(self, preview: list[list[str]]) -> None:
        super().__init__("no holdings table")
        self.preview = preview  # the first lines of the file, to show what it has


@dataclass(frozen=True)
class Holding:
    symbol: str
    quantity: float
    avg_price: float


@dataclass
class ImportResult:
    holdings: list[Holding] = field(default_factory=list)
    unknown: list[str] = field(default_factory=list)  # stocks not found on NSE


# ---------- reading the file ----------


def read_rows(data: bytes) -> list[list[str]]:
    """The cells of an .xlsx file's first sheet, or of a CSV file, as text."""
    if data.startswith(b"PK\x03\x04"):
        return _xlsx_rows(data)
    if data.startswith(b"\xd0\xcf\x11\xe0"):  # old .xls, or an Excel file with a password
        raise UnreadableFile(
            "Ye file purane .xls format me hai ya password se band hai. Ise Excel ya Google Sheets "
            "me kholkar, bina password ke .xlsx ya CSV me save karke bhejo."
        )
    if data.startswith(b"%PDF"):
        raise UnreadableFile("PDF se shares nahi padh sakta. Excel (.xlsx) ya CSV file bhejo.")
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = data.decode("cp1252", errors="replace")
    if "\x00" in text:
        raise UnreadableFile("Ye file padh nahi paya. Excel (.xlsx) ya CSV file bhejo.")
    try:
        dialect: Any = csv.Sniffer().sniff(text[:4096], delimiters=",;\t")
    except csv.Error:
        dialect = csv.excel
    rows = []
    for row in csv.reader(io.StringIO(text), dialect):
        rows.append([cell.strip() for cell in row[:_MAX_COLUMNS]])
        if len(rows) >= _MAX_ROWS:
            break
    return rows


def _xlsx_rows(data: bytes) -> list[list[str]]:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as book:
            strings = _shared_strings(book)
            sheet = _xml(book, _first_sheet(book))
    except (zipfile.BadZipFile, KeyError, ElementTree.ParseError):
        raise UnreadableFile(
            "Ye Excel file khul nahi payi. File ko dobara download karke bhejo."
        ) from None
    rows: list[list[str]] = []
    for row in sheet.iter():
        if _local(row.tag) != "row":
            continue
        cells: dict[int, str] = {}
        next_column = 0
        for cell in row:
            if _local(cell.tag) != "c":
                continue
            ref = cell.get("r")
            column = _column_index(ref) if ref else next_column
            next_column = column + 1
            if column < _MAX_COLUMNS:
                cells[column] = _cell_text(cell, strings)
        rows.append([cells.get(i, "") for i in range(max(cells) + 1)] if cells else [])
        if len(rows) >= _MAX_ROWS:
            break
    return rows


def _xml(book: zipfile.ZipFile, name: str) -> ElementTree.Element:
    if book.getinfo(name).file_size > _MAX_PART_BYTES:
        raise UnreadableFile("File bahut badi hai. Holdings statement chhoti file hoti hai.")
    return ElementTree.fromstring(book.read(name))


def _shared_strings(book: zipfile.ZipFile) -> list[str]:
    if "xl/sharedStrings.xml" not in book.namelist():
        return []
    root = _xml(book, "xl/sharedStrings.xml")
    return [
        "".join(part.text or "" for part in item.iter() if _local(part.tag) == "t")
        for item in root
        if _local(item.tag) == "si"
    ]


def _first_sheet(book: zipfile.ZipFile) -> str:
    """The path of the first sheet: the workbook lists it, and its rels file says where it is."""
    names = set(book.namelist())
    try:
        workbook = _xml(book, "xl/workbook.xml")
        links = _xml(book, "xl/_rels/workbook.xml.rels")
        sheet = next(e for e in workbook.iter() if _local(e.tag) == "sheet")
        link_id = next(value for key, value in sheet.attrib.items() if _local(key) == "id")
        target = next(
            e.get("Target", "")
            for e in links.iter()
            if _local(e.tag) == "Relationship" and e.get("Id") == link_id
        )
        path = target.lstrip("/") if target.startswith("/") else f"xl/{target}"
        if path in names:
            return path
    except (KeyError, StopIteration):
        pass
    sheets = [n for n in names if re.fullmatch(r"xl/worksheets/sheet\d+\.xml", n)]
    if not sheets:
        raise KeyError("no worksheet")
    return min(sheets, key=lambda n: int(re.sub(r"\D", "", n)))


def _cell_text(cell: ElementTree.Element, strings: Sequence[str]) -> str:
    kind = cell.get("t")
    if kind == "inlineStr":
        return "".join(t.text or "" for t in cell.iter() if _local(t.tag) == "t").strip()
    value = next((v.text or "" for v in cell if _local(v.tag) == "v"), "")
    if kind == "s":
        try:
            return strings[int(value)].strip()
        except (ValueError, IndexError):
            return ""
    return value.strip()


def _column_index(ref: str) -> int:
    """0 for column A of "A7", 27 for "AB12"."""
    index = 0
    for char in ref:
        if not char.isalpha():
            break
        index = index * 26 + (ord(char.upper()) - ord("A") + 1)
    return max(index - 1, 0)


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]  # the name without its XML namespace


# ---------- finding the holdings in the rows ----------

_QUANTITY = {"quantity", "qty", "total quantity", "net quantity", "quantity held", "shares", "no of shares"}
_AVG_PRICE = {
    "average buy price",
    "avg buy price",
    "average price",
    "avg price",
    "avg cost",
    "average cost",
    "average cost price",
    "buy average",
    "buy avg",
    "purchase price",
    "buy price",
    "cost price",
}
_SYMBOL = {"symbol", "trading symbol", "tradingsymbol", "nse symbol", "stock symbol", "ticker", "instrument"}
_NAME = {
    "stock name",
    "stock",
    "company name",
    "company",
    "name",
    "scrip name",
    "scrip",
    "security name",
    "security",
    "share name",
}
_NOT_TOTAL_QUANTITY = ("pledge", "lock", "t1", "block", "collateral", "transfer", "free")


@dataclass(frozen=True)
class _Columns:
    quantity: int
    avg_price: int
    stock: tuple[int, ...]  # ISIN, symbol and name columns, in that order, where present


def find_holdings(
    rows: list[list[str]],
    *,
    isin_symbols: dict[str, str],
    symbols: set[str],
    names: dict[str, str],
) -> ImportResult:
    """Read holdings from the rows of a statement.

    `isin_symbols` maps ISIN to NSE symbol, `symbols` holds all known NSE
    symbols, and `names` maps symbol to company name.
    """
    found = _find_header(rows)
    if found is None:
        raise NoHoldingsTable(_preview(rows))
    start, columns = found
    by_name = {_company_key(name): symbol for symbol, name in names.items()}
    totals: dict[str, tuple[float, float]] = {}  # symbol -> (quantity, total cost)
    unknown: list[str] = []
    for row in rows[start + 1 :]:
        stock = [_cell(row, i) for i in columns.stock]
        if not any(stock) or stock[0].lower().startswith(("total", "grand total")):
            continue
        quantity = _number(_cell(row, columns.quantity))
        avg_price = _number(_cell(row, columns.avg_price))
        if quantity is None or quantity <= 0 or avg_price is None or avg_price < 0:
            continue  # a note, a sold-out stock, or a summary line
        symbol = _match(stock, isin_symbols, symbols, by_name)
        if symbol is None:
            unknown.append(" / ".join(part for part in stock if part)[:60])
            continue
        held, cost = totals.get(symbol, (0.0, 0.0))
        totals[symbol] = (held + quantity, cost + quantity * avg_price)
    holdings = [Holding(symbol, held, cost / held) for symbol, (held, cost) in sorted(totals.items())]
    return ImportResult(holdings, unknown)


def _find_header(rows: list[list[str]]) -> tuple[int, _Columns] | None:
    for index, row in enumerate(rows[:_HEADER_SEARCH_ROWS]):
        labels = [_label(cell) for cell in row]
        quantity = _pick(labels, _QUANTITY, _looks_like_quantity)
        avg_price = _pick(labels, _AVG_PRICE, _looks_like_avg_price)
        stock = [
            column
            for column in (
                _pick(labels, set(), lambda label: label.startswith("isin")),
                _pick(labels, _SYMBOL, lambda label: False),
                _pick(labels, _NAME, lambda label: False),
            )
            if column is not None
        ]
        if quantity is not None and avg_price is not None and stock:
            return index, _Columns(quantity, avg_price, tuple(stock))
    return None


def _pick(labels: list[str], exact: set[str], fuzzy: Callable[[str], bool]) -> int | None:
    """The first column whose label is in `exact`, else the first that `fuzzy` accepts."""
    for test in (lambda label: label in exact, fuzzy):
        for index, label in enumerate(labels):
            if label and test(label):
                return index
    return None


def _looks_like_quantity(label: str) -> bool:
    return ("quantity" in label or label.startswith("qty")) and not any(
        word in label for word in _NOT_TOTAL_QUANTITY
    )


def _looks_like_avg_price(label: str) -> bool:
    return ("average" in label or "avg" in label) and any(
        word in label for word in ("price", "cost", "rate")
    )


def _label(cell: str) -> str:
    """'Average buy price (₹)' -> 'average buy price'."""
    text = re.sub(r"\(.*?\)", " ", cell.lower()).replace(".", " ").replace("_", " ")
    return " ".join(text.split())


def _cell(row: list[str], index: int) -> str:
    return row[index].strip() if index < len(row) else ""


def _number(text: str) -> float | None:
    cleaned = re.sub(r"(?i)rs\.?|inr|₹|,|\s", "", text)
    if not cleaned:
        return None
    try:
        value = float(cleaned)
    except ValueError:
        return None
    return value if math.isfinite(value) else None


def _match(
    stock: list[str], isin_symbols: dict[str, str], symbols: set[str], by_name: dict[str, str]
) -> str | None:
    for value in stock:
        upper = value.upper()
        if not upper:
            continue
        if _ISIN.fullmatch(upper) and upper in isin_symbols:
            return isin_symbols[upper]
        if upper in symbols:
            return upper
        key = _company_key(value)
        if key and key in by_name:
            return by_name[key]
    return None


def _company_key(name: str) -> str:
    """'HDFC Bank Ltd.' and 'HDFC Bank Limited' both become 'hdfcbank'."""
    key = re.sub(r"[^a-z0-9]", "", name.lower().replace("&", "and"))
    for ending in ("limited", "ltd"):
        if key.endswith(ending) and len(key) > len(ending):
            return key[: -len(ending)]
    return key


def _preview(rows: list[list[str]]) -> list[list[str]]:
    """The first few lines with something in them, shortened."""
    lines = []
    for row in rows:
        cells = [cell[:20] for cell in row if cell][:6]
        if cells:
            lines.append(cells)
        if len(lines) == 4:
            break
    return lines


# ---------- profit and loss ----------


@dataclass(frozen=True)
class Position:
    """One holding with its latest price, when NSE data has one."""

    symbol: str
    quantity: float
    avg_price: float
    ltp: float | None = None
    day_change: float | None = None  # rupees, over the last session
    as_of: datetime | None = None

    @property
    def invested(self) -> float:
        return self.quantity * self.avg_price

    @property
    def value(self) -> float | None:
        return None if self.ltp is None else self.quantity * self.ltp

    @property
    def pnl(self) -> float | None:
        value = self.value
        return None if value is None else value - self.invested

    @property
    def pnl_pct(self) -> float | None:
        pnl = self.pnl
        return None if pnl is None or self.invested <= 0 else pnl / self.invested * 100


@dataclass(frozen=True)
class Totals:
    """Totals over the holdings that have a price."""

    invested: float
    value: float
    day_change: float
    priced: int
    count: int

    @property
    def pnl(self) -> float:
        return self.value - self.invested

    @property
    def pnl_pct(self) -> float | None:
        return self.pnl / self.invested * 100 if self.invested > 0 else None

    @property
    def day_pct(self) -> float | None:
        before = self.value - self.day_change
        return self.day_change / before * 100 if before > 0 else None


def positions(
    holdings: Iterable[dict[str, Any]],
    quotes: dict[str, dict[str, Any]],
    parse_time: Callable[[Any], datetime | None],
) -> list[Position]:
    """Holdings with their latest prices, biggest value first."""
    result = []
    for holding in holdings:
        quote = quotes.get(holding["symbol"])
        ltp = quote.get("ltp") if quote else None
        day_change = None
        if quote and ltp is not None:
            per_share = quote.get("change")
            if per_share is None and quote.get("prev_close") is not None:
                per_share = ltp - quote["prev_close"]
            day_change = None if per_share is None else per_share * holding["quantity"]
        result.append(
            Position(
                symbol=holding["symbol"],
                quantity=holding["quantity"],
                avg_price=holding["avg_price"],
                ltp=ltp,
                day_change=day_change,
                as_of=parse_time(quote.get("time")) if quote else None,
            )
        )
    result.sort(key=lambda p: (p.value is None, -(p.value or 0.0), p.symbol))
    return result


def totals(rows: list[Position]) -> Totals:
    priced = [p for p in rows if p.value is not None]
    return Totals(
        invested=sum(p.invested for p in priced),
        value=sum(p.value or 0.0 for p in priced),
        day_change=sum(p.day_change or 0.0 for p in priced),
        priced=len(priced),
        count=len(rows),
    )
