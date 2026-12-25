"""After-tax net worth, following Israeli capital gains tax for individuals. An
estimate for planning, not tax advice - the page says so too.

- IRA: never taxed.
- Pension: excluded from after-tax totals entirely (shown separately).
- Keren Hishtalmut: counted as tax-free in the total (tax-free once 6 years have
  passed; the tax that would apply if withdrawn early is shown as a note only).
- Everything else (emergency, short-term, long-term, including keren kaspit):
  taxed on the real gain at `capital_gains_rate` (default 25%), with gains and
  losses offsetting each other across all of them, as if sold in the same year.

Two tax methods, picked per fund (`accounts.tax_method`, defaulting from currency):
- `ils_cpi`: funds bought in shekels. Real gain = nominal gain minus the inflationary
  part of the cost (CPI now / CPI then).
- `foreign_fx`: securities bought in foreign currency. The gain is measured two ways
  (as if held in the foreign currency, and as the actual shekel result) and the
  smaller gain / smaller-magnitude loss is used - never the larger of either.

The math functions here are pure (plain numbers in, a dict out) so they're easy to
test independently of the database; `fund_tax`/`portfolio_tax` do the DB lookups
(current value, cost basis, CPI, FX rates) and call them.
"""
from datetime import date, timedelta

from . import estimates, projection, sources
from .db import get_setting, transaction

# Amounts in agorot. Sources: Form 1325 (2025)
# https://www.gov.il/BlobFolder/service/reporting-and-payment-2025-annual-tax-report-for-individuals/he/Service_Pages_Income_tax_annual-report-2026_1325-2025-ACC.pdf
# and, for the surtax (מס יסף), Tax Authority instruction 5/2025
# https://www.gov.il/BlobFolder/policy/inst-05-2025/he/IncomeTax_inst-05-2025.pdf
# surtax_all applies to all taxable income above the threshold, surtax_capital on top
# of it to capital income that passes the threshold by itself.
TAX_RULES = {"tax_year": 2026, "last_checked": "2026-12-22", "capital_gains_rate": 0.25,
             "surtax_threshold": 72_156_000, "surtax_all": 0.03, "surtax_capital": 0.02}

# Tax index by TASE number, read from the fund's tax annex: (index, annex, last checked).
# Only ever a suggestion - never written over a saved choice.
VERIFIED_TAX_INDEX = {
    "1159250": ("USD", "https://mayafiles.tase.co.il/rpdf/1244001-1245000/P1244042-01.pdf", "2026-12-22"),
    "1183441": ("CPI", "https://mayafiles.tase.co.il/rpdf/1428001-1429000/P1428719-01.pdf", "2026-12-22"),
}


def ils_cpi_tax(cost: int, nominal_gain: int, inflation_pct: float) -> dict:
    """cost, nominal_gain in agorot. inflation_pct = cpi_now / cpi_then - 1 (can be
    negative). A nominal loss is never enlarged by inflation; inflation never adds
    to a gain either when it was itself negative."""
    if nominal_gain <= 0:
        return {"taxable_gain": 0, "deductible_loss": -nominal_gain, "inflationary_amount": 0}
    inflationary_amount = round(cost * inflation_pct) if inflation_pct > 0 else 0
    return {"taxable_gain": max(0, nominal_gain - inflationary_amount), "deductible_loss": 0,
            "inflationary_amount": inflationary_amount}


def foreign_fx_tax(cost_fx: float, value_fx: float, rate_now: float, cost_ils: int, value_ils: int) -> dict:
    """A = the gain as if held in the foreign currency, converted at today's rate.
    B = the actual nominal shekel gain (today's value vs. the shekel cost at
    purchase). Both gains -> the smaller is taxable. Both losses -> the smaller
    (closer to zero) is deductible. Mixed sign -> neither (no gain, no loss)."""
    a = (value_fx - cost_fx) * rate_now
    b = value_ils - cost_ils
    if a > 0 and b > 0:
        return {"taxable_gain": round(min(a, b)), "deductible_loss": 0}
    if a < 0 and b < 0:
        return {"taxable_gain": 0, "deductible_loss": round(min(-a, -b))}
    return {"taxable_gain": 0, "deductible_loss": 0}


