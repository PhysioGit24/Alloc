"""Pension and Hishtalmut tracks (Pensia-Net / Gemel-Net), searched by company and track name."""
from datetime import datetime, timedelta

from . import funds_list, sources
from .db import now, transaction

SOURCES = ("pensianet", "gemelnet")
# The data is Hebrew only, so English words are added next to the ones they stand for.
ENGLISH = {
    "הראל": "harel", "כלל ": "clal", "מגדל": "migdal", "מיטב": "meitav", "מנורה": "menora", "הפניקס": "phoenix",
    "מור ": "more", "אלטשולר": "altshuler shaham", "אינפיניטי": "infinity", "אנליסט": "analyst",
    "ילין": "yelin lapidot", "פסגות": "psagot", "מניות": "stocks equity", 'אג"ח': "bonds", "כללי": "general",
    "הלכ": "halacha", "מדד": "index", "שקלי": "shekel", "כספי": "money market", "השתלמות": "hishtalmut",
    "פנסיה": "pension", "מקיפה": "comprehensive", "משלימה": "complementary",
}


def _key(r: dict) -> str:
    """The same shape as funds_list._key, which funds_list.match() reads."""
    text = " ".join([r["name"], r["manager"], r["specialization"], r["sub_specialization"]])
    text += " " + " ".join(en for he, en in ENGLISH.items() if he in text + " ")
    spaced = " ".join(w for w in (funds_list.normalise(w) for w in (text + " " + r["number"]).replace("-", " ").split()) if w)
    return f"{spaced} | {text.lower()}"


def refresh(conn, source: str, rows=None) -> int:
    """Replace one dataset's funds (closed ones drop out) and return how many. An empty fetch,
    or one under half the stored count (partial month, cut-off response), keeps the old ones."""
    rows = sources.fetch_tracks(source) if rows is None else rows
    stored = conn.execute("SELECT COUNT(*) FROM fund_tracks WHERE source = ?", (source,)).fetchone()[0]
    # shortcut: a dataset that really halves is refused until its rows are cleared by hand
    if not rows or len(rows) * 2 < stored:
        return 0
    with transaction(conn):
        conn.execute("DELETE FROM fund_tracks WHERE source = ?", (source,))
        conn.executemany(
            "INSERT OR REPLACE INTO fund_tracks VALUES (:source, :number, :name, :manager, :classification, "
            ":specialization, :sub_specialization, :period, :r12, :r36, :r60, :search, :updated)",
            [{**r, "source": source, "search": _key(r), "updated": now()} for r in rows])
    return len(rows)


def due(conn, source: str) -> bool:
    """The data is monthly, so it's fetched again only after 30 days."""
    updated = conn.execute("SELECT MAX(updated) FROM fund_tracks WHERE source = ?", (source,)).fetchone()[0]
    return not updated or updated[:10] <= (datetime.fromisoformat(now()) - timedelta(days=30)).date().isoformat()


def _only(bucket: str) -> str:
    """The SQL condition for the funds a bucket can hold."""
    return ("classification = 'קרנות השתלמות'" if bucket == "hishtalmut"
            else "(source = 'pensianet' OR classification = 'תגמולים ואישית לפיצויים')")


def search(conn, q: str, bucket: str, limit: int = 50) -> list[dict]:
    """Shaped like funds_list.search(), with the manager as `kind` and the source to fill in."""
    where, args, key = funds_list.match(q)
    if not where:
        return []
    only = _only(bucket)
    rows = conn.execute(
        f"SELECT number, name, manager, source, period, r12, r36, r60 FROM fund_tracks WHERE {only} AND {where} "
        "ORDER BY number = ? DESC, source = 'gemelnet', LENGTH(name), name LIMIT ?", args + [key, limit]).fetchall()
    return [{"number": r["number"], "name_he": r["name"], "name_en": "", "kind": r["manager"], "source": r["source"],
             **{k: r[k] for k in ("period", "r12", "r36", "r60")}}
            for r in rows]


def find(conn, number: str, bucket: str):
    """The stored fund with this number that the bucket can hold, or None.
    The two datasets don't share numbers."""
    return conn.execute(f"SELECT * FROM fund_tracks WHERE number = ? AND {_only(bucket)}", (number,)).fetchone()
