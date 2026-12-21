"""TASE funds, ETFs and stocks stored locally, searched by name or number."""
from . import sources
from .db import transaction


# Managers renamed or bought out, so people still search by the old name:
# IBI took over Psagot's passive funds (2024); Excellence became Phoenix/KSM, and Phoenix took Psagot's active funds (2023).
ALIASES = (
    (("אי.בי.אי", "I.B.I"), "פסגות psagot"),
    (("הפניקס", "קסם", "FNX", "KSM"), "אקסלנס excellence פסגות psagot"),
)


def _old_names(r: dict) -> str:
    text = r["name_he"] + " " + r["name_en"]
    return " ".join(old for words, old in ALIASES if any(w in text for w in words))


def normalise(text: str) -> str:
    return "".join(c for c in text.lower() if c.isalnum())


def refresh(conn, rows=None) -> int:
    """Replace the stored list; an empty fetch keeps the old one."""
    rows = sources.fetch_tase_list() if rows is None else rows
    if not rows:
        return 0
    with transaction(conn):
        conn.execute("DELETE FROM fund_list")
        conn.executemany(
            "INSERT OR REPLACE INTO fund_list VALUES (?, ?, ?, ?, ?, ?, ?)",
            [(r["number"], r["name_he"], r["name_en"], r["symbol"], r["kind"],
              normalise(r["name_he"] + r["name_en"] + r["number"] + r["symbol"] + _old_names(r)), r.get("isin", "")) for r in rows])
    return len(rows)


def search(conn, q: str, limit: int = 20) -> list[dict]:
    words = [w for w in (normalise(w) for w in q[:40].split()) if w]
    if sum(map(len, words)) < 2:
        return []
    # normalised words hold only letters/digits, so LIKE needs no escaping
    where = " AND ".join("search LIKE ?" for _ in words)
    key = "".join(words)
    rows = conn.execute(
        f"SELECT number, name_he, name_en, kind FROM fund_list WHERE {where} ORDER BY number = ? DESC, "
        "number LIKE ? DESC, kind = 'stock', LENGTH(name_he), name_he LIMIT ?",
        [f"%{w}%" for w in words] + [key, key + "%", limit]).fetchall()
    return [dict(r) for r in rows]
