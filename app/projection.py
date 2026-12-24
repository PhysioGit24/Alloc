"""Retirement projection and net worth. Projections are in today's shekels (real
returns), before tax, and only as good as their assumptions, which the page shows."""
import math
from datetime import date, timedelta

from . import estimates, history
from .db import get_setting

SCENARIOS = [("Cautious", 0.02), ("Expected", 0.04), ("Strong", 0.06)]
FULL_HISTORY_YEARS = 30  # a fund's own record counts in full only once it is this long
HISHTALMUT_LOCK_YEARS = 6
WITHDRAWAL_RATE = 0.04  # a year, from liquid savings in retirement


def retirement_income(pension_balance: int, savings_balance: int, factor: float) -> dict:
    """Monthly income in retirement. Only pension and Hishtalmut turn into an annuity; liquid
    savings are drawn down at WITHDRAWAL_RATE. app/static/whatif.js mirrors this."""
    # Whole shekels each, so the split on screen adds up to the total. floor(x + .5) is JS's Math.round.
    pension = math.floor(pension_balance / factor / 100 + 0.5) * 100
    savings = math.floor(savings_balance * WITHDRAWAL_RATE / 12 / 100 + 0.5) * 100
    return {"pension_income": pension, "savings_income": savings, "total": pension + savings}


def _fund_annual_yield(conn, acc) -> float | None:
    """Best-effort annualized historical return for one fund, from whatever price
    or published-return history is on file for it: the first-to-last price CAGR,
    or the geometric mean of published monthly returns."""
    if acc["price_source"] == "yahoo" and acc["symbol"]:
        rows = conn.execute(
            "SELECT date, value FROM market_data WHERE source = 'yahoo' AND symbol = ? AND kind = 'price' ORDER BY date",
            (acc["symbol"],),
        ).fetchall()
        if len(rows) < 2 or rows[0]["value"] <= 0:
            return None
        first, last = date.fromisoformat(rows[0]["date"]), date.fromisoformat(rows[-1]["date"])
        days = (last - first).days
        if days < 365:  # a few good weeks, stretched to a year, would promise the moon
            return None
        total_return = rows[-1]["value"] / rows[0]["value"] - 1
        return (1 + total_return) ** (365 / days) - 1
    if acc["price_source"] in ("gemelnet", "pensianet") and acc["symbol"]:
        rows = conn.execute(
            "SELECT value FROM market_data WHERE source = ? AND symbol = ? AND kind = 'monthly_return' ORDER BY date",
            (acc["price_source"], acc["symbol"]),
        ).fetchall()
        if not rows:
            return None
        return estimates.compound(rows) ** (12 / len(rows)) - 1
    return None


def bucket_annual_yield(conn, bucket: str, values: dict | None = None) -> float | None:
    """Value-weighted historical annual yield across a bucket's priced funds, or
    None when none of them have enough price history yet."""
    accounts = conn.execute("SELECT * FROM accounts WHERE active = 1 AND bucket = ?", (bucket,)).fetchall()
    values = values if values is not None else estimates.current_values(conn)
    total = weighted = 0.0
    for acc in accounts:
        y = _fund_annual_yield(conn, acc)
        if y is None:
            continue
        v = values.get(acc["id"], (0, False))[0]
        total += v
        weighted += v * y
    return weighted / total if total else None


def _history_years(conn, acc) -> float:
    """How many years of prices or published returns stand behind _fund_annual_yield."""
    if acc["price_source"] == "yahoo":
        row = conn.execute("SELECT MIN(date) a, MAX(date) b FROM market_data WHERE source = 'yahoo' AND symbol = ? "
                           "AND kind = 'price'", (acc["symbol"],)).fetchone()
        return (date.fromisoformat(row["b"]) - date.fromisoformat(row["a"])).days / 365
    return conn.execute("SELECT COUNT(*) c FROM market_data WHERE source = ? AND symbol = ? AND kind = 'monthly_return'",
                        (acc["price_source"], acc["symbol"])).fetchone()["c"] / 12


