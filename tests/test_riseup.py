import json
import threading
import time
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from app import db, riseup

TODAY = date(2026, 12, 23)
FIXTURES = Path(__file__).parent / "fixtures" / "riseup"


def load(name):
    return json.loads((FIXTURES / name).read_text(), parse_float=Decimal)


@pytest.fixture
def server(monkeypatch):
    """A local stand-in for RiseUp: set .status, .body, .drip; .seen lists the requests."""
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            state.seen.append((self.path, self.headers["Authorization"]))
            self.send_response(state.status)
            if state.status == 302:
                self.send_header("Location", "/elsewhere")
            self.send_header("Content-Length", str(len(state.body)))
            self.end_headers()
            try:
                if not state.drip:
                    self.wfile.write(state.body)
                for i in range(len(state.body) if state.drip else 0):
                    self.wfile.write(state.body[i:i + 1])
                    time.sleep(0.05)
            except OSError:
                pass  # the client gave up

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    httpd.daemon_threads = True
    threading.Thread(target=httpd.serve_forever, args=(0.01,), daemon=True).start()
    state = httpd
    state.status, state.body, state.drip, state.seen = 200, b'{"a": 1.5}', False, []
    monkeypatch.setenv("no_proxy", "127.0.0.1")
    monkeypatch.setattr(riseup, "BASE", f"http://127.0.0.1:{httpd.server_port}")
    yield state
    httpd.shutdown()
    httpd.server_close()


def failure(token="riseup_pat_secret"):
    with pytest.raises(riseup.RiseUpError) as caught:
        riseup.fetch(token, "/x")
    assert token not in str(caught.value)
    assert caught.value.__context__ is None and caught.value.__cause__ is None
    return str(caught.value)


def test_fetch_sends_the_token_and_reads_fractions_as_decimal(server):
    assert riseup.fetch("tok", "/x", {"d": "2026-12-31"}) == {"a": Decimal("1.5")}
    assert server.seen == [("/x?d=2026-12-31", "Bearer tok")]


@pytest.mark.parametrize("status,words", [(401, "Connect again"), (403, "budget:read"), (429, "minute"),
                                          (500, "can't be reached"), (503, "can't be reached")])
def test_http_errors_have_plain_messages(server, status, words):
    server.status, server.body = status, b"a body that must not be shown"
    message = failure()
    assert words in message and "body" not in message


def test_a_redirect_is_not_followed(server):
    server.status = 302
    assert failure() == riseup.UNREACHABLE
    assert len(server.seen) == 1


@pytest.mark.parametrize("body", [b"<html>", b'{"a": NaN}', b'{"a": Infinity}',
                                  b'"' + b"x" * riseup.MAX_BYTES + b'"'])
def test_unusable_answers(server, body):
    server.body = body
    assert failure() == riseup.UNREACHABLE


def test_a_dripping_answer_is_cut_off(server, monkeypatch):
    monkeypatch.setattr(riseup, "TIMEOUT", 0.3)
    server.body, server.drip = b'"' + b"x" * 200 + b'"', True
    start = time.monotonic()
    assert failure() == riseup.UNREACHABLE
    assert time.monotonic() - start < 2


def test_a_token_that_breaks_the_header_is_not_repeated(server):
    assert failure("bad\ntoken") == riseup.UNREACHABLE


def test_suggestion():
    out = riseup.suggest(load("budget.json"), load("balances.json"), TODAY, 500_000)
    # still planned: this week 1200.50 - (300.25 - 100), overspent Fun 0, untouched Car 300
    assert out == {"until": "2026-12-31", "accounts": [("Joint", 1_234_567), ("Bank B", -100_000)],
                   "planned": 100_025 + 30_000, "cards": 0, "cushion": 500_000, "amount": 500_000}


def test_a_negative_result_is_zero():
    assert riseup.suggest(load("budget.json"), load("balances.json"), TODAY, 10**9)["amount"] == 0


@pytest.mark.parametrize("today,ends,until", [
    (date(2026, 12, 23), [], date(2026, 12, 31)),
    (date(2027, 1, 31), [], date(2027, 1, 31)),
    (date(2026, 12, 23), ["2027-01-10"], date(2027, 1, 9)),
    (date(2026, 12, 23), ["2026-12-01"], date(2026, 12, 23)),
])
def test_until(today, ends, until):
    budget = {"envelopes": [{"type": "trackingCategory", "details": {"trackingCategory": {}, "endDate": end}}
                            for end in ends]}
    assert riseup.until_date(budget, today) == until


