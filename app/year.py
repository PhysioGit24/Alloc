"""One printable year-end summary: what was saved, net worth before/after tax,
returns, exposure, every decision made, goal progress, and a tax-filing checklist.
Reuses the other features' own modules rather than re-deriving any of their math.
"""
import json
from datetime import date

from . import exposure, history, logic, planner, projection, returns, tax
from .db import get_setting, set_setting, transaction

CHECKLIST_ITEMS = [
    ("pension_self", "Self-deposits to pension (sections 45A/47)"),
    ("donations", "Donations (section 46) - keep the receipts"),
    ("life_insurance", "Life insurance premiums"),
    ("hishtalmut_above_employer", "Keren Hishtalmut deposits above the employer's"),
    ("children_credit", "Children's credit points"),
    ("academic_credit", "Academic degree credit points"),
    ("foreign_broker_gains", "Capital gains/losses to offset from foreign brokers (Form 867 from Israeli brokers)"),
    ("annual_reports", "Download the annual reports from your pension and savings funds"),
]


def last_full_year(today: date | None = None) -> int:
    return (today or date.today()).year - 1


def year_bounds(year: int, today: date | None = None) -> tuple[str, str]:
    today = today or date.today()
    end = f"{year}-12-31" if year < today.year else today.isoformat()
    return f"{year}-01-01", end


def savings_at(conn, on_date: str) -> int:
    """Total of the balances entered by `on_date`, across every active account."""
    return history.value_at(history.timeline(conn, entered_only=True), on_date) or 0


def net_items_at(conn, on_date: str) -> tuple[int, int]:
    """(assets, liabilities) as of `on_date`, from net_values history."""
    assets = liabilities = 0
    for item in conn.execute("SELECT * FROM net_items WHERE active = 1"):
        row = conn.execute(
            "SELECT value FROM net_values WHERE item_id = ? AND date <= ? ORDER BY date DESC, id DESC LIMIT 1",
            (item["id"], on_date),
        ).fetchone()
        if row:
            if item["kind"] == "asset":
                assets += row["value"]
            else:
                liabilities += row["value"]
    return assets, liabilities


def net_worth_at(conn, on_date: str) -> dict:
    """Before-tax net worth as of a date - exact, from the actual snapshot/
    net_values history (unlike app/tax.py, which only ever estimates "today")."""
    savings = savings_at(conn, on_date)
    extra_assets, liabilities = net_items_at(conn, on_date)
    assets = savings + extra_assets
    return {"savings": savings, "assets": assets, "liabilities": liabilities, "net": assets - liabilities}


def yearly_allocations(conn, year: int) -> dict:
    """Total saved that year (approved allocations only), per bucket and per month."""
    rows = conn.execute(
        "SELECT s.month, a.bucket, a.amount FROM allocations a JOIN sessions s ON s.id = a.session_id "
        "WHERE s.status = 'approved' AND s.month LIKE ? ORDER BY s.month", (f"{year}-%",),
    ).fetchall()
    by_bucket: dict[str, int] = {}
    by_month: dict[str, int] = {}
    for r in rows:
        by_bucket[r["bucket"]] = by_bucket.get(r["bucket"], 0) + r["amount"]
        by_month[r["month"]] = by_month.get(r["month"], 0) + r["amount"]
    taken_out = conn.execute(
        "SELECT COALESCE(SUM(w.amount), 0) FROM withdrawals w JOIN sessions s ON s.id = w.session_id "
        "WHERE s.status = 'approved' AND s.month LIKE ?", (f"{year}-%",)).fetchone()[0]
    return {"total": sum(by_bucket.values()), "taken_out": taken_out, "by_bucket": by_bucket, "by_month": by_month}


def checklist_state(conn, year: int) -> set[str]:
    raw = get_setting(conn, f"year_checklist_{year}")
    try:
        return set(json.loads(raw)) if raw else set()
    except (ValueError, TypeError):
        return set()


def save_checklist(conn, year: int, checked: set[str]) -> None:
    valid = {k for k, _ in CHECKLIST_ITEMS}
    with transaction(conn):
        set_setting(conn, f"year_checklist_{year}", json.dumps(sorted(checked & valid)))


def has_data(conn, year: int) -> bool:
    return conn.execute("SELECT 1 FROM snapshots WHERE date LIKE ? UNION SELECT 1 FROM sessions WHERE month LIKE ? LIMIT 1",
                        (f"{year}-%", f"{year}-%")).fetchone() is not None


def summary(conn, year: int, today: date | None = None) -> dict:
    today = today or date.today()
    start, end = year_bounds(year, today)

    if not has_data(conn, year):
        return {"year": year, "has_data": False, "checklist": checklist_state(conn, year)}

    alloc = yearly_allocations(conn, year)
    nw_start, nw_end = net_worth_at(conn, start), net_worth_at(conn, end)
    # After-tax here is an estimate: today's overall effective rate (total tax a
    # the live portfolio_tax() ÷ today's total savings) applied to each date's
    # savings. A true historical reconstruction would need that date's own CPI/
    # FX/cost-basis state, which is out of scope for a yearly summary - flagged
    # on the page itself, not just here.
    today_tax, today_nw = tax.portfolio_tax(conn), projection.net_worth(conn)
    # Without the pension, as on the Net worth page: it's paid out monthly and taxed differently.
    taxed_now = today_nw["savings"] - today_tax["pension_value"]
    effective_rate = today_tax["total_tax"] / taxed_now if taxed_now else 0.0
    pension_ids = {r["id"] for r in conn.execute("SELECT id FROM accounts WHERE bucket = 'pension'")}
    pension = history.timeline(conn, pension_ids, entered_only=True)
    for nw, day in ((nw_start, start), (nw_end, end)):
        pension_then = history.value_at(pension, day) or 0
        nw["after_tax"] = nw["net"] - pension_then - round((nw["savings"] - pension_then) * effective_rate)

    from . import portfolio as pm
    portfolio_returns = {}
    for key in pm.GROUPS:
        br = returns.bucket_returns(conn, key, today=today)
        portfolio_returns[key] = br.get("years", {}).get(year) if br.get("enough_history") else None

    income = get_setting(conn, f"income_{year}")
    income_val = int(income) if income and income.strip().lstrip("-").isdigit() else None
    savings_rate = ((alloc["total"] - alloc["taken_out"]) / income_val * 100) if income_val else None

    return {
        "year": year, "has_data": True, "alloc": alloc, "nw_start": nw_start, "nw_end": nw_end,
        "surtax_unknown": today_tax["surtax"] is None, "nw_change": nw_end["net"] - nw_start["net"], "income": income_val, "savings_rate": savings_rate,
        "portfolio_returns": portfolio_returns,
        "goals": planner.goal_plans(conn),  # today's state - no historical goal-progress log exists to look back at
        "decisions": [d for d in logic.decision_log(conn) if d["session"]["month"].startswith(f"{year}-")],
        # Exposure is also "as of today", not reconstructed for the year - same reason as net worth's after-tax
        # figure (no historical per-account tag/value snapshot exists to look back at).
        "exposure_market": exposure.breakdown(conn, "market"),
        "checklist": checklist_state(conn, year),
    }


def offered_year(today: date) -> int | None:
    """The year in review the overview offers: from 15 December to the end of January."""
    if today.month == 12 and today.day >= 15:
        return today.year
    if today.month == 1:
        return today.year - 1
    return None
