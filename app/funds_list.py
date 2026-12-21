"""TASE funds, ETFs and stocks stored locally, searched by name or number."""
import re
import sys
import time

from . import fund_cost, sources
from .db import now, transaction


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
        f"SELECT l.number, l.name_he, l.name_en, l.kind, l.isin, f.fee, f.abroad FROM fund_list l "
        f"LEFT JOIN fund_fees f ON f.number = l.number WHERE {where} ORDER BY l.number = ? DESC, "
        "l.number LIKE ? DESC, l.kind = 'stock', LENGTH(l.name_he), l.name_he",
        [f"%{w}%" for w in words] + [key, key + "%"]).fetchall()

    def rank(r):  # exact number, then known cost cheapest first, then today's order (sort is stable)
        c = fund_cost.cost(r["isin"], r["fee"], bool(r["abroad"]))
        return (r["number"] != key, c is None, c or 0)

    rows.sort(key=rank)
    return [{k: r[k] for k in ("number", "name_he", "name_en", "kind")} for r in rows[:limit]]


def refresh_fees(conn, limit: int = 400, pause: float = 0.3) -> int:
    """Yearly fees from Maya for Israeli-listed funds and ETFs, never-checked and oldest first."""
    due = conn.execute(
        "SELECT l.number, l.kind, l.name_en FROM fund_list l LEFT JOIN fund_fees f ON f.number = l.number "
        "WHERE l.isin LIKE 'IL%' AND l.kind IN ('fund', 'etf') AND (f.checked IS NULL OR f.checked < date('now', '-30 days')) "
        "ORDER BY f.checked IS NOT NULL, f.checked LIMIT ?", (limit,)).fetchall()
    done = 0
    for i, (number, kind, name_en) in enumerate(due):
        if i:
            time.sleep(pause)
        try:
            fee, abroad = sources.fetch_maya_fees(number, kind)
            if kind == "etf":
                # shortcut: name heuristic (Maya's ETF response has no flag); "IL" in the English name or a "(0x)" no-equity code
                # means domestic. Upgrade if TASE exposes the underlying market.
                code = re.search(r"\((\d)\w\)", name_en)
                abroad = not re.search(r"\bIL\b", name_en) and not (code and code[1] == "0")
        except Exception as exc:  # one bad fund doesn't stop the batch
            print(f"Maya fees {number} failed: {exc}", file=sys.stderr)
            continue
        with transaction(conn):
            conn.execute("INSERT OR REPLACE INTO fund_fees VALUES (?, ?, ?, ?)", (number, fee, int(abroad), now()[:10]))
        done += 1
    return done
