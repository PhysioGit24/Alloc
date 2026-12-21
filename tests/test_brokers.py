import io
import zipfile
from xml.sax.saxutils import escape

import pytest

from app import brokers
from app.brokers import BrokerFileError, read_xlsx


def _col(i):
    return chr(ord("A") + i)


def make_xlsx(rows, inline=False):
    """Minimal synthetic xlsx: text via shared strings (or inline), numbers plain."""
    shared, out = [], []
    for r, row in enumerate(rows, 1):
        cells = []
        for c, v in enumerate(row):
            ref = f"{_col(c)}{r}"
            if isinstance(v, (int, float)):
                cells.append(f'<c r="{ref}"><v>{v}</v></c>')
            elif inline:
                cells.append(f'<c r="{ref}" t="inlineStr"><is><t>{escape(v)}</t></is></c>')
            else:
                shared.append(v)
                cells.append(f'<c r="{ref}" t="s"><v>{len(shared) - 1}</v></c>')
        out.append(f'<row r="{r}">{"".join(cells)}</row>')
    ns = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
    sheet = f'<worksheet {ns}><sheetData>{"".join(out)}</sheetData></worksheet>'
    sst = f'<sst {ns}>{"".join(f"<si><t>{escape(s)}</t></si>" for s in shared)}</sst>'
    wb = (f'<workbook {ns} xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
          '<sheets><sheet name="S" sheetId="1" r:id="rId1"/></sheets></workbook>')
    rels = ('<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="x" Target="worksheets/sheet1.xml"/></Relationships>')
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("xl/workbook.xml", wb)
        z.writestr("xl/_rels/workbook.xml.rels", rels)
        z.writestr("xl/worksheets/sheet1.xml", sheet)
        z.writestr("xl/sharedStrings.xml", sst)
    return buf.getvalue()


def test_read_xlsx_roundtrip():
    rows = [["שם נייר", "כמות"], ["X", 30]]
    assert read_xlsx(make_xlsx(rows)) == [["שם נייר", "כמות"], ["X", "30"]]
    assert read_xlsx(make_xlsx(rows, inline=True)) == [["שם נייר", "כמות"], ["X", "30"]]


def test_read_xlsx_rejects_non_xlsx():
    with pytest.raises(BrokerFileError):
        read_xlsx(b"not a zip")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("hello.txt", "x")
    with pytest.raises(BrokerFileError):
        read_xlsx(buf.getvalue())


TX_HEAD = ["שם נייר", "מספר נייר", "פעולה", "תאריך הזנה", "תאריך נכונות", "כמות", "שער", "שער המרה",
           'סכום מס בחו"ל', "סכום מס ישראל", "אחוז מס", "שווי כולל", "שווי כולל בשקלים", "עמלה"]
HOLD_HEAD = ["שם נייר", "מספר נייר", "שער אחרון", "כמות בתיק", "שווי אחזקה (₪)", "שווי במטבע",
             "שינוי יומי %", "שינוי יומי במטבע", "שער עלות"]
TITLES = [["דוח תנועות"], ["חשבון: 123-456789"], ["תאריך נכונות: 21/12/2026"], [""]]
BUY = ["איישרס.חMSCIEUR", "1159094", "ק/רצף", "12/10/2026", "12/10/2026", "30", "35,500", "1", "0", "0", "0",
       "10,650", "10,650", "7.46"]


def tx_rows(*rows):
    return TITLES + [TX_HEAD, *rows]


def test_parse_transactions_buys():
    trades, skipped, first = brokers.parse_transactions(tx_rows(BUY), "excellence")
    assert trades == [brokers.Trade("1159094", "איישרס.חMSCIEUR", "2026-10-12", "buy", 30.0, 1_065_000, 746)]
    assert skipped == {} and first == "2026-10-12"


def test_parse_transactions_skips_cash_rows():
    def row(action, symbol="1"):
        return ["Y", symbol, action] + BUY[3:]
    rows = tx_rows(BUY, row("הפקדה"), row("ד.טפול"), row("ריבית"), row("העברה"),
                   row("ק/רצף", "9993983"), row("משהו חדש"))
    trades, skipped, _ = brokers.parse_transactions(rows, "excellence")
    assert len(trades) == 1
    assert sum(skipped.values()) == 6 and skipped["משהו חדש"] == 1


def test_parse_transactions_sell():
    sell = ["X", "1159094", "מ/רצף"] + BUY[3:]
    trades, _, _ = brokers.parse_transactions(tx_rows(sell), "excellence")
    assert trades[0].action == "sell" and trades[0].units == 30.0


def test_parse_transactions_foreign_rate_skipped():
    row = BUY[:7] + ["3.7"] + BUY[8:]
    trades, skipped, _ = brokers.parse_transactions(tx_rows(row), "excellence")
    assert trades == [] and skipped == {"foreign currency": 1}


def test_parse_holdings():
    row = ["X", "1186063", "28,420", "85", "24,157", "24,157", "0", "0", "22,073.32"]
    held = brokers.parse_holdings(TITLES + [HOLD_HEAD, row], "excellence")
    assert held == {"1186063": brokers.Held("1186063", "X", 85.0, 28420, 22073, 2_415_700)}


def test_wrong_file_errors():
    with pytest.raises(BrokerFileError, match="transactions"):
        brokers.parse_transactions(TITLES + [HOLD_HEAD], "excellence")
    with pytest.raises(BrokerFileError, match="holdings"):
        brokers.parse_holdings(tx_rows(BUY), "excellence")
