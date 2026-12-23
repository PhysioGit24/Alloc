"""The RiseUp pages. riseup.fetch is replaced: nothing leaves the machine."""
import base64
import json
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

import pytest

from app import alerts, auth, db, i18n, logic, riseup

from conftest import plain

TOKEN = "riseup_pat_Secret-token_123"
FIXTURES = Path(__file__).parent / "fixtures" / "riseup"


class Answers:
    """Stands in for riseup.fetch: set .error or .no_accounts, .calls lists the paths."""
    error, no_accounts, no_plan, late = None, False, False, 0

    def __init__(self):
        self.calls = []

    def __call__(self, token, path, params=None):
        self.calls.append(path)
        if self.error:
            raise riseup.RiseUpError(self.error)
        if "future" in path and self.no_accounts:
            return {"accounts": []}
        name = "balances.json" if "future" in path else "budget.json"
        data = json.loads((FIXTURES / name).read_text(), parse_float=Decimal)
        if "future" not in path and self.no_plan:
            data["envelopes"] = []
        elif "future" not in path and self.late:
            data["envelopes"][-1]["actuals"] = [{"amount": self.late, "isIncome": False, "billingDate": "2027-01-05"}]
        return data


@pytest.fixture
def rise(client, monkeypatch):
    answers = Answers()
    monkeypatch.setattr(riseup, "fetch", answers)
    monkeypatch.setattr(riseup, "today", lambda: date(2026, 12, 23))  # the fixtures' month
    monkeypatch.setattr(auth, "fresh_sign_in", lambda request: True)
    monkeypatch.setattr(auth, "current_passkey", lambda request: 1)
    return answers


def post(client, action, **data):
    """A form post; the token must not come back in the answer, its headers or a cookie."""
    r = client.post(f"/settings/riseup/{action}", data=data, follow_redirects=False)
    cookies = [base64.b64decode(v.split(".")[0] + "===").decode(errors="ignore") for v in client.cookies.values()]
    assert TOKEN not in r.text + str(r.headers) + "".join(cookies)
    return r


def stored(client):
    return client.db.execute("SELECT COUNT(*) FROM riseup_connection").fetchone()[0]


def test_connecting_needs_a_fresh_sign_in_but_disconnecting_does_not(client, rise, monkeypatch):
    post(client, "connect", token=TOKEN)
    monkeypatch.setattr(auth, "fresh_sign_in", lambda request: False)
    page = client.get("/settings/riseup").text
    assert 'action="/passkeys/reauth"' in page and 'name="token"' not in page
    post(client, "disconnect")
    assert stored(client) == 0
    rise.calls.clear()
    assert post(client, "connect", token=TOKEN).headers["location"] == "/settings/riseup"
    assert not rise.calls and stored(client) == 0


def test_a_fresh_session_without_a_passkey_cannot_connect(client, rise, monkeypatch):
    monkeypatch.setattr(auth, "current_passkey", lambda request: None)
    page = client.get("/settings/riseup").text
    assert 'action="/passkeys/reauth"' in page and 'name="token"' not in page
    post(client, "connect", token=TOKEN)
    assert not rise.calls and stored(client) == 0
    monkeypatch.setattr(auth, "current_passkey", lambda request: 1)
    assert 'name="token"' in client.get("/settings/riseup").text
    post(client, "connect", token=TOKEN)
    assert stored(client) == 1


def test_connect_checks_then_saves_and_never_shows_the_token(client, rise):
    assert 'href="/settings/riseup"' in client.get("/settings").text
    assert 'type="password" required maxlength="600" autocomplete="off"' in client.get("/settings/riseup").text
    assert post(client, "connect", token=f"  {TOKEN}\n").headers["location"] == "/settings/riseup"
    assert riseup.load(client.db, "test-secret")["token"] == TOKEN
    page = client.get("/settings/riseup").text
    expires = logic.fmt_date_label((date.fromisoformat(db.now()[:10]) + timedelta(days=30)).isoformat())
    assert "Connected by Alex." in page and expires in page
    for path in ("/settings/riseup", "/settings", "/audit", "/session?step=amount"):
        assert TOKEN not in client.get(path).text, path
    post(client, "disconnect")
    assert stored(client) == 0
    audited = [tuple(r) for r in client.db.execute("SELECT action, detail FROM audit_log WHERE action LIKE 'riseup%'")]
    assert audited == [("riseup_connected", ""), ("riseup_disconnected", "")]


