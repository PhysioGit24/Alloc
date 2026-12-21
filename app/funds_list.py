"""TASE funds, ETFs and stocks stored locally, searched by name or number."""
import re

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


def _key(r: dict) -> str:
    """Normalised words with single spaces, then ' | ' and the lowercased raw names (see search)."""
    text = " ".join([r["name_he"], r["name_en"], r["number"], r["symbol"], _old_names(r)])
    spaced = " ".join(w for w in (normalise(w) for w in re.split(r"[\s.()/\-]+", text)) if w)
    return f"{spaced} | {(r['name_he'] + ' ' + r['name_en'] + ' ' + r['symbol']).lower()}"


def refresh(conn, rows=None) -> int:
    """Replace the stored list; an empty fetch keeps the old one."""
    rows = sources.fetch_tase_list() if rows is None else rows
    if not rows:
        return 0
    with transaction(conn):
        conn.execute("DELETE FROM fund_list")
        conn.executemany(
            "INSERT OR REPLACE INTO fund_list VALUES (?, ?, ?, ?, ?, ?)",
            [(r["number"], r["name_he"], r["name_en"], r["symbol"], r["kind"], _key(r)) for r in rows])
    return len(rows)


def search(conn, q: str, limit: int = 50) -> list[dict]:
    typed = [t for t in q[:40].lower().split() if normalise(t)]
    words = [normalise(t) for t in typed]
    if sum(map(len, words)) < 2:
        return []
    # A word of 3+ characters may sit anywhere, even across the spaces TASE leaves out of names;
    # a shorter one must start a word ("sp" must not match "bonds plus"), or be typed as-is inside a name ("s&p").
    spaced = "substr(search, 1, instr(search, ' | ') - 1)"
    raw = "substr(search, instr(search, ' | ') + 3)"
    where, args = [], []
    for t, w in zip(typed, words):
        if len(w) >= 3:
            where.append(f"REPLACE({spaced}, ' ', '') LIKE ?")
            args.append(f"%{w}%")
        else:
            where.append(f"((' ' || {spaced}) LIKE ? OR instr({raw}, ?) > 0)")
            args += [f"% {w}%", t]
    key = "".join(words)
    rows = conn.execute(
        f"SELECT number, name_he, name_en, kind FROM fund_list WHERE {' AND '.join(where)} ORDER BY number = ? DESC, "
        "number LIKE ? DESC, kind = 'stock', LENGTH(name_he), name_he LIMIT ?",
        args + [key, key + "%", limit]).fetchall()
    return [dict(r) for r in rows]