def cpi_at(conn, day: str) -> float | None:
    """The index last published before `day` (YYYY-MM-DD)."""
    d = date.fromisoformat(day)
    # CBS publishes on the 15th, sometimes a day early, so the 15th may be a month off.
    year, month = divmod(d.year * 12 + d.month - 1 - (1 if d.day >= 16 else 2), 12)
    row = conn.execute(
        "SELECT value FROM market_data WHERE source = 'cbs' AND kind = 'cpi' AND date <= ? ORDER BY date DESC LIMIT 1",
        (f"{year:04d}-{month + 1:02d}",),
    ).fetchone()
    return row["value"] if row else None


def tax_method(account) -> str:
    return account["tax_method"] or ("ils_cpi" if (account["currency"] or "ILS").upper() == "ILS" else "foreign_fx")


def index_used(account) -> str | None:
    """What this fund's tax is linked to today: "CPI", a currency, or None if a currency is needed and unknown."""
    if tax_method(account) == "ils_cpi":
        return "CPI"
    currency = account["tax_currency"] or estimates.in_major_units(account["currency"] or "USD", 0)[0]
    return None if currency == "ILS" else currency


def purchase_day(conn, account, today: str) -> tuple[str, bool]:
    """-> (day the cost is measured from, whether it is only approximate)."""
    if account["invested_date"]:
        return account["invested_date"], False
    row = conn.execute(
        "SELECT MIN(date) d FROM snapshots WHERE account_id = ? AND kind = 'entered'", (account["id"],)
    ).fetchone()
    return (row["d"] if row and row["d"] else today), True


def rate_near(conn, currency: str, day: str) -> float | None:
    """The stored rate for a past day. Unlike estimates.fx_rate, never one from another time."""
    start = date.fromisoformat(day) - timedelta(days=sources.PAST_WINDOW_DAYS)
    row = conn.execute("SELECT rate FROM fx WHERE currency = ? AND date BETWEEN ? AND ? ORDER BY date DESC LIMIT 1",
                       (currency, start.isoformat(), day)).fetchone()
    return row["rate"] if row else None


def fetch_purchase_rate(conn, account_id: int) -> None:
    """Store the Bank of Israel rate of a fund's purchase day, if its tax needs one and it isn't there."""
    account = conn.execute("SELECT * FROM accounts WHERE id = ?", (account_id,)).fetchone()
    currency = index_used(account)
    if currency in (None, "CPI"):
        return
    day = purchase_day(conn, account, date.today().isoformat())[0]
    if rate_near(conn, currency, day) is not None:
        return
    try:
        rate = sources.fetch_fx_on(currency, day)
    except (sources.SourceError, ValueError):
        return  # fund_tax says "rate missing"; the daily job tries again
    with transaction(conn):
        conn.execute("INSERT OR IGNORE INTO fx (date, currency, rate) VALUES (?, ?, ?)", (day, currency, rate))


