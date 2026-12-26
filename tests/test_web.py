from datetime import date
def test_requires_sign_in(tmp_path, monkeypatch):
    monkeypatch.setenv("FD_DB_PATH", str(tmp_path / "x.db"))
    from fastapi.testclient import TestClient
    from app import main
    tc = TestClient(main.create_app(), follow_redirects=False)
    for path in ["/", "/session", "/log", "/accounts", "/audit"]:
        r = tc.get(path)
        assert r.status_code == 303 and r.headers["location"] == "/login", path
    assert tc.get("/login").status_code == 200


def test_security_headers_and_origin_check(client):
    r = client.get("/login")
    assert "default-src 'self'" in r.headers["content-security-policy"]
    assert r.headers["x-frame-options"] == "DENY"
    r = client.post("/settings", data={"monthly_expenses": "1"}, headers={"Origin": "https://evil.example"})
    assert r.status_code == 403


def test_full_monthly_session(client):
    client.post("/settings", data={"monthly_expenses": "12000", "emergency_months_min": "3", "emergency_months_max": "4"})
    client.post("/accounts", data={"name": "Emergency savings", "bucket": "emergency"})
    client.post("/accounts", data={"name": "Example S&P 500", "bucket": "hishtalmut", "track": "S&P 500"})
    r = client.get("/retirement")
    assert r.status_code == 200 and "Example S&amp;P 500" in r.text

    # Balances are updated from the Accounts page, not inside the monthly session.
    client.post(f"/session/{date.today():%Y-%m}/balances", data={"acc_1": "30,000", "acc_2": "150000"})
    r = client.get("/session/2026-10?step=amount")
    assert "below your 3-month minimum" in r.text

    # Blank long-term field: the remainder goes to long-term savings by default.
    r = client.post("/session/2026-10/plan", data={"savings_amount": "8000", "alloc_short_term": "6000", "alloc_long_term": "", "notes": "Top up short-term"}, follow_redirects=False)
    assert r.status_code == 303 and "error" not in r.headers["location"]

    client.post("/session/2026-10/approve")
    client.switch("Partner")
    client.post("/session/2026-10/approve")
    r = client.get("/session/2026-10")
    assert "This month is locked" in r.text
    assert "Move to Short-term savings" in r.text and "₪6,000" in r.text
    assert "Invest in Long-term savings" in r.text and "₪2,000" in r.text

    r = client.post("/session/2026-10/plan", data={"savings_amount": "1"})
    assert r.status_code == 409

    log = client.get("/log").text
    assert "Top up short-term" in log and "Alex and Partner" in log

    overview = client.get("/").text
    assert "₪180,000" in overview  # net worth: 30k emergency + 150k hishtalmut, no pension accounts


def test_invite_flow(conn):
    from app import auth
    code = auth.create_invite(conn, "Alex")
    assert auth._valid_invite(conn, code)
    assert auth._valid_invite(conn, "wrong") is None
    auth.create_invite(conn, "Partner")
    conn.execute("INSERT INTO users (name, created_at) VALUES ('Alex','x'), ('Partner','x')")
    import pytest
    with pytest.raises(ValueError):
        auth.create_invite(conn, "Third")
    assert auth.create_invite(conn, "Alex")  # backup passkey for an existing person is allowed


def test_the_app_can_have_another_name(client, monkeypatch, tmp_path):
    assert client.get("/manifest.json").json()["name"] == "Family Finance"
    monkeypatch.setenv("FD_APP_NAME", "Our <Savings>")
    from fastapi.testclient import TestClient
    from app import main
    other = TestClient(main.create_app())
    assert other.get("/manifest.json").json()["name"] == "Our <Savings>"
    assert "Our &lt;Savings&gt;" in other.get("/login").text and "Family Finance" not in other.get("/login").text


def test_overview_has_todays_map_and_holdings_with_goal_bars(client):
    db = client.db
    db.execute("INSERT INTO accounts (name, bucket, price_source, symbol, currency, target_pct) "
               "VALUES ('Gold', 'long_term', 'yahoo', 'SGOL', 'ILS', 25)")
    db.execute("INSERT INTO accounts (name, bucket) VALUES ('Cash', 'emergency')")
    db.executemany("INSERT INTO market_data VALUES ('yahoo', 'SGOL', ?, 'price', ?, 'ILS', 'x')",
                   [("2026-10-01", 10.0), (date.today().isoformat(), 10.5)])
    db.commit()
    client.post(f"/session/{date.today():%Y-%m}/balances", data={"acc_1": "1000", "acc_2": "3000"})
    page = client.get("/").text
    assert "Today’s map" in page and 'class="treemap' in page
    assert "SGOL" in page and "goal 25%" in page and "tick" in page
    assert 'class="spark up"' in page
    only = client.get("/?h=emergency").text
    assert "Cash" in only.split('id="holdings"')[1] and "SGOL" not in only.split('id="holdings"')[1]
