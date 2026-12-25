"""Gain or loss of funds held in units. The user types the units and the day they bought
them; prices do the rest.

The gain is measured from that day (accounts.tracked_since), or from the day the fund was
entered when there's no date: the units at that day's price, plus every later purchase
(tracked_basis). Units typed up or down by hand count as bought or removed at the current
price, so correcting them never looks like a gain. `accounts.invested`, from when the money
put in was typed, only still counts for a fund without units."""
import json
from datetime import date, timedelta

from . import estimates, logic, portfolio, sources
from .db import local_mode, transaction

PRICE_SLACK_DAYS = 10


def follow_units(conn, account_id: int, money: int | None = None, exact: bool = False) -> int:
    """Bring tracked_basis in line with the account's units, after they changed. `money` is
    what the change cost; with `exact`, the basis moves by precisely that (undoing).
    Returns how much the basis moved. The caller holds the transaction."""
    acc = conn.execute("SELECT * FROM accounts WHERE id = ?", (account_id,)).fetchone()
    if not acc or acc["shares"] is None:
        return 0
    price = portfolio.market_price(conn, acc)
    units, had, basis = acc["shares"], acc["tracked_units"], acc["tracked_basis"]
    if basis is None or not had:  # nothing followed yet, or everything was sold: start from today
        if not price or not units:
            return 0
        start = money if money is not None and not exact and had == 0 else round(units * price)
        _store(conn, account_id, date.today().isoformat(), units, start)
        return start - (basis or 0)
    change = units - had
    if abs(change) < 1e-9:
        return 0
    if exact and money is not None:
        moved = money
    elif change < 0:
        moved = -round(basis * min(1.0, -change / had))
    elif money is not None:
        moved = money
    elif price:
        moved = round(change * price)
    else:
        return 0
    _store(conn, account_id, acc["tracked_since"], units, max(0, basis + moved))
    return moved


def unit_price_on(conn, acc, day: str) -> float | None:
    """Agorot for one of today's units on a past day: from the exchange's own history, else
    from a price already on file close to it. None when neither has it."""
    if acc["price_source"] not in sources.PRICE_FETCHERS or not acc["symbol"]:
        return None
    try:
        currency, price = sources.fetch_price_on(acc["price_source"], acc["symbol"], day)
        currency, price = estimates.in_major_units(currency or acc["currency"] or "ILS", price)
        return price * (1.0 if currency == "ILS" else sources.fetch_fx_on(currency, day)) * 100
    except (sources.SourceError, ValueError):
        return _price_around(conn, acc, day)


def rate_on(conn, acc, day: str) -> float | None:
    """Shekels per unit of the fund's currency that day, for the tax on a foreign fund."""
    currency = estimates.in_major_units(acc["currency"] or "ILS", 0)[0]
    if currency == "ILS":
        return None
    try:
        return sources.fetch_fx_on(currency, day)
    except (sources.SourceError, ValueError):
        return None


def count_from(conn, account_id: int, day: str, unit_price: float, rate: float | None = None) -> None:
    """Measure the gain from the day the units were bought, at that day's price. Purchases
    ticked off in a session keep the money they really cost."""
    acc = conn.execute("SELECT * FROM accounts WHERE id = ?", (account_id,)).fetchone()
    ticks = _ticks(conn, account_id)
    before = acc["shares"] - sum(u for u, _ in ticks)
    if before < 0:  # fewer units than were ticked: they can't be told apart
        before, ticks = acc["shares"], []
    _store(conn, account_id, day, acc["shares"], round(before * unit_price) + sum(m for _, m in ticks))
    conn.execute("UPDATE accounts SET tracked_fx = ? WHERE id = ?", (rate, account_id))


def count_from_entry(conn, account_id: int) -> None:
    """Back to the day the fund was entered, after its purchase date was cleared."""
    _store(conn, account_id, None, None, None)
    _start_from_first_entry(conn, conn.execute("SELECT * FROM accounts WHERE id = ?", (account_id,)).fetchone())


def restart(conn, account_id: int) -> None:
    """The fund now points at another security, so the old starting price means nothing."""
    _store(conn, account_id, None, None, None)
    follow_units(conn, account_id)


def _store(conn, account_id, since, units, basis) -> None:
    conn.execute("UPDATE accounts SET tracked_since = ?, tracked_units = ?, tracked_basis = ? WHERE id = ?",
                 (since, units, basis, account_id))


def _followed(acc) -> bool:
    return bool(acc is not None and acc["shares"] and acc["tracked_basis"])


def of(value: int, acc) -> dict | None:
    """{"gain", "pct", "basis", "since"} for one account: from its purchase or entry day when
    it's held in units, else against the money once typed in (`since` is None). None when
    there is nothing to measure against."""
    if acc is None or (not value and acc["shares"] is None and local_mode()):  # not typed yet, not a loss
        return None
    basis, since = (acc["tracked_basis"], acc["tracked_since"]) if _followed(acc) else (acc["invested"], None)
    out = estimates.gain_loss(value, basis)
    return {**out, "basis": basis, "since": since} if out else None


