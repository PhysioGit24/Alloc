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