@pytest.mark.parametrize("change", [
    lambda b, a: b.pop("envelopes"),
    lambda b, a: b["envelopes"][3].pop("originalAmount"),
    lambda b, a: b["envelopes"][3].update(originalAmount=True),
    lambda b, a: b["envelopes"][3].update(originalAmount=Decimal("1e999999")),
    lambda b, a: b["envelopes"][3].update(details=None),
    lambda b, a: b["envelopes"][1]["actuals"][0].pop("amount"),
    lambda b, a: b["envelopes"][1]["actuals"][0].pop("isIncome"),
    lambda b, a: a.pop("accounts"),
    lambda b, a: a["accounts"][0].update(futurePredictedBalance="12"),
])
def test_missing_or_odd_fields_give_no_suggestion(change):
    budget, balances = load("budget.json"), load("balances.json")
    change(budget, balances)
    with pytest.raises(riseup.RiseUpError, match="has changed"):
        riseup.suggest(budget, balances, TODAY, 0)


def test_no_accounts():
    with pytest.raises(riseup.RiseUpError, match="no forecast"):
        riseup.suggest(load("budget.json"), {"accounts": []}, TODAY, 0)


def test_read_asks_for_the_budget_then_the_balances_until_its_end(monkeypatch):
    calls = []

    def fake(token, path, params=None):
        calls.append((path, params))
        return load("budget.json" if "budget" in path else "balances.json")

    monkeypatch.setattr(riseup, "fetch", fake)
    riseup.read("tok", TODAY)
    assert calls == [("/api/external/budget/current", None),
                     ("/api/external/future-balances", {"futureDateForPrediction": "2026-12-31"})]


def test_the_token_is_stored_encrypted(conn):
    assert riseup.load(conn, "key") is None
    for token in ("riseup_pat_first", "riseup_pat_second"):
        with db.transaction(conn):
            riseup.save(conn, "key", token, "Alex")
    saved = riseup.load(conn, "key")
    assert (saved["token"], saved["connected_by"]) == ("riseup_pat_second", "Alex") and saved["connected_at"]
    assert conn.execute("SELECT COUNT(*) FROM riseup_connection").fetchone()[0] == 1
    files = b"".join(f.read_bytes() for f in Path(db.db_path()).parent.glob("t.db*"))
    assert b"riseup_pat" not in files
    db.init(conn)  # a restart keeps it
    with pytest.raises(riseup.RiseUpError, match="Connect again"):
        riseup.load(conn, "another key")
    with db.transaction(conn):
        riseup.delete(conn)
    assert riseup.load(conn, "key") is None


def category(end, actuals=(), **extra):
    return {"type": "trackingCategory", "originalAmount": 100, "actuals": list(actuals),
            "details": {"trackingCategory": extra, "endDate": end}}


@pytest.mark.parametrize("end,day", [
    ("2027-01-01", date(2027, 1, 1)), ("2026-12-31T22:00:00.000Z", date(2027, 1, 1)),  # month end
    ("2026-12-27", date(2026, 12, 27)), ("2026-12-26T22:00:00Z", date(2026, 12, 27)),  # week end
    ("2026-12-27T00:00:00+02:00", date(2026, 12, 27)), ("2026-12-27T00:00:00", date(2026, 12, 27)),
])
def test_end_dates_are_days_in_israel(end, day):
    assert riseup.until_date({"envelopes": [category(end)]}, TODAY) == day - timedelta(days=1)


def test_today_is_israels(monkeypatch):
    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 12, 31, 23, 0, tzinfo=timezone.utc).astimezone(tz)

    monkeypatch.setattr(riseup, "datetime", Clock)
    assert riseup.today() == date(2027, 1, 1)


@pytest.mark.parametrize("envelopes", [
    [], [category("2026-12-20")], [category("2027-01-01", trackingCategoryType="saving")],
    [{"type": "fixed", "originalAmount": 5}],
])
def test_no_current_plan_gives_no_suggestion(envelopes):
    with pytest.raises(riseup.RiseUpError, match="no plan"):
        riseup.suggest({"envelopes": envelopes}, load("balances.json"), TODAY, 0)


def test_the_last_week_of_a_month_still_has_a_plan():
    budget = {"envelopes": [category("2026-12-20"), category("2026-12-27"), category("2027-01-01")]}
    assert riseup.suggest(budget, load("balances.json"), date(2026, 12, 29), 0)["planned"] == 10_000


def test_card_purchases_billed_later_are_subtracted():
    def bought(amount, billed=None, **extra):
        return {"amount": amount, "isIncome": False, "billingDate": billed, **extra}

    late = [bought(300, "2027-01-02"), bought(-50, "2026-12-31T22:00:00Z"), bought(20, "2027-01-10", isIncome=True),
            bought(1000, "2027-01-02", isExcluded=True), bought(7, "2026-12-31"), bought(8)]
    budget = {"envelopes": [category("2027-01-01"), {"type": "variable", "originalAmount": None, "actuals": late}]}
    out = riseup.suggest(budget, load("balances.json"), TODAY, 0)
    assert out["cards"] == 33_000 and out["amount"] == (1_234_567 - 100_000 - 10_000 - 33_000) // 10_000 * 10_000
    budget["envelopes"][1]["actuals"] = [bought(20, "2027-01-02", isIncome=True)]
    assert riseup.suggest(budget, load("balances.json"), TODAY, 0)["cards"] == 0
