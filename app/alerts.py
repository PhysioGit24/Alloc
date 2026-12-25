"""Stale-data and anomaly alerts. Each condition opens one alert (keyed, so it is not
repeated daily) and closes it by itself once the condition clears.

Phone notifications are optional (FD_NTFY_URL, e.g. a self-hosted ntfy topic). They
never contain amounts or account names, only "N new alerts, open the app"."""
import os
import urllib.request
from datetime import date, timedelta

from . import estimates, exposure, logic, returns, riseup, sources
from .db import app_name, get_setting, now, transaction

STALE_SOURCE_DAYS = 3
STALE_BALANCE_DAYS = 45
STALE_PRICE_DAYS = 10  # longer than any holiday closing
SESSION_DUE_DAY = 5
RISEUP_WARN_DAYS = 5


def evaluate(conn, today: date | None = None) -> dict[str, tuple[str, str]]:
    """-> {key: (kind, message)} for every condition true right now."""
    today = today or date.today()
    found: dict[str, tuple[str, str]] = {}

    # A public source has not worked for a few days.
    in_use = {f"{a['price_source']} {a['symbol']}" for a in conn.execute("SELECT * FROM accounts WHERE active = 1")}
    for s in conn.execute("SELECT * FROM source_status"):
        kind, _, symbol = s["source"].partition(" ")
        if kind in sources.PRICE_SOURCES and symbol != returns.BENCHMARK_SYMBOL and s["source"] not in in_use:
            continue  # a number no fund uses any more
        last_ok = (s["last_ok"] or "")[:10]
        if not last_ok or date.fromisoformat(last_ok) < today - timedelta(days=STALE_SOURCE_DAYS):
            since = logic.fmt_date_label(last_ok) if last_ok else "it was added"
            found[f"source:{s['source']}"] = (
                "stale", f"{s['source']} hasn't updated since {since}, so estimates use the last good data.",
            )

    # The source answers, but with an old price, or never had one for this number.
    for acc in conn.execute("SELECT MIN(id) id, name, price_source, symbol FROM accounts WHERE active = 1 AND symbol != '' "
                            "AND COALESCE(shares, 1) > 0 GROUP BY price_source, symbol"):
        if acc["price_source"] not in sources.PRICE_FETCHERS or f"source:{acc['price_source']} {acc['symbol']}" in found:
            continue
        day = conn.execute("SELECT MAX(date) d FROM market_data WHERE source = ? AND symbol = ? AND kind = 'price'",
                           (acc["price_source"], acc["symbol"])).fetchone()["d"]
        tried = conn.execute("SELECT 1 FROM source_status WHERE source = ?",
                             (f"{acc['price_source']} {acc['symbol']}",)).fetchone()
        if not day and not tried:  # added since the last price run
            found[f"price:{acc['id']}"] = ("stale", f"Prices arrive overnight for {acc['name']}.")
        elif not day:
            found[f"price:{acc['id']}"] = ("stale", f"No price found for {acc['name']}. Check its number or ticker.")
        elif date.fromisoformat(day[:10]) < today - timedelta(days=STALE_PRICE_DAYS):
            found[f"price:{acc['id']}"] = ("stale", f"{acc['name']}'s latest price is from {logic.fmt_date_label(day)}, so its value may be out of date.")

    # A balance nobody has entered for a while. A shares-tracked fund is designed to
    # go untouched for months between buys/sells - its freshness is covered by the
    # stale-source check above instead, so it's excluded here.
    latest = logic.latest_balances(conn)
    follows = estimates.all_estimates(conn)
    split = {h["account_id"] for h in conn.execute("SELECT account_id FROM holdings WHERE active = 1")}
    recent = (today - timedelta(days=STALE_BALANCE_DAYS)).isoformat()
    for acc in conn.execute("SELECT * FROM accounts WHERE active = 1"):
        if acc["shares"] is not None or (acc["id"] in split and acc["id"] not in latest):
            continue
        if acc["price_source"] in sources.PRICE_FETCHERS and acc["id"] in follows and follows[acc["id"]].as_of >= recent:
            continue  # its value follows the daily price from the balance typed
        snap = latest.get(acc["id"])
        if not snap:
            found[f"balance:{acc['id']}"] = ("stale", f"{acc['name']} has no balance yet.")
        elif date.fromisoformat(snap["date"]) < today - timedelta(days=STALE_BALANCE_DAYS):
            found[f"balance:{acc['id']}"] = ("stale", f"{acc['name']} was last updated on {logic.fmt_date_label(snap['date'])}.")

    # Last month's session not approved by the 5th.
    if today.day >= SESSION_DUE_DAY:
        prev = (today.replace(day=1) - timedelta(days=1)).strftime("%Y-%m")
        row = conn.execute("SELECT status FROM sessions WHERE month = ?", (prev,)).fetchone()
        since = get_setting(conn, "setup_done") or conn.execute("SELECT MIN(created_at) FROM users").fetchone()[0] or ""
        set_up_since = since[:7] > prev  # a new household had no session then
        if not set_up_since and (not row or row["status"] != "approved"):
            found[f"session:{prev}"] = ("stale", f"{logic.fmt_month_label(prev, short=True)}'s session isn't approved yet.")

    # Sharp moves in an estimate since the last daily run.
    threshold = float(get_setting(conn, "anomaly_pct") or 5)
    for e in estimates.all_estimates(conn).values():
        prev = conn.execute(
            "SELECT balance, date FROM snapshots WHERE account_id = ? AND kind = 'estimated' AND date < ? "
            "ORDER BY date DESC, id DESC LIMIT 1",
            (e.account_id, today.isoformat()),
        ).fetchone()
        if prev and prev["balance"]:
            move = (e.value / prev["balance"] - 1) * 100
            if abs(move) >= threshold:
                name = conn.execute("SELECT name FROM accounts WHERE id = ?", (e.account_id,)).fetchone()["name"]
                found[f"move:{e.account_id}:{today.isoformat()}"] = (
                    "anomaly", f"{name} moved {logic.fmt_pct(move)} since {logic.fmt_date_label(prev['date'])} (estimate).",
                )
    # One tagged market is carrying most of the money - no amounts, just the share.
    share = exposure.max_market_share(conn, include_pension=True)
    threshold = float(get_setting(conn, "exposure_max_pct") or 70)
    if share and share[1] > threshold:
        market, pct = share
        found["exposure:concentration"] = (
            "stale", f"{market} is {pct:.0f}% of your money, "
            f"above your {threshold:g}% setting.",
        )

    # RiseUp's code stops working after a while; say so a few days ahead.
    row = conn.execute("SELECT connected_at FROM riseup_connection").fetchone()
    if row:
        expires = date.fromisoformat(row["connected_at"][:10]) + timedelta(days=riseup.TOKEN_DAYS)
        if today >= expires:  # its own key, so it notifies again
            found["riseup:expired"] = ("stale", "The RiseUp connection has expired.")
        elif today >= expires - timedelta(days=RISEUP_WARN_DAYS):
            found["riseup:expiring"] = (
                "stale", f"The RiseUp connection expires on {logic.fmt_date_label(expires.isoformat())}.")

    return found


