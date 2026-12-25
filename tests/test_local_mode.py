"""FD_LOCAL=1: the phone version, one person and no sign-in."""
import pytest
from fastapi.testclient import TestClient


def make(tmp_path, monkeypatch, local=True):
    monkeypatch.setenv("FD_DB_PATH", str(tmp_path / "local.db"))
    if local:
        monkeypatch.setenv("FD_LOCAL", "1")
    else:
        monkeypatch.delenv("FD_LOCAL", raising=False)
    from app import db, main
    app = main.create_app()
    if local:  # the phone's user starts in Hebrew; these tests read English
        conn = db.connect()
        conn.execute("UPDATE users SET language = 'en'")
        conn.commit()
    return TestClient(app, headers={"Origin": "http://testserver"}, follow_redirects=False)


def users():
    from app import db
    return [tuple(r) for r in db.connect().execute("SELECT id, name FROM users")]


def test_home_works_without_a_cookie(tmp_path, monkeypatch):
    client = make(tmp_path, monkeypatch)
    r = client.get("/", follow_redirects=True)
    assert r.status_code == 200
    assert 'href="/lock"' in r.text and 'id="logout"' not in r.text
    settings = client.get("/settings").text
    assert "/passkeys" not in settings and 'href="/security"' in settings
    assert "/settings/riseup" not in settings


@pytest.mark.parametrize("method,path", [
    ("GET", "/login"), ("GET", "/register"), ("POST", "/auth/login/options"), ("POST", "/auth/register/options"),
    ("POST", "/auth/logout"), ("GET", "/passkeys"), ("POST", "/passkeys/invite"),
    ("GET", "/settings/riseup"), ("POST", "/settings/riseup/connect"),
])
def test_sign_in_pages_are_gone(tmp_path, monkeypatch, method, path):
    assert make(tmp_path, monkeypatch).request(method, path).status_code == 404


def test_the_phones_first_user_starts_in_hebrew(tmp_path, monkeypatch):
    monkeypatch.setenv("FD_DB_PATH", str(tmp_path / "new.db"))
    monkeypatch.setenv("FD_LOCAL", "1")
    from app import db, main
    main.create_app()
    assert db.connect().execute("SELECT language FROM users").fetchone()[0] == "he"


def test_the_phones_first_user_takes_the_language_picked(tmp_path, monkeypatch):
    monkeypatch.setenv("FD_DB_PATH", str(tmp_path / "picked.db"))
    monkeypatch.setenv("FD_LOCAL", "1")
    monkeypatch.setenv("FD_LANGUAGE", "en")
    from app import db, main
    main.create_app()
    assert db.connect().execute("SELECT language FROM users").fetchone()[0] == "en"


def test_second_start_reuses_the_user(tmp_path, monkeypatch):
    make(tmp_path, monkeypatch)
    first = users()
    make(tmp_path, monkeypatch)
    assert len(first) == 1 and users() == first


def test_without_local_mode_sign_in_is_still_required(tmp_path, monkeypatch):
    client = make(tmp_path, monkeypatch, local=False)
    r = client.get("/")
    assert r.status_code == 303 and r.headers["location"] == "/login"
    assert client.get("/login").status_code == 200
    assert client.get("/lock").status_code == 404
    assert '/security' not in client.get("/login").text
    assert users() == []


def test_local_mode_refuses_to_run_on_a_server(tmp_path, monkeypatch):
    monkeypatch.setenv("FD_ORIGIN", "https://money.example.com")
    monkeypatch.setenv("FD_RP_ID", "money.example.com")
    with pytest.raises(RuntimeError, match="FD_LOCAL"):
        make(tmp_path, monkeypatch)


def no_network(*args, **kwargs):
    raise AssertionError("the phone version looked something up")


def test_a_fund_is_added_by_its_balance(tmp_path, monkeypatch):
    client = make(tmp_path, monkeypatch)
    monkeypatch.setattr("app.sources._fetch", no_network)
    found = client.get("/funds/lookup?q=VOO").json()
    assert found == {"found": False, "message": "Prices aren't looked up on the phone. Type the name and today's balance."}
    form = client.get("/accounts/add?g=long_term").text
    assert "data-local" in form and "<label data-units hidden>" in form and "add-several" not in form
    assert client.post("/accounts", data={"bucket": "pension", "symbol": "512", "balance": "5,000"}).status_code == 303
    from app import db, estimates
    conn = db.connect()
    acc = conn.execute("SELECT * FROM accounts").fetchone()
    assert acc["price_source"] == "" and estimates.current_values(conn)[acc["id"]][0] == 500000


