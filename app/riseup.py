"""The household's own RiseUp data, read only, to suggest how much can be put aside.

The token goes to BASE and nowhere else. Nothing RiseUp answers is stored or logged, and
errors carry a fixed message only: never the token or a response body.
"""
import base64
import json
import sqlite3
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from . import db

BASE = "https://input.riseup.co.il"
ISRAEL = ZoneInfo("Asia/Jerusalem")
TIMEOUT = 5  # seconds for a whole call: the app serves one request at a time
MAX_BYTES = 1_000_000
TOKEN_DAYS = 30  # the longest RiseUp lets a code live
TOKEN_RULE = r"riseup_pat_[A-Za-z0-9_-]{1,500}"

CONNECT_AGAIN = "The saved RiseUp code can't be read any more. Connect again."
UNREACHABLE = "RiseUp can't be reached right now."
CHANGED = "RiseUp's answer has changed since this app was written, so there is no suggestion."
NO_FORECAST = ("RiseUp has no forecast for the accounts: they weren't updated in the last 2 days, "
               "or there is rolling credit.")
NO_PLAN = "RiseUp has no plan for this month's everyday spending yet, so there is no suggestion."
# Raised only after both answers were read, so the code itself works.
CODE_WORKS = {"forecast": NO_FORECAST, "plan": NO_PLAN}
HTTP_ERRORS = {
    401: "The RiseUp code expired or was revoked. Connect again.",
    403: "The RiseUp code is missing a permission: balances:read and budget:read are needed.",
    429: "RiseUp asks to wait. Try again in a minute.",
}


class RiseUpError(Exception):
    pass


class _NoRedirects(urllib.request.HTTPRedirectHandler):
    """A redirect would take the token along to wherever it points."""

    def redirect_request(self, *args):
        return None


_opener = urllib.request.build_opener(_NoRedirects)


def _not_a_number(text):
    raise ValueError(text)


def fetch(token: str, path: str, params: dict | None = None):
    """The parsed JSON of a GET, with every fraction as a Decimal."""
    url = BASE + path + ("?" + urllib.parse.urlencode(params) if params else "")
    done = []  # (data, error message)
    deadline = time.monotonic() + TIMEOUT

    def run():
        try:
            req = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}", "Accept": "application/json"})
            body = b""
            with _opener.open(req, timeout=TIMEOUT) as resp:
                while chunk := resp.read1(65536):
                    body += chunk
                    if len(body) > MAX_BYTES or time.monotonic() > deadline:
                        raise ValueError("too large or too slow")
            done.append((json.loads(body, parse_float=Decimal, parse_constant=_not_a_number), None))
        except urllib.error.HTTPError as exc:
            done.append((None, HTTP_ERRORS.get(exc.code, UNREACHABLE)))
        except Exception:
            done.append((None, UNREACHABLE))

    # A socket timeout restarts with every byte; only waiting from outside bounds the whole call.
    # shortcut: a server dripping its headers leaves this thread behind, fine for one fixed host.
    worker = threading.Thread(target=run, daemon=True)
    worker.start()
    worker.join(TIMEOUT)
    data, error = done[0] if done else (None, UNREACHABLE)
    if error:
        raise RiseUpError(error)
    return data


def _agorot(value) -> int:
    # bool is an int to Python; the size limit keeps 1e999999 from becoming a huge integer.
    if isinstance(value, bool) or not isinstance(value, (int, Decimal)) or not abs(value) < 10**12:
        raise ValueError("not an amount")
    return round(value * 100)


def today() -> date:
    """RiseUp's months and days are Israel's, whatever the server's clock is set to."""
    return datetime.now(ISRAEL).date()


def _day(text: str) -> date:
    """The day in Israel of a date or a datetime; one without an offset is already Israel time."""
    if len(text) == 10:
        return date.fromisoformat(text)
    moment = datetime.fromisoformat(text)
    return (moment.astimezone(ISRAEL) if moment.tzinfo else moment).date()