def fund_tax(conn, account, value: int, today: str | None = None) -> dict:
    """One fund's gain/loss and taxable gain or deductible loss, in isolation
    (before any loss offset against other funds - see portfolio_tax)."""
    today = today or date.today().isoformat()
    method = tax_method(account)
    out = {
        "account": account, "value": value, "method": method, "cost": None, "cost_unknown": False,
        "approx_date": False, "approx_fx": False, "approx_cpi": False, "nominal_gain": 0, "taxable_gain": 0,
        "deductible_loss": 0, "note": "",
    }
    verified = VERIFIED_TAX_INDEX.get(account["symbol"])
    if verified and verified[0] != index_used(account):
        out["suggested"] = verified[0]  # shown, never applied
    # Units bought on a known day have a known cost; only without one does the typed amount count.
    from_date = bool(account["invested_date"] and account["shares"] and account["tracked_basis"]
                     and account["tracked_since"] == account["invested_date"])
    invested = account["tracked_basis"] if from_date else account["invested"]
    if invested and estimates.untyped(value, account):
        out["cost_unknown"] = True
        out["note"] = "Type the balance to include this in the tax estimate."
        return out
    if not invested:
        out["cost_unknown"] = True
        out["note"] = "Add the purchase date to include this in the tax estimate."
        return out

    invested_date, out["approx_date"] = purchase_day(conn, account, today)

    out["cost"] = invested
    nominal_gain = value - invested
    out["nominal_gain"] = nominal_gain

    if method == "ils_cpi":
        cpi_then, cpi_now = cpi_at(conn, invested_date), cpi_at(conn, today)
        if cpi_then and cpi_now:
            r = ils_cpi_tax(invested, nominal_gain, cpi_now / cpi_then - 1)
        else:
            r = {"taxable_gain": max(0, nominal_gain), "deductible_loss": max(0, -nominal_gain), "inflationary_amount": 0}
            out["approx_cpi"] = True
            out["note"] = "CPI unavailable - showing the nominal gain, not inflation-adjusted."
        out.update(r)
        return out

    # foreign_fx
    quoted = estimates.in_major_units(account["currency"] or "USD", 0)[0]
    currency = account["tax_currency"] or quoted
    if currency == "ILS":
        out["note"], out["not_counted"] = "tax currency missing", True
        return out
    # tracked_fx and invested_fx are in the quoted currency, so useless for another tax currency.
    from_date, same = from_date and currency == quoted, currency == quoted
    rate_now = estimates.fx_rate(conn, currency, today)
    invested_fx = None if from_date or not same else account["invested_fx"]
    if rate_now is not None and not invested_fx:
        rate_then = (account["tracked_fx"] if from_date else None) or rate_near(conn, currency, invested_date)
        if rate_then:
            invested_fx, out["approx_fx"] = invested / rate_then, True
    if rate_now is None or not invested_fx:
        out["note"], out["not_counted"] = "rate missing", True
        return out
    out.update(foreign_fx_tax(invested_fx, value / rate_now, rate_now, invested, value))
    return out


def gains_by_owner(conn, rows: list[dict]) -> dict[str, int]:
    """Each person's gains net of their own losses, only where positive. Attributed to a person, for the surtax threshold
    (which is per person). A 'joint' fund splits between the two registered users;
    with any other number of users registered, it's simply kept under 'joint'."""
    users = [r["name"] for r in conn.execute("SELECT name FROM users ORDER BY id LIMIT 2").fetchall()]
    out: dict[str, int] = {}
    for r in rows:
        gain = r.get("taxable_gain", 0) - r.get("deductible_loss", 0)
        if not gain:
            continue
        owner = (r["account"]["owner"] or "joint").strip() or "joint"
        if owner == "joint" and len(users) == 1:
            owner = users[0]
        if owner == "joint" and len(users) == 2:
            half = gain // 2
            out[users[0]] = out.get(users[0], 0) + half
            out[users[1]] = out.get(users[1], 0) + (gain - half)
        else:
            out[owner] = out.get(owner, 0) + gain
    return {owner: gain for owner, gain in out.items() if gain > 0}


def other_income_key(year: int | str, user_id: int) -> str:
    """Settings key for a person's other taxable income; per year, so it is never carried over."""
    return f"other_income_{year}_{user_id}"


def surtax_amount(gain_by_owner: dict[str, int], threshold: int, other_income: dict[str, int]) -> int | None:
    """מס יסף caused by selling: what each person's gain adds on top of their other income.
    None when someone with a gain has no other income on record - never guessed."""
    total = 0
    for owner, gain in gain_by_owner.items():
        other = other_income.get(owner)
        if other is None:
            return None
        added = max(0, other + gain - threshold) - max(0, other - threshold)
        total += round(added * TAX_RULES["surtax_all"] + max(0, gain - threshold) * TAX_RULES["surtax_capital"])
    return total