def refresh(conn, today: date | None = None) -> int:
    """Open new alerts, close cleared ones. Returns the number of new alerts."""
    found = evaluate(conn, today)
    new = 0
    with transaction(conn):
        open_rows = {r["key"]: r for r in conn.execute("SELECT * FROM alerts WHERE resolved_at IS NULL")}
        for key, (kind, message) in found.items():
            if key in open_rows:
                conn.execute("UPDATE alerts SET message = ? WHERE key = ?", (message, key))
            else:
                conn.execute(
                    "INSERT INTO alerts (id, key, kind, message, created_at) VALUES (new_id(), ?, ?, ?, ?) "
                    "ON CONFLICT(key) DO UPDATE SET message = excluded.message, resolved_at = NULL, "
                    "created_at = excluded.created_at, "
                    # a move's key is dated, so reopening it is the same day's news: don't push it twice
                    "notified = CASE WHEN alerts.kind = 'anomaly' THEN alerts.notified ELSE 0 END",
                    (key, kind, message, now()),
                )
                new += 1
        for key in set(open_rows) - set(found):
            conn.execute("UPDATE alerts SET resolved_at = ? WHERE key = ?", (now(), key))
    return new


def _href(key: str) -> str:
    kind, _, rest = key.partition(":")
    if kind == "session":
        return f"/session/{rest}"
    if kind == "balance":
        return "/session?step=balances"
    if kind in ("move", "price"):
        return f"/accounts/{rest.split(':')[0]}/edit"
    if kind == "exposure":
        return "/exposure"
    if kind == "riseup":
        return "/settings/riseup"
    return "/tracks"


def display(conn, today: date | None = None) -> list[dict]:
    """What needs attention right now, for the overview, each linking to where it's fixed. Stale balances
    are one line however many funds there are, since one monthly session fixes them all."""
    out, stale = [], []
    for key, (kind, message) in sorted(evaluate(conn, today).items(), key=lambda a: a[1][0]):
        (stale if key.startswith("balance:") else out).append({"kind": kind, "message": message, "href": _href(key), "key": key})
    if len(stale) == 1:
        out += stale
    elif stale:
        names = [conn.execute("SELECT name FROM accounts WHERE id = ?", (int(a["key"].split(":")[1]),)).fetchone()
                 for a in stale]
        names = [n["name"] for n in names if n]
        listed = ", ".join(names[:-1]) + f" and {names[-1]}" if len(names) > 1 else "".join(names)
        out.append({"kind": "stale", "href": "/session?step=balances",
                    "message": f"{len(stale)} balances need updating: {listed}."})
    for r in conn.execute("SELECT DISTINCT name FROM accounts"):
        for a in out:
            a["message"] = logic.isolate(a["message"], r["name"])
    return out


def _push(text: str) -> None:
    req = urllib.request.Request(os.environ["FD_NTFY_URL"], data=text.encode(), method="POST", headers={"Title": app_name()})
    if token := os.environ.get("FD_NTFY_TOKEN"):
        req.add_header("Authorization", f"Bearer {token}")
    urllib.request.urlopen(req, timeout=5).read()


def ping(message: str) -> bool:
    """One phone notification right away (FD_NTFY_URL), e.g. "a passkey was added".
    No amounts or account names. Never raises: a missed ping must not break a save."""
    if not os.environ.get("FD_NTFY_URL"):
        return False
    try:
        _push(message)
    except Exception:  # noqa: BLE001 - best effort
        return False
    return True


def notify(conn) -> bool:
    pending = conn.execute("SELECT COUNT(*) c FROM alerts WHERE resolved_at IS NULL AND notified = 0").fetchone()["c"]
    if not os.environ.get("FD_NTFY_URL") or not pending:
        return False
    _push(f"{app_name()}: {pending} new alert{'s' if pending > 1 else ''}. Open the app to see {'them' if pending > 1 else 'it'}.")
    with transaction(conn):
        conn.execute("UPDATE alerts SET notified = 1 WHERE resolved_at IS NULL")
    return True