def _categories(budget) -> list[tuple[dict, date | None, dict]]:
    """-> [(envelope, its end date (exclusive) if it has one, its trackingCategory)]"""
    out = []
    for envelope in budget["envelopes"]:
        if envelope["type"] == "trackingCategory":
            details = envelope["details"]
            end = details.get("endDate")
            out.append((envelope, _day(end) if end else None, details["trackingCategory"]))
    return out


def until_date(budget, today: date) -> date:
    """The last day of RiseUp's month, never before today."""
    try:
        ends = [end for _, end, _ in _categories(budget) if end]
    except (KeyError, TypeError, ValueError, AttributeError):
        raise RiseUpError(CHANGED) from None
    next_month = (today.replace(day=1) + timedelta(days=32)).replace(day=1)
    return max(today, (max(ends) if ends else next_month) - timedelta(days=1))


def read(token: str, today: date) -> tuple[dict, dict]:
    """-> (budget, balances), the two answers suggest() works from."""
    budget = fetch(token, "/api/external/budget/current")
    until = until_date(budget, today).isoformat()
    return budget, fetch(token, "/api/external/future-balances", {"futureDateForPrediction": until})


def _spent(actuals) -> int:
    """Expenses minus incomes, without the excluded ones."""
    spent = 0
    for actual in actuals:
        if actual.get("isExcluded"):
            continue
        if not isinstance(actual["isIncome"], bool):
            raise ValueError("no direction")
        # isIncome says which way the money went; the sign of amount doesn't.
        spent += abs(_agorot(actual["amount"])) * (-1 if actual["isIncome"] else 1)
    return spent


def suggest(budget, balances, today: date, cushion: int) -> dict:
    """What the page shows. Money in and out is agorot; `amount` is a whole ₪100, never below 0."""
    until = until_date(budget, today)
    try:
        planned, categories = 0, 0
        for envelope, end, category in _categories(budget):
            if (end and end <= today) or category.get("trackingCategoryType") == "saving":
                continue
            categories += 1
            planned += max(0, _agorot(envelope["originalAmount"]) - _spent(envelope.get("actuals") or []))
        # Bought already, so gone from the plan, but charged too late for the forecast.
        cards = max(0, _spent(a for envelope in budget["envelopes"] for a in envelope.get("actuals") or []
                              if a.get("billingDate") and _day(a["billingDate"]) > until))
        accounts = [(str(a.get("accountNickname") or a["bankName"]), _agorot(a["futurePredictedBalance"]))
                    for a in balances["accounts"]]
    except (KeyError, TypeError, ValueError, AttributeError):
        raise RiseUpError(CHANGED) from None
    if not accounts:
        raise RiseUpError(NO_FORECAST)
    if not categories:
        raise RiseUpError(NO_PLAN)
    left = sum(balance for _, balance in accounts) - planned - cards - cushion
    return {"until": until.isoformat(), "accounts": accounts, "planned": planned, "cards": cards, "cushion": cushion,
            "amount": max(0, left) // 10_000 * 10_000}


def _fernet(secret_key: str) -> Fernet:
    key = HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=b"riseup-token").derive(secret_key.encode())
    return Fernet(base64.urlsafe_b64encode(key))


def save(conn: sqlite3.Connection, secret_key: str, token: str, user: str) -> None:
    conn.execute("INSERT OR REPLACE INTO riseup_connection VALUES (1, ?, ?, ?)",
                 (_fernet(secret_key).encrypt(token.encode()), user, db.now()))


def load(conn: sqlite3.Connection, secret_key: str) -> dict | None:
    """None when nothing is connected; RiseUpError when the secret key no longer opens the code."""
    row = conn.execute("SELECT * FROM riseup_connection").fetchone()
    if row is None:
        return None
    try:
        token = _fernet(secret_key).decrypt(row["token_encrypted"]).decode()
    except InvalidToken:
        raise RiseUpError(CONNECT_AGAIN) from None
    return {"token": token, "connected_by": row["connected_by"], "connected_at": row["connected_at"]}


def delete(conn: sqlite3.Connection) -> None:
    conn.execute("DELETE FROM riseup_connection")