def portfolio_tax(conn, today: str | None = None, values: dict | None = None) -> dict:
    """Every active account's tax treatment, with loss offset applied across the
    taxable ones (emergency/short-term/long-term, not IRA/pension/Hishtalmut)."""
    from . import portfolio as pm  # local import: portfolio.py is imported by main at top level

    today = today or date.today().isoformat()
    values = values if values is not None else estimates.current_values(conn)
    rate = float(get_setting(conn, "capital_gains_rate") or TAX_RULES["capital_gains_rate"] * 100) / 100
    rows: list[dict] = []
    pension_value = 0

    for acc in conn.execute("SELECT * FROM accounts WHERE active = 1 ORDER BY bucket, name"):
        value = values.get(acc["id"], (0, False))[0]
        if acc["bucket"] == "pension":
            pension_value += value
            continue
        group = pm.group_of(acc)
        if group == "ira":
            rows.append({"account": acc, "group": "ira", "value": value, "method": "ira",
                         "cost": None, "cost_unknown": False, "approx_date": False, "approx_fx": False,
                         "nominal_gain": 0, "taxable_gain": 0, "deductible_loss": 0, "tax": 0,
                         "after_tax": value, "note": "IRA - never taxed."})
            continue
        if acc["bucket"] == "hishtalmut":
            r = fund_tax(conn, acc, value, today)
            r["group"] = "hishtalmut"
            r["tax"] = round(rate * r["taxable_gain"])
            liq = projection.hishtalmut_liquidity(acc["opened_on"], date.fromisoformat(today))
            if liq and liq["liquid"]:
                r["after_tax"], hint = value, "Tax-free - 6 years have passed."
            else:
                r["after_tax"] = value  # counted as tax-free in the total either way
                hint = (f"Would owe about ₪{r['tax'] / 100:,.0f} if withdrawn now; counted as tax-free "
                        "since no early withdrawal is planned.") if r["tax"] else "Would owe nothing if withdrawn now."
            r["note"] = (r["note"] + " " if r["note"] else "") + hint
            rows.append(r)
            continue
        # taxable: emergency / short_term / long_term (ira already handled above)
        r = fund_tax(conn, acc, value, today)
        r["group"] = group
        r["tax"] = round(rate * r["taxable_gain"])
        r["after_tax"] = value - r["tax"]
        rows.append(r)

    taxable_rows = [r for r in rows if r["group"] in ("emergency", "short_term", "long_term")]
    total_gain = sum(r["taxable_gain"] for r in taxable_rows)
    total_loss = sum(r["deductible_loss"] for r in taxable_rows)
    net_gain = max(0, total_gain - total_loss)
    carry_forward = max(0, total_loss - total_gain)
    base_tax = round(rate * net_gain)
    threshold = int(get_setting(conn, "surtax_threshold") or TAX_RULES["surtax_threshold"])
    surtax_on = get_setting(conn, "include_surtax") == "1"
    surtax, unowned = 0, []
    if surtax_on:
        other = {}
        for u in conn.execute("SELECT id, name FROM users"):
            saved = get_setting(conn, other_income_key(today[:4], u["id"]))
            if saved:
                other[u["name"]] = int(saved)
        names = {u["name"] for u in conn.execute("SELECT name FROM users")}
        gains = gains_by_owner(conn, taxable_rows)
        unowned = [o for o in gains if o not in names]  # no one to enter other income for
        surtax = surtax_amount({o: g for o, g in gains.items() if o in names}, threshold, other)

    return {
        "rows": rows, "pension_value": pension_value, "rate": rate,
        "total_gain": total_gain, "total_loss": total_loss, "net_gain": net_gain,
        "carry_forward": carry_forward, "base_tax": base_tax, "surtax": surtax,
        "total_tax": base_tax + (surtax or 0),
        "rules_year": TAX_RULES["tax_year"], "rules_stale": int(today[:4]) > TAX_RULES["tax_year"], "surtax_unowned": unowned,
        "unknown_cost": [r for r in rows if r.get("cost_unknown") or r.get("not_counted")],
        "surtax_threshold": threshold,
        "surtax_hint": surtax_on and net_gain > threshold,
    }
