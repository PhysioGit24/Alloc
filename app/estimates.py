"""Estimated value of each account today, from the balance you last entered plus public
market data since then. Estimates are always labelled as such and reset whenever you
enter a real balance."""
import math
from dataclasses import dataclass

from . import logic, sources
from .db import local_mode


@dataclass
class Estimate:
    account_id: int
    entered: int          # agorot, last entered balance
    entered_on: str
    value: int            # agorot, estimated today
    as_of: str            # date of the newest market data used
    basis: str            # short explanation shown in the app


def untyped(value: int, acc) -> bool:
    """On the phone, a fund worth 0 with no units is one whose balance wasn't typed, not a loss."""
    return not value and acc["shares"] is None and local_mode()


def gain_loss(current_value: int | None, invested: int | None) -> dict | None:
    """agorot in, {gain, pct} out. None when there's no cost basis to compare
    against."""
    if not invested or current_value is None:
        return None
    gain = current_value - invested
    return {"gain": gain, "pct": gain / invested * 100}


_MINOR = {"GBp": "GBP", "GBX": "GBP", "ILA": "ILS", "ILa": "ILS", "USc": "USD", "EUc": "EUR"}


def in_major_units(currency: str, value: float) -> tuple[str, float]:
    """Pence, agorot and cents quotes as full currency (case matters: GBp is pence, GBP is pounds);
    anything else comes back upper-cased and unchanged."""
    major = _MINOR.get(currency)
    return (major, value / 100) if major else (currency.upper(), value)


def compound(rows) -> float:
    """What 1 grows to over rows of monthly percentage returns."""
    return math.prod(1 + r["value"] / 100 for r in rows)


def fx_rate(conn, currency: str, on_or_before: str) -> float | None:
    currency = in_major_units(currency, 0)[0]
    if currency in ("ILS", ""):
        return 1.0
    row = conn.execute(
        "SELECT rate FROM fx WHERE currency = ? AND date <= ? ORDER BY date DESC LIMIT 1",
        (currency, on_or_before),
    ).fetchone()
    if not row:  # nothing that old yet: use the earliest rate we have
        row = conn.execute("SELECT rate FROM fx WHERE currency = ? ORDER BY date LIMIT 1", (currency,)).fetchone()
    return row["rate"] if row else None


def _price(conn, source, symbol, on_or_before=None):
    sql = "SELECT date, value, currency FROM market_data WHERE source = ? AND symbol = ? AND kind = 'price'"
    args = [source, symbol]
    if on_or_before:
        sql += " AND date <= ?"
        args.append(on_or_before)
    return conn.execute(sql + " ORDER BY date DESC LIMIT 1", args).fetchone()


def estimate(conn, account, snapshot) -> Estimate | None:
    if not snapshot or not account["price_source"] or not account["symbol"]:
        return None
    entered, on = snapshot["balance"], snapshot["date"]
    source = account["price_source"]

    if source in sources.PRICE_FETCHERS:  # a per-unit price, not a published % return
        # `holdings` rows have no `shares` column; `estimate()` is called with both
        # accounts and holdings rows (see holding_estimates), so this must not assume it.
        shares = account["shares"] if "shares" in account.keys() else None
        if shares is not None:
            from . import portfolio  # local import: portfolio.py imports this module at top level
            price = portfolio.market_price(conn, account)
            now = _price(conn, source, account["symbol"])
            if price is None or not now:
                return None
            basis = f"{shares:g} units × {account['symbol']} price"
            return Estimate(account["id"], entered, on, round(shares * price), now["date"], basis)

        then = _price(conn, source, account["symbol"], on) or None
        now = _price(conn, source, account["symbol"])
        if not then or not now or then["value"] <= 0:
            return None
        currency = now["currency"] or account["currency"] or "ILS"
        fx_cur, _ = in_major_units(currency, 0)  # pence move like pounds
        fx_then, fx_now = fx_rate(conn, fx_cur, then["date"]), fx_rate(conn, fx_cur, now["date"])
        if fx_then is None or fx_now is None:
            return None
        ratio = (now["value"] * fx_now) / (then["value"] * fx_then)
        basis = f"{account['symbol']} price" + ("" if fx_cur == "ILS" else f" and {fx_cur}/ILS rate")
        return Estimate(account["id"], entered, on, round(entered * ratio), now["date"], basis)

    if source in ("gemelnet", "pensianet"):
        rows = conn.execute(
            "SELECT date, value FROM market_data WHERE source = ? AND symbol = ? AND kind = 'monthly_return' "
            "AND date > ? ORDER BY date",
            (account["price_source"], account["symbol"], on[:7]),
        ).fetchall()
        if not rows:
            return Estimate(account["id"], entered, on, entered, on, "No newer fund return published yet")
        months = ", ".join(r["date"] for r in rows)
        return Estimate(account["id"], entered, on, round(entered * compound(rows)), rows[-1]["date"],
                        f"Published track returns for {months}")
    return None


