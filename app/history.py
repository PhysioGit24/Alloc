"""Savings over time, from the append-only snapshots. Every page that looks back
(overview and net worth charts, returns, year-end) reads its past totals from here,
so they count each account the same way `estimates.current_values` counts it today."""
from bisect import bisect_right
from datetime import date, timedelta

# Accounts are usually first typed in over a few days. Until the last of them is in,
# the total is only part of the picture, and its growth is data entry, not savings.
SETUP_DAYS = 7


def timeline(conn, account_ids: set[int] | None = None, entered_only: bool = False,
             skip_setup: bool = False) -> list[tuple[str, int]]:
    """(date, total in agorot) for each day with a snapshot, each balance carried
    forward until the next. An account split into holdings counts as its own balance
    until the first holding balance, then as the sum of its holdings, never both.
    Holdings with no balance at all count as nothing, as they do in today's total.
    A removed account counts until the zero balance recorded when it was removed, so
    swapping one fund for another doesn't look like money appearing. One removed without
    that zero is left out altogether."""
    active = {r["id"] for r in conn.execute(
        "SELECT id FROM accounts a WHERE active = 1 OR 0 = (SELECT balance FROM snapshots s WHERE s.account_id = a.id "
        "AND kind = 'entered' AND holding_id IS NULL ORDER BY id DESC LIMIT 1)")}
    if account_ids is not None:
        active &= account_ids
    holdings = {r["id"]: r["account_id"] for r in conn.execute("SELECT id, account_id FROM holdings WHERE active = 1")}
    split = set(holdings.values())
    rows = conn.execute(
        "SELECT account_id, holding_id, date, balance FROM snapshots"
        + (" WHERE kind = 'entered'" if entered_only else "") + " ORDER BY date, id"
    ).fetchall()
    rows = [r for r in rows if r["account_id"] in active
            and (r["holding_id"] is None or r["holding_id"] in holdings)]
    has_holding_balance = {r["account_id"] for r in rows if r["holding_id"] is not None}

    latest: dict[tuple, int] = {}  # (account, holding or None) -> balance
    moved: set[int] = set()        # accounts now counted through their holdings
    first_seen: dict[tuple, str] = {}
    by_day: dict[str, int] = {}
    for r in rows:
        acc, holding, day = r["account_id"], r["holding_id"], r["date"][:10]
        if holding is not None:
            moved.add(acc)
            latest.pop((acc, None), None)
        elif acc in moved or (acc in split and acc not in has_holding_balance):
            continue
        latest[(acc, holding)] = r["balance"]
        first_seen.setdefault((acc, holding), day)
        by_day[day] = sum(latest.values())
    points = sorted(by_day.items())
    if skip_setup and points:
        limit = (date.fromisoformat(points[0][0]) + timedelta(days=SETUP_DAYS)).isoformat()
        ready = max(d for d in first_seen.values() if d <= limit)
        points = [p for p in points if p[0] >= ready]
    return points


def value_at(points: list[tuple[str, int]], on_date: str) -> int | None:
    """The last known total on `on_date`, None if nothing was recorded by then."""
    i = bisect_right([d for d, _ in points], on_date)
    return points[i - 1][1] if i else None


def thin(points: list[tuple[str, int]], daily_span: int = 400) -> list[tuple[str, int]]:
    """Daily points up to about a year, then the last one of each week, keeping both ends."""
    if len(points) < 3 or _days(points[0][0], points[-1][0]) <= daily_span:
        return points
    weekly = {date.fromisoformat(d).isocalendar()[:2]: (d, v) for d, v in points}
    out = list(weekly.values())
    return out if out[0] == points[0] else [points[0]] + out


def _days(a: str, b: str) -> int:
    return (date.fromisoformat(b) - date.fromisoformat(a)).days


def changes(points: list[tuple[str, int]], now_total: int, today: date) -> list[dict]:
    """"today" and "this month" differences for the overview. Each is named after the
    day it's really measured from, so a jump across a gap never reads as one day's move."""
    today_s, month_start = today.isoformat(), today.replace(day=1).isoformat()
    out = []
    for cutoff, label, slack in ((today_s, "today", 1), (month_start, "this month", 7)):
        before = [p for p in points if p[0] < cutoff]
        if not before:
            continue
        since, value = before[-1]
        item = {"label": label if _days(since, cutoff) <= slack else None, "since": since, "amount": now_total - value}
        if item["amount"] and not any(c["since"] == since for c in out):
            out.append(item)
    return out
