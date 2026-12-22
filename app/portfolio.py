"""Glue between the database and the calculator: which funds are in each portfolio,
what they are worth today, and what one unit costs."""
from datetime import date

from . import calculator, estimates, logic, makeup, projection, sources
from .db import BUCKETS, get_setting

# The four "goal" tiles on the Accounts page (Emergency/Short-term/Long-term/IRA).
# Named GROUPS here (not "goals") because the `goals` table/planner module already
# means something else: savings targets with a target date, not this grouping.
GROUPS = {
    "emergency": BUCKETS["emergency"], "short_term": BUCKETS["short_term"],
    "long_term": BUCKETS["long_term"], "ira": "IRA",
}
CALC_KEYS = {"long_term", "short_term", "ira"}  # the subset the calculator plans for


def group_of(account) -> str | None:
    """Which of the 4 goal tiles this account belongs to, or None (hishtalmut/
    pension, which stay on the Pension page, or portfolio='none')."""
    if account["portfolio"] == "none":
        return None
    if account["portfolio"] == "ira":
        return "ira"
    return account["bucket"] if account["bucket"] in GROUPS else None


def portfolio_of(account) -> str | None:
    g = group_of(account)
    return g if g in CALC_KEYS else None


def liquidity_of(account, today: date | None = None) -> tuple[str, int | None]:
    """("available" | "invested" | "locked", the year it unlocks when that's known)."""
    if account["bucket"] == "pension" or group_of(account) == "ira":
        return "locked", None
    if account["bucket"] == "hishtalmut":
        lock = projection.hishtalmut_liquidity(account["opened_on"], today)
        if lock and lock["liquid"]:
            return "invested", None
        return "locked", int(lock["date"][:4]) if lock else None
    return ("invested" if account["bucket"] == "long_term" else "available"), None


def locked_ids(conn) -> set[int]:
    return {a["id"] for a in conn.execute("SELECT * FROM accounts") if liquidity_of(a)[0] == "locked"}


def liquidity(conn, values: dict, today: date | None = None) -> dict:
    """Savings by how soon they can be used, what unlocks in which year, and the Hishtalmut
    funds that can't say because their opening date is missing."""
    totals = {"available": 0, "invested": 0, "locked": 0}
    unlocks: dict[int, int] = {}
    undated = []
    for acc in conn.execute("SELECT * FROM accounts WHERE active = 1"):
        if acc["id"] in values:
            kind, year = liquidity_of(acc, today)
            totals[kind] += values[acc["id"]][0]
            if acc["bucket"] == "hishtalmut" and kind == "locked" and not year:
                undated.append(acc)
            if year:
                unlocks[year] = unlocks.get(year, 0) + values[acc["id"]][0]
    return {**totals, "unlocks": dict(sorted(unlocks.items())), "undated": undated}


def market_price(conn, account) -> int | None:
    """Agorot per unit from the latest market price, converted to shekels."""
    source = account["price_source"]
    if source in sources.PRICE_FETCHERS and account["symbol"]:
        row = estimates._price(conn, source, account["symbol"])
        if row and row["value"] > 0:
            currency, value = estimates.in_major_units(row["currency"] or account["currency"] or "ILS", row["value"])
            rate = estimates.fx_rate(conn, currency, row["date"])
            if rate:
                return round(value * rate * 100)
    return None


def price_line(conn, account, since: str | None = None) -> list[tuple[str, int]]:
    """(day, agorot per unit in shekels) for every daily price of a fund since `since`."""
    if account["price_source"] not in sources.PRICE_FETCHERS or not account["symbol"]:
        return []
    out = []
    for row in conn.execute("SELECT date, value, currency FROM market_data WHERE source = ? AND symbol = ? AND kind = 'price' "
                            "AND value > 0 AND date >= ? ORDER BY date", (account["price_source"], account["symbol"], since or "")):
        currency, value = estimates.in_major_units(row["currency"] or account["currency"] or "ILS", row["value"])
        rate = estimates.fx_rate(conn, currency, row["date"])
        if rate:
            out.append((row["date"], round(value * rate * 100)))
    return out