@pytest.mark.parametrize("token", ["", "hello", "riseup_pat_", "riseup_pat_a b", "riseup_pat_" + "a" * 501])
def test_something_else_than_a_code_is_refused_without_a_call(client, rise, token):
    assert "error=" in post(client, "connect", token=token).headers["location"]
    assert not rise.calls and stored(client) == 0


@pytest.mark.parametrize("error", [riseup.HTTP_ERRORS[401], riseup.HTTP_ERRORS[403], riseup.UNREACHABLE, riseup.CHANGED])
def test_a_code_that_does_not_work_is_not_saved(client, rise, error):
    rise.error = error
    where = post(client, "connect", token=TOKEN).headers["location"]
    assert "error=" in where and stored(client) == 0
    assert 'role="alert"' in client.get(where).text


@pytest.mark.parametrize("problem,words", [("no_accounts", "no forecast"), ("no_plan", "no plan")])
def test_a_working_code_with_nothing_to_suggest_still_saves_and_says_so(client, rise, problem, words):
    setattr(rise, problem, True)
    where = post(client, "connect", token=TOKEN).headers["location"]
    assert where.startswith("/settings/riseup?note=") and stored(client) == 1 and words in client.get(where).text
    assert "hello" not in client.get("/settings/riseup?note=hello").text


def test_a_changed_secret_key_asks_to_connect_again(client, rise):
    with db.transaction(client.db):
        riseup.save(client.db, "an old key", TOKEN, "Alex")
    page = client.get("/settings/riseup")
    assert page.status_code == 200 and "Connect again." in page.text and 'action="/settings/riseup/disconnect"' in page.text


def test_the_cushion(client, rise):
    client.db.execute("UPDATE settings SET value = '1500000' WHERE key = 'monthly_expenses'")
    client.db.commit()
    assert "monthly living expenses (₪15,000)" in plain(client.get("/settings/riseup").text)
    post(client, "cushion", cushion="2,500")
    assert db.get_setting(client.db, "riseup_cushion") == "250000"
    assert 'value="2500"' in client.get("/settings/riseup").text
    assert "error=" in post(client, "cushion", cushion="-1").headers["location"]
    assert db.get_setting(client.db, "riseup_cushion") == "250000"
    post(client, "cushion", cushion="0")
    assert 'value="0"' in client.get("/settings/riseup").text
    post(client, "cushion", cushion="")
    assert db.get_setting(client.db, "riseup_cushion") == ""


def test_every_riseup_message_has_hebrew():
    for message in [riseup.CONNECT_AGAIN, riseup.UNREACHABLE, riseup.CHANGED, riseup.NO_FORECAST, riseup.NO_PLAN, *riseup.HTTP_ERRORS.values()]:
        assert message in i18n.HE, message


@pytest.mark.parametrize("day,message", [
    (24, None), (25, "The RiseUp connection expires on 31 Jan 2027."),
    (29, "The RiseUp connection expires on 31 Jan 2027."), (30, "The RiseUp connection has expired."),
])
def test_the_expiry_alert(client, day, message):
    client.db.execute("INSERT INTO riseup_connection VALUES (1, X'00', 'Alex', '2027-01-01T10:00:00+00:00')")
    client.db.commit()
    shown = [a for a in alerts.display(client.db, date(2027, 1, 1) + timedelta(days=day)) if a["key"].startswith("riseup")]
    assert [(a["message"], a["href"]) for a in shown] == ([(message, "/settings/riseup")] if message else [])


def amount_step(client, query="&riseup=1"):
    page = client.get(f"/session/{logic.current_month()}?step=amount{query}")
    assert page.status_code == 200 and TOKEN not in page.text + str(page.headers)
    return plain(page.text)