def test_setup_asks_for_no_priced_funds(tmp_path, monkeypatch):
    client = make(tmp_path, monkeypatch)
    assert "data-track" not in client.get("/setup?step=accounts").text
    assert 'data-lookup="setup"' not in client.get("/setup?step=funds").text


def test_broker_import_keeps_funds_by_balance(tmp_path, monkeypatch):
    from test_brokers import BUY, make_xlsx, tx_rows
    client = make(tmp_path, monkeypatch)
    monkeypatch.setattr("app.sources._fetch", no_network)
    r = client.post("/accounts/import", data={"broker": "excellence"},
                    files={"transactions": ("t.xlsx", make_xlsx(tx_rows(BUY)))})
    assert r.headers["location"] == "/accounts/import/preview"
    r = client.post("/accounts/import/confirm", data={"take_1159094": "on"})
    assert "unpriced=1" in r.headers["location"]
    from app import db
    acc = db.connect().execute("SELECT * FROM accounts WHERE symbol = '1159094'").fetchone()
    assert acc["shares"] is None and acc["price_source"] == ""
    assert "−100" not in client.get("/accounts/goal/long_term").text
    assert 'value="balance"' in client.get(f"/accounts/{acc['id']}/edit").text


def test_no_page_promises_daily_prices(tmp_path, monkeypatch):
    client = make(tmp_path, monkeypatch)
    client.post("/accounts", data={"bucket": "long_term", "name": "Jar", "balance": "1"})
    for path in ("/", "/accounts/goal/long_term", "/accounts/import"):
        text = client.get(path, follow_redirects=True).text
        assert "daily estimate" not in text and "today&#39;s price" not in text and "closing price" not in text


def test_the_default_origin_refuses_to_start(tmp_path, monkeypatch):
    monkeypatch.delenv("FD_ORIGIN")
    monkeypatch.delenv("FD_RP_ID")
    with pytest.raises(RuntimeError, match="FD_LOCAL"):
        make(tmp_path, monkeypatch)


def test_reimport_moves_a_typed_balance_with_the_cost(tmp_path, monkeypatch):
    from test_brokers import BUY, make_xlsx, tx_rows
    client = make(tmp_path, monkeypatch)
    monkeypatch.setattr("app.sources._fetch", no_network)

    def imported(*rows):
        client.post("/accounts/import", data={"broker": "excellence"},
                    files={"transactions": ("t.xlsx", make_xlsx(tx_rows(*rows)))})
        return client.post("/accounts/import/confirm", data={"take_1159094": "on"}).headers["location"]

    def state():
        from app import db, logic
        conn = db.connect()
        acc = conn.execute("SELECT * FROM accounts").fetchone()
        last = logic.latest_balances(conn).get(acc["id"])
        return acc["id"], last and last["balance"], acc["invested"]

    assert "unpriced=1" in imported(BUY)
    again = imported(BUY)  # still no balance
    assert "unpriced=1" in again and "moved" not in again and state()[1] is None
    acc_id, _, cost = state()
    client.post(f"/accounts/{acc_id}/set", data={"field": "balance", "value": "20,000"})
    assert state()[1] == 2_000_000
    more = BUY[:3] + ["13/10/2026", "13/10/2026"] + BUY[5:]
    after_buy = imported(BUY, more)
    assert "moved=1" in after_buy and "unpriced" not in after_buy
    _, balance, bought = state()
    assert bought > cost and balance - bought == 2_000_000 - cost
    assert "Update them" in client.get(after_buy).text
    assert "moved" not in imported(BUY, more) and state()[1] == balance
    sale = ["X", "1159094", "מ/רצף", "14/10/2026", "14/10/2026"] + BUY[5:]
    assert "moved=1" in imported(BUY, more, sale)
    _, after_sale, left = state()
    assert left < bought and after_sale - left == balance - bought


def test_an_untyped_balance_is_not_a_tax_loss(tmp_path, monkeypatch):
    client = make(tmp_path, monkeypatch)
    client.post("/accounts", data={"bucket": "long_term", "name": "Gain", "balance": "2,000"})
    client.post("/accounts", data={"bucket": "long_term", "name": "Untyped", "balance": "0"})
    from app import db, tax
    conn = db.connect()
    conn.execute("UPDATE accounts SET invested = 100000")
    out = tax.portfolio_tax(conn)
    assert out["total_loss"] == 0 and out["total_gain"] == 100000
    assert [r["account"]["name"] for r in out["unknown_cost"]] == ["Untyped"]
    conn.execute("UPDATE accounts SET invested = 0 WHERE name = 'Untyped'")  # really sold
    assert tax.portfolio_tax(conn)["total_loss"] == 0