def all_estimates(conn) -> dict[int, Estimate]:
    """Keyed by account id. Only plain accounts (no holdings) ever have their own
    price source, so holdings-having accounts simply have none here."""
    latest = logic.latest_balances(conn)
    out = {}
    for acc in conn.execute("SELECT * FROM accounts WHERE active = 1"):
        snap = latest.get(acc["id"])
        if snap is None or "id" not in snap:  # a holdings-summed dict, not a real snapshot row
            continue
        est = estimate(conn, acc, snap)
        if est:
            out[acc["id"]] = est
    return out


def holding_estimates(conn) -> dict[int, Estimate]:
    """Keyed by holding id, same idea as all_estimates but for funds inside a
    multi-fund account."""
    latest = logic.latest_holding_balances(conn)
    out = {}
    for h in conn.execute("SELECT * FROM holdings WHERE active = 1"):
        est = estimate(conn, h, latest.get(h["id"]))
        if est:
            out[h["id"]] = est
    return out


def holding_current_values(conn) -> dict[int, tuple[int, bool]]:
    """Best value per holding: (agorot, is_estimate)."""
    latest = logic.latest_holding_balances(conn)
    est = holding_estimates(conn)
    out = {}
    for hold_id, snap in latest.items():
        e = est.get(hold_id)
        out[hold_id] = (e.value, True) if e and e.value != snap["balance"] else (snap["balance"], False)
    return out


def current_values(conn) -> dict[int, tuple[int, bool]]:
    """Best value per account: (agorot, is_estimate). An account with active holdings
    is the sum of its holdings' own current values; one with none is its own."""
    latest = logic.latest_balances(conn)
    est = all_estimates(conn)
    holding_values = holding_current_values(conn)
    holdings_by_account: dict[int, list[int]] = {}
    for h in conn.execute("SELECT id, account_id FROM holdings WHERE active = 1"):
        holdings_by_account.setdefault(h["account_id"], []).append(h["id"])

    out = {}
    for acc_id, snap in latest.items():
        hold_ids = holdings_by_account.get(acc_id)
        if hold_ids:
            vals = [holding_values[hid] for hid in hold_ids if hid in holding_values]
            if vals:
                out[acc_id] = (sum(v for v, _ in vals), any(is_est for _, is_est in vals))
            continue
        e = est.get(acc_id)
        out[acc_id] = (e.value, True) if e and e.value != snap["balance"] else (snap["balance"], False)
    return out


def bucket_totals(conn, values: dict[int, tuple[int, bool]] | None = None) -> dict[str, tuple[int, bool]]:
    vals = values if values is not None else current_values(conn)
    totals: dict[str, list] = {}
    for acc in conn.execute("SELECT id, bucket FROM accounts WHERE active = 1"):
        if acc["id"] in vals:
            v, is_est = vals[acc["id"]]
            t = totals.setdefault(acc["bucket"], [0, False])
            t[0] += v
            t[1] = t[1] or is_est
    return {b: (v[0], v[1]) for b, v in totals.items()}
