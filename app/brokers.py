"""Broker file import: stdlib xlsx reader, parsing, FIFO and saving."""
import io
import re
from dataclasses import dataclass
from datetime import date, timedelta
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
        cells = [" ".join(c.split()) for c in row]
        heads = {f: " ".join(h.split()) for f, h in cols.items()}
        if all(h in cells for h in heads.values()):
            idx = {f: cells.index(h) for f, h in heads.items()}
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


@dataclass
class Lot:
    date: str
    units: float
    cost: int  # agorot, fee included
    estimated: bool


@dataclass
class FundPlan:
    symbol: str
    name: str
    trades: list
    lots: list
    units: float
    cost: int
    value: int | None
    flags: list


def held_lots(trades: list[Trade]) -> list[Lot]:
    """Purchases still held: each sell takes units from the oldest lots first."""
    lots = []
    for t in sorted(trades, key=lambda t: (t.date, t.action == "sell")):
        if t.action == "buy":
            lots.append(Lot(t.date, t.units, t.amount + t.fee, False))
            continue
        left = t.units
        while left > 1e-9 and lots:
            lot = lots[0]
            take = min(left, lot.units)
            lot.cost -= round(lot.cost * take / lot.units)
            lot.units -= take
            left -= take
            if lot.units <= 1e-9:
                lots.pop(0)
    return lots


def combine(trades, holdings, first_date) -> list[FundPlan]:
    """One plan per fund from the trades and (optionally) the holdings file."""
    by = {}
    for t in trades:
        by.setdefault(t.symbol, []).append(t)
    for sym in holdings or {}:
        by.setdefault(sym, [])
    before = (date.fromisoformat(first_date) if first_date else date.today()) - timedelta(days=1)
    plans = []
    for sym, ts in by.items():
        held = (holdings or {}).get(sym)
        lots, flags = held_lots(ts), []
        if sum(t.units for t in ts if t.action == "sell") > sum(t.units for t in ts if t.action == "buy") + 1e-9:
            flags.append("sells exceed the purchases in the file")
        if holdings is not None:
            have = sum(lot.units for lot in lots)
            gap = (held.units if held else 0) - have
            if gap > 1e-9:
                cost = round(held.cost_price * held.units) - sum(lot.cost for lot in lots)
                if cost <= 0:
                    cost = round(held.cost_price * gap)
                    flags.append("estimate uses the broker's average cost")
                lots.insert(0, Lot(before.isoformat(), gap, cost, True))
            elif gap < -1e-9:
                flags.append("history shows more units than the holdings file")
        plans.append(FundPlan(sym, ts[0].name if ts else held.name, ts, lots, sum(lot.units for lot in lots),
                              sum(lot.cost for lot in lots), held.value if held else None, flags))
    return sorted(plans, key=lambda p: p.name)
