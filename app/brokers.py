"""Broker file import: stdlib xlsx reader, parsing, FIFO and saving."""
import io
import re
from dataclasses import dataclass
import zipfile
import xml.etree.ElementTree as ET

_NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
_RNS = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
_MAX_MEMBER = 20 * 1024 * 1024


class BrokerFileError(ValueError):
    pass


def _col_index(ref: str) -> int:
    n = 0
    for ch in re.match(r"[A-Z]+", ref).group():
        n = n * 26 + ord(ch) - 64
    return n - 1


def read_xlsx(data: bytes) -> list[list[str]]:
    """First sheet as rows of cell texts; empty cells are ''."""
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        raise BrokerFileError("This is not an Excel (.xlsx) file.") from None
    with z:
        if any(i.file_size > _MAX_MEMBER for i in z.infolist()):
            raise BrokerFileError("The file is too large to read.")
        names = set(z.namelist())
        if "xl/workbook.xml" not in names:
            raise BrokerFileError("This is not an Excel (.xlsx) file.")
        try:
            path = "xl/worksheets/sheet1.xml"
            if "xl/_rels/workbook.xml.rels" in names:
                sheet = ET.fromstring(z.read("xl/workbook.xml")).find(f"{_NS}sheets/{_NS}sheet")
                rid = sheet.get(f"{_RNS}id") if sheet is not None else None
                for rel in ET.fromstring(z.read("xl/_rels/workbook.xml.rels")):
                    if rel.get("Id") == rid:
                        t = rel.get("Target").lstrip("/")
                        path = t if t.startswith("xl/") else "xl/" + t
            strings = []
            if "xl/sharedStrings.xml" in names:
                for si in ET.fromstring(z.read("xl/sharedStrings.xml")):
                    strings.append("".join(t.text or "" for t in si.iter(f"{_NS}t")))
            rows = []
            for row in ET.fromstring(z.read(path)).iter(f"{_NS}row"):
                cells = []
                for c in row.iter(f"{_NS}c"):
                    i = _col_index(c.get("r"))
                    cells += [""] * (i + 1 - len(cells))
                    if c.get("t") == "inlineStr":
                        cells[i] = "".join(t.text or "" for t in c.iter(f"{_NS}t"))
                    else:
                        v = c.findtext(f"{_NS}v") or ""
                        cells[i] = strings[int(v)] if c.get("t") == "s" and v else v
                rows.append(cells)
            return rows
        except (KeyError, ET.ParseError, ValueError, TypeError, AttributeError, IndexError):
            raise BrokerFileError("This Excel file could not be read.") from None


@dataclass
class Trade:
    symbol: str
    name: str
    date: str  # ISO
    action: str  # "buy" | "sell"
    units: float
    amount: int  # agorot, positive
    fee: int  # agorot, positive


@dataclass
class Held:
    symbol: str
    name: str
    units: float
    price: int  # agorot per unit
    cost_price: int  # agorot per unit
    value: int  # agorot


BROKERS = {
    "excellence": {
        "name": "Excellence",
        "transactions": {"name": "שם נייר", "symbol": "מספר נייר", "action": "פעולה", "date": "תאריך נכונות",
                         "units": "כמות", "rate": "שער המרה", "amount": "שווי כולל בשקלים", "fee": "עמלה"},
        "holdings": {"name": "שם נייר", "symbol": "מספר נייר", "price": "שער אחרון", "units": "כמות בתיק",
                     "value": "שווי אחזקה (₪)", "cost_price": "שער עלות"},
        "buy": {"ק/רצף"},
        "sell": {"מ/רצף"},
        "skip_symbols": {"9993983"},  # מגן מס
    }
}


def _num(s: str) -> float:
    return float(s.replace(",", "").strip() or 0)


def _agorot(s: str) -> int:
    return round(_num(s) * 100)


def _table(rows, cols: dict, kind: str):
    """Find the header row; return (column index per field, the rows below it)."""
    for i, row in enumerate(rows):
        cells = [c.strip() for c in row]
        if all(h in cells for h in cols.values()):
            idx = {f: cells.index(h) for f, h in cols.items()}
            return idx, rows[i + 1:]
    raise BrokerFileError(f"This is not the {kind} file: its column headings were not found.")


def parse_transactions(rows, broker: str):
    """Trades, skipped count per action label, earliest date in the file."""
    b = BROKERS[broker]
    idx, body = _table(rows, b["transactions"], "transactions")
    trades, skipped = [], {}
    for row in body:
        row = row + [""] * (max(idx.values()) + 1 - len(row))
        g = {f: row[i].strip() for f, i in idx.items()}
        if not g["symbol"] and not g["action"]:
            continue
        action = g["action"]
        if g["symbol"] in b["skip_symbols"]:
            action = "מגן מס"
        kind = "buy" if action in b["buy"] else "sell" if action in b["sell"] else None
        if kind is None:
            skipped[action] = skipped.get(action, 0) + 1
            continue
        try:
            if _num(g["rate"]) != 1:
                skipped["foreign currency"] = skipped.get("foreign currency", 0) + 1
                continue
            d, m, y = g["date"].split("/")
            trades.append(Trade(g["symbol"], g["name"], f"{y}-{m}-{d}", kind, abs(_num(g["units"])),
                                abs(_agorot(g["amount"])), abs(_agorot(g["fee"]))))
        except ValueError:
            raise BrokerFileError(f"A transactions row could not be read: {g['name']}.") from None
    return trades, skipped, min((t.date for t in trades), default=None)


def parse_holdings(rows, broker: str) -> dict[str, Held]:
    """Holdings keyed by TASE number."""
    idx, body = _table(rows, BROKERS[broker]["holdings"], "holdings")
    out = {}
    for row in body:
        row = row + [""] * (max(idx.values()) + 1 - len(row))
        g = {f: row[i].strip() for f, i in idx.items()}
        if not g["symbol"]:
            continue
        try:
            out[g["symbol"]] = Held(g["symbol"], g["name"], _num(g["units"]), round(_num(g["price"])),
                                    round(_num(g["cost_price"])), _agorot(g["value"]))
        except ValueError:
            raise BrokerFileError(f"A holdings row could not be read: {g['name']}.") from None
    return out