def since_typed(value: int, estimate) -> dict | None:
    """For a fund without units that follows its price: the change since its balance was typed."""
    out = estimates.gain_loss(value, estimate.entered) if estimate and estimate.entered_on < estimate.as_of else None
    return {**out, "basis": estimate.entered, "since": estimate.entered_on[:10]} if out else None


def buys(conn, account_id: int) -> list[dict]:
    """Purchases ticked off on this fund in a monthly session, newest first."""
    out = []
    for t in conn.execute("SELECT amount, done_at, applied FROM transfers WHERE applied IS NOT NULL ORDER BY done_at DESC, id DESC"):
        applied = json.loads(t["applied"])
        if applied.get("account_id") == account_id and (applied.get("shares") or 0) > 0:
            out.append({"date": (t["done_at"] or "")[:10], "units": applied["shares"], "money": applied.get("invested") or t["amount"]})
    return out


def price_days(conn, accounts) -> dict[int, str | None]:
    """Each fund's latest price (or return) date, None when it has no daily source."""
    out = {}
    for acc in accounts:
        row = conn.execute("SELECT MAX(date) d FROM market_data WHERE source = ? AND symbol = ? AND source != ''",
                           (acc["price_source"], acc["symbol"])).fetchone() if acc["symbol"] else None
        out[acc["id"]] = row["d"] if row else None
    return out


def total(funds: list[tuple]) -> dict | None:
    """The same for several (value, account or None) together, over the funds held in units,
    or over the ones with money typed in when none is."""
    funds = [(v, a) for v, a in funds if v]
    used = [(v, a) for v, a in funds if _followed(a)]
    since, mixed, column = None, False, "invested"
    if used:
        column = "tracked_basis"
        days = [a["tracked_since"] for _, a in used]
        since = min(days)
        mixed = (date.fromisoformat(max(days)) - date.fromisoformat(since)).days > PRICE_SLACK_DAYS
    else:
        used = [(v, a) for v, a in funds if a is not None and a["invested"]]
    out = estimates.gain_loss(sum(v for v, _ in used), sum(a[column] for _, a in used)) if used else None
    if not out:
        return None
    text = "against what you put in" if not since else \
        "since you bought or entered each fund" if mixed else f"since {logic.fmt_date_label(since)}"
    return {**out, "since": since, "partial": len(used) < len(funds), "text": text}


# ---- once, for funds that were there before this existed -------------------------------

def set_up(conn) -> None:
    """On start: give every fund held in units its starting point. Safe to run again."""
    with transaction(conn):
        for acc in conn.execute("SELECT * FROM accounts WHERE active = 1 AND shares > 0 AND tracked_basis IS NULL").fetchall():
            _start_from_first_entry(conn, acc)


def _ticks(conn, account_id: int) -> list[tuple[float, int]]:
    """(units, money) of every ticked purchase or sale on this account, signed."""
    out = []
    for t in conn.execute("SELECT amount, action, applied FROM transfers WHERE applied IS NOT NULL"):
        applied = json.loads(t["applied"])
        if applied.get("account_id") == account_id and applied.get("shares"):
            out.append((applied["shares"], applied.get("invested") or (t["amount"] if applied["shares"] > 0 else -t["amount"])))
    return out


def _start_from_first_entry(conn, acc) -> None:
    first = conn.execute("SELECT MIN(date) d FROM snapshots WHERE account_id = ? AND kind = 'entered' AND balance > 0",
                         (acc["id"],)).fetchone()["d"]
    ticks = _ticks(conn, acc["id"])
    before = acc["shares"] - sum(u for u, _ in ticks)
    price = _price_around(conn, acc, first[:10]) if first else None
    if price and before >= 0:
        _store(conn, acc["id"], first[:10], acc["shares"], round(before * price) + sum(m for _, m in ticks))
    else:
        follow_units(conn, acc["id"])


def _price_around(conn, acc, day: str) -> float | None:
    """Agorot per unit on `day`, or the nearest price within a few days of it."""
    if acc["price_source"] not in sources.PRICE_FETCHERS or not acc["symbol"]:
        return None
    d = date.fromisoformat(day)
    rows = conn.execute(
        "SELECT date, value, currency FROM market_data WHERE source = ? AND symbol = ? AND kind = 'price' AND date BETWEEN ? AND ?",
        (acc["price_source"], acc["symbol"], (d - timedelta(days=PRICE_SLACK_DAYS)).isoformat(),
         (d + timedelta(days=PRICE_SLACK_DAYS)).isoformat())).fetchall()
    rows = [r for r in rows if r["value"] > 0]
    if not rows:
        return None
    # The last close by then; only without one, the first after it.
    row = max((r for r in rows if r["date"] <= day), key=lambda r: r["date"], default=None) or min(rows, key=lambda r: r["date"])
    currency, value = estimates.in_major_units(row["currency"] or acc["currency"] or "ILS", row["value"])
    rate = estimates.fx_rate(conn, currency, row["date"])
    return value * rate * 100 if rate else None