@pytest.fixture
def connected(client, rise):
    with db.transaction(client.db):
        riseup.save(client.db, "test-secret", TOKEN, "Alex")
        db.set_setting(client.db, "riseup_cushion", "500000")
    return rise


def test_not_connected_shows_no_link_and_makes_no_call(client, rise):
    assert "RiseUp" not in amount_step(client)
    assert not rise.calls


def test_only_the_tap_calls_riseup_and_nothing_is_saved(client, connected):
    page = amount_step(client, "")
    assert "Suggest from RiseUp" in page and not connected.calls
    client.get(f"/session/{logic.current_month()}?step=split&riseup=1")
    assert not connected.calls
    page = amount_step(client)
    assert len(connected.calls) == 2
    for text in ("<bdi>Joint</bdi> on", "<bdi>Bank B</bdi> on", "₪12,346", "−₪1,000", "Everyday spending still planned",
                 "Safety cushion", "−₪5,000", "Suggested amount", "may be known", "left out"):
        assert text in page, text
    suggested = riseup.suggest(*riseup.read(TOKEN, riseup.today()), riseup.today(), 500_000)["amount"]
    assert f'value="{logic.fmt_money_input(suggested)}"' in page
    assert not client.db.execute("SELECT 1 FROM sessions WHERE savings_amount != 0").fetchone()


def test_nothing_left_and_no_cushion_are_said(client, connected):
    with db.transaction(client.db):
        db.set_setting(client.db, "riseup_cushion", "100000000")
    page = amount_step(client)
    assert "nothing to put aside" in page and 'value="0"' in page and "No safety cushion" not in page
    with db.transaction(client.db):
        db.set_setting(client.db, "riseup_cushion", "0")
    assert "No safety cushion is set." in amount_step(client)


def test_riseup_down_still_gives_a_working_step(client, connected):
    plain_page = amount_step(client, "")
    connected.error = riseup.UNREACHABLE
    page = amount_step(client)
    assert "be reached right now" in page and "Suggest from RiseUp" in page and "Suggested amount" not in page
    box = lambda html: html[html.index('id="savings_amount"'):].split(">")[0]
    assert box(page) == box(plain_page)


def test_an_approved_month_never_calls(client, connected):
    month = logic.current_month()
    client.post(f"/session/{month}/plan", data={"savings_amount": "1,000", "next": "buy"})
    client.approve(month)
    client.switch("Partner")
    client.approve(month)
    assert client.db.execute("SELECT status FROM sessions").fetchone()[0] == "approved"
    assert "Suggest from RiseUp" not in amount_step(client)
    assert not connected.calls


def test_the_connected_pages_have_no_english_left_in_hebrew(client, connected):
    from test_i18n import _english_left
    client.users["Alex"]["language"] = "he"
    allowed = {"Alex", "Joint", "Bank B", "Bank", "Family Finance", "RiseUp", "balances:read", "budget:read", "IRA"}
    for path in (f"/session/{logic.current_month()}?step=amount&riseup=1", "/settings/riseup",
                 "/settings/riseup?note=forecast", "/settings/riseup?note=plan", "/"):
        page = client.get(path)
        assert page.status_code == 200 and not _english_left(page.text, allowed), (path, _english_left(page.text, allowed))


def test_late_card_purchases_have_their_own_line(client, connected):
    assert "Card purchases billed after" not in amount_step(client)
    connected.late = 1234
    page = amount_step(client)
    assert "Card purchases billed after 31 Dec 2026" in page and "−₪1,234" in page
    client.users["Alex"]["language"] = "he"
    assert "Card purchases" not in amount_step(client)


@pytest.mark.parametrize("month", ["2020-01", (date.today().replace(day=1) - timedelta(days=1)).strftime("%Y-%m")])
def test_only_the_current_month_is_offered_a_suggestion(client, connected, month):
    page = client.get(f"/session/{month}?step=amount&riseup=1")
    assert page.status_code == 200 and "RiseUp" not in page.text and not connected.calls