def expected_real_return(conn, bucket: str, inflation: float, values: dict) -> tuple[float, float] | None:
    """(yearly return after inflation, years of history behind it) for a long projection, or
    None when no fund has a history. A few good years say little about the next thirty, so a
    fund's own record counts for its length out of FULL_HISTORY_YEARS and the usual
    assumption for the rest. Funds without a record count at the assumption."""
    assumed = SCENARIOS[1][1]
    total = rates = known = years_sum = 0.0
    for acc in conn.execute("SELECT * FROM accounts WHERE active = 1 AND bucket = ?", (bucket,)).fetchall():
        v = values.get(acc["id"], (0, False))[0]
        nominal = _fund_annual_yield(conn, acc)
        rate = assumed
        if nominal is not None:
            years = _history_years(conn, acc)
            rate += ((1 + nominal) / (1 + inflation) - 1 - assumed) * min(1.0, years / FULL_HISTORY_YEARS)
            known += v
            years_sum += v * years
        total += v
        rates += v * rate
    return (rates / total, years_sum / known) if known else None


def future_value(balance: int, monthly: int, years: int, rate: float) -> int:
    months = years * 12
    r = (1 + rate) ** (1 / 12) - 1
    grown = balance * (1 + r) ** months
    contributions = monthly * (((1 + r) ** months - 1) / r if r else months)
    return round(grown + contributions)


def chart_series(balance: int, monthly: int, savings: int, savings_monthly: int, years: int, scenarios) -> dict:
    return {name: [(str(y), future_value(balance, monthly, y, rate) + future_value(savings, savings_monthly, y, rate))
                   for y in range(years + 1)] for name, rate in scenarios}


def monthly_deposits(conn) -> int:
    """Pension and Hishtalmut deposits a month. For each of the two, the funds' own deposits
    when any is set, else the total in Settings."""
    total = 0
    for bucket, setting in (("pension", "pension_monthly_contribution"), ("hishtalmut", "hishtalmut_monthly")):
        own = conn.execute("SELECT SUM(monthly_deposit) FROM accounts WHERE active = 1 AND bucket = ?",
                           (bucket,)).fetchone()[0]
        total += int(get_setting(conn, setting) or 0) if own is None else own
    return total


def retirement(conn, values: dict | None = None) -> dict:
    from . import planner  # here, because planner imports this module

    totals = estimates.bucket_totals(conn, values=values)
    balance = sum(totals.get(b, (0, False))[0] for b in ("pension", "hishtalmut"))
    savings = totals.get("long_term", (0, False))[0]  # IRA is in this bucket
    savings_monthly = planner.recent_monthly(conn, "long_term")
    years = int(get_setting(conn, "years_to_retirement") or 0)
    monthly = monthly_deposits(conn)
    factor = float(get_setting(conn, "pension_conversion_factor") or 200)
    inflation = float(get_setting(conn, "assumed_inflation_pct") or 2.5) / 100

    record = expected_real_return(conn, "pension", inflation,
                                  values if values is not None else estimates.current_values(conn))
    if record:
        # The same distance between scenarios as the assumed ones.
        scenarios = [(name, record[0] + rate - SCENARIOS[1][1]) for name, rate in SCENARIOS]
        basis = "historical"
    else:
        scenarios = SCENARIOS  # exactly today's behavior when there's no history yet
        basis = "assumed"

    rows = []
    for name, rate in scenarios:
        pension_fv = future_value(balance, monthly, years, rate)
        savings_fv = future_value(savings, savings_monthly, years, rate)
        rows.append({"name": name, "rate": rate, "balance": pension_fv + savings_fv,
                     **retirement_income(pension_fv, savings_fv, factor)})
    # What an extra 500 a month changes, in whichever scenario is "Expected".
    extra = future_value(0, 500_00, years, scenarios[1][1])
    # Year-by-year path per scenario, for the band chart on the Retirement page.
    chart = chart_series(balance, monthly, savings, savings_monthly, years, scenarios) if years > 0 else None
    # The Trinity Study's well-known 4%-withdrawal-rate heuristic, applied to the
    # Expected scenario - a plain-language sufficiency check, not a simulation.
    expenses = int(get_setting(conn, "monthly_expenses") or 0)
    safe_monthly = rows[1]["total"]
    sufficiency = {
        "safe_monthly": safe_monthly, "expenses": expenses,
        "pct": round(safe_monthly / expenses * 100) if expenses else None,
    }
    return {
        "balance": balance, "years": years, "monthly": monthly, "factor": factor, "basis": basis,
        "history_years": record[1] if record else 0, "assumed_rate": SCENARIOS[1][1], "full_history": FULL_HISTORY_YEARS,
        "scenarios": rows, "extra_500": {"balance": extra, "monthly_pension": round(extra / factor)},
        "chart": chart, "sufficiency": sufficiency,
    }


