"""How well the price updater is doing: the share of prices in use that had been fetched by noon UTC."""
from datetime import datetime, timedelta

from . import sources
from .db import set_setting, transaction

RATE_DAYS = 30


def record_run(conn, when: datetime) -> None:
    """Note a finished run. `when` is UTC. Today's row follows the runs until noon, then stands."""
    day = when.date().isoformat()
    used = [f"{r['price_source']} {r['symbol']}" for r in conn.execute(
        "SELECT DISTINCT price_source, symbol FROM accounts WHERE active = 1 AND symbol != ''")
        if r["price_source"] in sources.PRICE_FETCHERS]
    ok = {r["source"] for r in conn.execute("SELECT source FROM source_status WHERE substr(last_ok, 1, 10) = ?", (day,))}
    with transaction(conn):
        set_setting(conn, "last_run_at", when.isoformat())
        if when.hour < 12:
            conn.execute("INSERT OR REPLACE INTO price_runs VALUES (?, ?, ?)", (day, sum(u in ok for u in used), len(used)))
        elif conn.execute("SELECT 1 FROM price_runs").fetchone():  # nothing by noon; the very first day doesn't count
            conn.execute("INSERT OR IGNORE INTO price_runs VALUES (?, 0, ?)", (day, len(used)))


def rate(conn, when: datetime) -> tuple[float, int] | None:
    """-> (share fetched, days counted) over the last 30 days whose noon has passed, or None.
    A day with no run counts as nothing fetched, out of as many prices as the day before it."""
    rows = {r["day"]: (r["fetched"], r["total"]) for r in conn.execute("SELECT * FROM price_runs")}
    last = when.date() - timedelta(days=0 if when.hour >= 12 else 1)
    if not rows:
        return None
    day, start = datetime.fromisoformat(min(rows)).date(), last - timedelta(days=RATE_DAYS - 1)
    fetched = total = days = known = 0
    while day <= last:
        got, known = rows.get(day.isoformat(), (0, known))
        if day >= start:
            fetched, total, days = fetched + got, total + known, days + 1
        day += timedelta(days=1)
    return (fetched / total, days) if total else None
