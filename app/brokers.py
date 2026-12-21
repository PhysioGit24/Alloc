"""Broker file import: stdlib xlsx reader, parsing, FIFO and saving."""
import io
import re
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