def hishtalmut_liquidity(opened_on: str | None, today: date | None = None) -> dict | None:
    if not opened_on:
        return None
    today = today or date.today()
    try:
        o = date.fromisoformat(opened_on)
    except ValueError:  # saved before dates were checked
        return None
    if o > today:
        return None
    try:
        liquid = o.replace(year=o.year + HISHTALMUT_LOCK_YEARS)
    except ValueError:  # 29 February
        liquid = o.replace(year=o.year + HISHTALMUT_LOCK_YEARS, day=28)
    return {"date": liquid.isoformat(), "liquid": liquid <= today, "days": (liquid - today).days}


def net_worth(conn, values: dict | None = None) -> dict:
    totals = estimates.bucket_totals(conn, values=values)
    savings = sum(v for v, _ in totals.values())
    items = []
    for it in conn.execute("SELECT * FROM net_items WHERE active = 1 ORDER BY kind, name"):
        v = conn.execute(
            "SELECT value, date FROM net_values WHERE item_id = ? ORDER BY date DESC, id DESC LIMIT 1", (it["id"],)
        ).fetchone()
        items.append({"item": it, "value": v["value"] if v else 0, "date": v["date"] if v else None})
    assets = savings + sum(i["value"] for i in items if i["item"]["kind"] == "asset")
    debts = sum(i["value"] for i in items if i["item"]["kind"] == "liability")
    return {"savings": savings, "items": items, "assets": assets, "liabilities": debts, "net": assets - debts}


def savings_timeline(conn, exclude: set[int] = frozenset()) -> list[tuple[str, int]]:
    """history.timeline() for every account but the excluded ones, starting once the
    first accounts are all entered."""
    ids = {r["id"] for r in conn.execute("SELECT id FROM accounts")} - exclude
    return history.timeline(conn, ids, skip_setup=True)


def value_history(conn, days: int | None = None, today: date | None = None,
                  values: dict | None = None, exclude: set[int] = frozenset()) -> list[tuple[str, int]]:
    """Total savings over time, for the overview chart: entered balances and the daily
    estimates together, ending with today's estimate, so the line shows from the first
    day there is data. `exclude` leaves out accounts by id (the overview leaves out locked ones)."""
    today = today or date.today()
    points = savings_timeline(conn, exclude)
    if days is not None and points:
        cutoff = (today - timedelta(days=days)).isoformat()
        before = [p for p in points if p[0] < cutoff]
        points = [p for p in points if p[0] >= cutoff]
        if before:
            points.insert(0, (cutoff, before[-1][1]))
    values = values if values is not None else estimates.current_values(conn)
    active = {r["id"] for r in conn.execute("SELECT id FROM accounts WHERE active = 1")}
    now_total = sum(v for i, (v, _) in values.items() if i in active - exclude)
    if not points and not now_total:
        return []
    return history.thin([p for p in points if p[0] < today.isoformat()] + [(today.isoformat(), now_total)])


def net_worth_history(conn, net_now: int, today: date | None = None) -> list[tuple[str, int]]:
    """Savings plus other assets minus debts on every day any of them changed, ending
    with today's figure. Starts with the savings; an asset counts from its first value."""
    today_s = (today or date.today()).isoformat()
    savings = savings_timeline(conn)
    rows = conn.execute(
        "SELECT v.item_id, v.date, CASE WHEN i.kind = 'liability' THEN -v.value ELSE v.value END AS value "
        "FROM net_values v JOIN net_items i ON i.id = v.item_id WHERE i.active = 1 ORDER BY v.date, v.id").fetchall()
    latest: dict[int, int] = {}
    items: dict[str, int] = {}
    for r in rows:
        latest[r["item_id"]] = r["value"]
        items[r["date"][:10]] = sum(latest.values())
    item_points = sorted(items.items())
    start = savings[0][0] if savings else ""
    days = sorted({d for d, _ in savings} | {d for d in items if d >= start})
    points = [(d, (history.value_at(savings, d) or 0) + (history.value_at(item_points, d) or 0)) for d in days]
    if not points:
        return []
    return history.thin([p for p in points if p[0] < today_s] + [(today_s, net_now)])