def _unpriced(row, value: int, price: int | None) -> bool:
    return bool(row["symbol"] and row["price_source"] in sources.PRICE_FETCHERS and not price and not value)


def _build_funds(conn, matches) -> list[calculator.Fund]:
    """One Fund per account normally; an account with active holdings contributes one
    Fund per holding instead, each priced and targeted independently. `matches` is a
    predicate over an account row deciding which ones to include."""
    values = estimates.current_values(conn)
    holding_values = estimates.holding_current_values(conn)
    out = []
    for acc in conn.execute("SELECT * FROM accounts WHERE active = 1 ORDER BY name"):
        if not matches(acc):
            continue
        holds = conn.execute(
            "SELECT * FROM holdings WHERE account_id = ? AND active = 1 ORDER BY name", (acc["id"],)
        ).fetchall()
        if holds:
            for h in holds:
                value = holding_values.get(h["id"], (0, False))[0]
                price = market_price(conn, h) or h["unit_price"]
                out.append(calculator.Fund(
                    h["id"] + calculator.HOLDING_ID_OFFSET, f"{acc['name']} – {h['name']}", value,
                    h["target_pct"] or 0.0, price, kind="holding", symbol=h["symbol"],
                    unpriced=_unpriced(h, value, price), owner=acc["owner"],
                ))
        else:
            value = values.get(acc["id"], (0, False))[0]
            price = market_price(conn, acc) or acc["unit_price"]
            out.append(calculator.Fund(
                acc["id"], acc["name"], value, acc["target_pct"] or 0.0, price, symbol=acc["symbol"],
                unpriced=_unpriced(acc, value, price), owner=acc["owner"]))
    return out


def funds(conn, portfolio: str) -> list[calculator.Fund]:
    return _build_funds(conn, lambda acc: portfolio_of(acc) == portfolio)


def group_funds(conn, group: str) -> list[calculator.Fund]:
    return _build_funds(conn, lambda acc: group_of(acc) == group)


def group_accounts(conn, group: str) -> list:
    """Raw account rows in one goal tile - for the detail page's add/edit forms,
    which need institution/price_source/shares/invested (fields a calculator.Fund
    doesn't carry)."""
    return [a for a in conn.execute("SELECT * FROM accounts WHERE active = 1 ORDER BY name")
            if group_of(a) == group]


def broker_accounts(conn, institution: str) -> list:
    """Raw account rows at one broker - the "By broker" equivalent of
    group_accounts(). Hishtalmut/pension stay excluded (they're on /retirement),
    matching the broker list's existing behavior before this."""
    return [a for a in conn.execute("SELECT * FROM accounts WHERE active = 1 ORDER BY name")
            if (a["institution"] or "Other") == institution and a["bucket"] not in ("hishtalmut", "pension")]


def broker_funds(conn, institution: str) -> list[calculator.Fund]:
    return _build_funds(conn, lambda acc: (acc["institution"] or "Other") == institution
                         and acc["bucket"] not in ("hishtalmut", "pension"))


def settings(conn) -> dict:
    return {
        "band_pct": float(get_setting(conn, "calc_band_pct") or 10),
        "fee": int(get_setting(conn, "calc_fee") or 0),
        "min_trade": int(get_setting(conn, "calc_min_trade") or 0),
        "reserve": int(get_setting(conn, "calc_reserve") or 0),
    }


def calculate(conn, portfolio: str, amount: int) -> calculator.Result:
    return calculator.calculate(amount, funds(conn, portfolio), portfolio, **settings(conn))


def drift(conn, portfolio: str) -> list[dict]:
    """Rows for the drift chart: share now against target and band."""
    fs = funds(conn, portfolio)
    band = settings(conn)["band_pct"]
    pct = calculator.shares({f.account_id: f.value for f in fs})
    rows = []
    for f in fs:
        low, high = f.target_pct * (1 - band / 100), f.target_pct * (1 + band / 100)
        now = pct.get(f.account_id, 0.0)
        rows.append({"fund": f, "now": now, "low": low, "high": high,
                     "ok": low - 1e-9 <= now <= high + 1e-9})
    return rows


