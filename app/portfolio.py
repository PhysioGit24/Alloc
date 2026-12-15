"""Glue between the database and the calculator: which funds are in each portfolio,
what they are worth today, and what one unit costs."""
from . import calculator, estimates, logic, sources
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


def market_price(conn, account) -> int | None:
    """Agorot per unit from the latest market price, converted to shekels."""
    source = account["price_source"]
    if source in sources.PRICE_FETCHERS and account["symbol"]:
        row = estimates._price(conn, source, account["symbol"])
        if row and row["value"] > 0:
            currency, value = estimates.in_major_units((row["currency"] or account["currency"] or "ILS").upper(), row["value"])
            rate = estimates.fx_rate(conn, currency, row["date"])
            if rate:
                return round(value * rate * 100)
    return None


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
                    unpriced=_unpriced(h, value, price),
                ))
        else:
            value = values.get(acc["id"], (0, False))[0]
            price = market_price(conn, acc) or acc["unit_price"]
            out.append(calculator.Fund(
                acc["id"], acc["name"], value, acc["target_pct"] or 0.0, price, symbol=acc["symbol"],
                unpriced=_unpriced(acc, value, price)))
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