def session_results(conn, session) -> list[calculator.Result]:
    """Calculator plans for this month's long-term and short-term money (short-term only
    once its funds have targets)."""
    alloc = logic.allocations(conn, session["id"])
    out = [calculate(conn, "long_term", alloc.get("long_term", 0))]
    short = alloc.get("short_term", 0)
    if short:
        r = calculate(conn, "short_term", short)
        if r.plans:
            out.append(r)
    return out


# ---- today's map and the Funds tab --------------------------------------------------
# One filter over every fund, pension included, in the order the household reads them.
MAP_FILTERS = {"all": "All", "short_term": "Short", "long_term": "Long", "emergency": "Emergency fund",
               "hishtalmut_ira": "Hishtalmut / IRA", "pension": "Pension"}


def map_key(account) -> str:
    if account["portfolio"] == "ira" or account["bucket"] == "hishtalmut":
        return "hishtalmut_ira"
    return account["bucket"]


def _prices(conn, row, n: int) -> list[float]:
    """The last `n` daily prices of a fund, oldest first; empty without a daily source."""
    if row["price_source"] not in sources.PRICE_FETCHERS or not row["symbol"]:
        return []
    rows = conn.execute("SELECT value FROM market_data WHERE source = ? AND symbol = ? AND kind = 'price' AND value > 0 "
                        "ORDER BY date DESC LIMIT ?", (row["price_source"], row["symbol"], n)).fetchall()
    return [r["value"] for r in reversed(rows)]


def map_funds(conn, key: str = "all") -> list[dict]:
    """Every fund under one filter, largest first: its value, its price's change since the
    day before (None without two prices), its share of its own bucket against its target,
    and a week of prices. "all" leaves pension out, as the savings total does."""
    accounts = {a["id"]: a for a in conn.execute("SELECT * FROM accounts WHERE active = 1")}
    keep = (lambda a: map_key(a) != "pension") if key == "all" else (lambda a: map_key(a) == key)
    out = []
    for f in _build_funds(conn, keep):
        if f.kind == "holding":
            row = conn.execute("SELECT * FROM holdings WHERE id = ?", (f.real_id,)).fetchone()
            acc, href = accounts[row["account_id"]], f"/accounts/holdings/{f.real_id}/edit"
        else:
            row = acc = accounts[f.real_id]
            href = f"/accounts/{f.real_id}/edit"
        week = _prices(conn, row, 7)
        out.append({"fund": f, "group": group_of(acc) or acc["bucket"], "href": href, "spark": week, "currency": row["currency"] or "ILS",
                    "short": makeup.short_label({"exposure_index": "", "track": "", "exposure_market": "", **dict(row)}),
                    "change": (week[-1] / week[-2] - 1) * 100 if len(week) > 1 else None})
    # Share of its own bucket, which is what its target is a share of.
    totals: dict = {}
    for m in out:
        totals[m["group"]] = totals.get(m["group"], 0) + m["fund"].value
    for m in out:
        m["share"] = m["fund"].value * 100 / totals[m["group"]] if totals[m["group"]] else 0.0
    return sorted(out, key=lambda m: -m["fund"].value)


def ticker(conn) -> list[dict]:
    """The strip over the overview, from data the daily job already keeps: each currency's
    rate and its change, then the S&P 500 (the returns benchmark) when it's there."""
    cells = []
    for (currency,) in conn.execute("SELECT DISTINCT currency FROM fx ORDER BY currency = 'USD' DESC, currency LIMIT 3").fetchall():
        rates = [r["rate"] for r in conn.execute("SELECT rate FROM fx WHERE currency = ? ORDER BY date DESC LIMIT 2", (currency,))]
        cells.append({"name": f"{currency}/ILS", "value": f"{rates[0]:.2f}",
                      "change": (rates[0] / rates[1] - 1) * 100 if len(rates) > 1 else None})
    spy = _prices(conn, {"price_source": "yahoo", "symbol": "SPY"}, 2)
    if len(spy) > 1:
        cells.append({"name": "S&P 500", "value": None, "change": (spy[1] / spy[0] - 1) * 100})
    return cells


def prices_as_of(conn) -> str | None:
    """The newest daily price the app has."""
    return conn.execute("SELECT MAX(date) FROM market_data WHERE kind = 'price'").fetchone()[0]
