"""The 4 goal tiles (Emergency/Short-term/Long-term/IRA), shares x live price
valuation, and gain/loss against money invested."""
from app import estimates, logic, portfolio as pm


def add_account(conn, name, bucket, **kw):
    cols = {"name": name, "bucket": bucket, **kw}
    conn.execute(f"INSERT INTO accounts ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})", list(cols.values()))
    conn.commit()
    return conn.execute("SELECT id FROM accounts WHERE name = ?", (name,)).fetchone()["id"]


def enter(conn, acc, balance, on):
    s = logic.get_or_create_session(conn, on[:7])
    logic.save_balances(conn, s, {acc: balance}, "A", on_date=on)


# ---- group_of / portfolio_of -------------------------------------------------

def test_group_of_covers_all_six_buckets(conn):
    cases = [
        ("emergency", "", "emergency"), ("short_term", "", "short_term"),
        ("long_term", "", "long_term"), ("long_term", "ira", "ira"),
        ("hishtalmut", "", None), ("pension", "", None),
        ("short_term", "none", None),
    ]
    for bucket, portfolio, expected in cases:
        acc_id = add_account(conn, f"x-{bucket}-{portfolio}", bucket, portfolio=portfolio)
        row = conn.execute("SELECT * FROM accounts WHERE id = ?", (acc_id,)).fetchone()
        assert pm.group_of(row) == expected, (bucket, portfolio)


def test_portfolio_of_still_excludes_emergency(conn):
    acc_id = add_account(conn, "Emergency cash", "emergency")
    row = conn.execute("SELECT * FROM accounts WHERE id = ?", (acc_id,)).fetchone()
    assert pm.portfolio_of(row) is None
    assert pm.group_of(row) == "emergency"


def test_group_funds_matches_funds_for_calculator_keys(conn):
    add_account(conn, "LT Fund", "long_term", target_pct=100)
    add_account(conn, "ST Fund", "short_term", target_pct=100)
    add_account(conn, "IRA Fund", "long_term", portfolio="ira", target_pct=100)
    for key in ("long_term", "short_term", "ira"):
        a = {f.account_id for f in pm.funds(conn, key)}
        b = {f.account_id for f in pm.group_funds(conn, key)}
        assert a == b


# ---- shares x live price -------------------------------------------------------

def test_shares_valuation_uses_market_price(conn):
    acc = add_account(conn, "ETF", "long_term", price_source="yahoo", symbol="X", currency="ILS", shares=100.0)
    enter(conn, acc, 1, "2026-10-01")  # any prior balance; shares valuation ignores it
    conn.execute("INSERT INTO market_data VALUES ('yahoo', 'X', '2026-10-17', 'price', 50.0, 'ILS', 'x')")
    est = estimates.all_estimates(conn)[acc]
    assert est.value == 100 * 50 * 100  # shares * price(ILS) * agorot-per-shekel
    assert "units" in est.basis


def test_holding_with_yahoo_price_source_is_unaffected_by_shares_column(conn):
    """holdings has no `shares` column; estimate() must not raise for one."""
    acc = add_account(conn, "Brokerage", "long_term")
    conn.execute(
        "INSERT INTO holdings (account_id, name, price_source, symbol, currency) VALUES (?, 'Fund', 'yahoo', 'Y', 'ILS')",
        (acc,),
    )
    conn.commit()
    hold = conn.execute("SELECT * FROM holdings WHERE account_id = ?", (acc,)).fetchone()
    s = logic.get_or_create_session(conn, "2026-10")
    logic.save_balances(conn, s, {hold["id"]: 100_00}, "A", on_date="2026-10-01", holdings=True)
    conn.executemany(
        "INSERT INTO market_data VALUES ('yahoo', 'Y', ?, 'price', ?, 'ILS', 'x')",
        [("2026-10-01", 10.0), ("2026-10-17", 11.0)],
    )
    est = estimates.holding_estimates(conn)[hold["id"]]
    assert est.value == round(100_00 * 1.1)  # the existing ratio-based path, not shares


# ---- gain/loss ------------------------------------------------------------------

def test_gain_loss():
    assert estimates.gain_loss(120_00, 100_00) == {"gain": 20_00, "pct": 20.0}
    assert estimates.gain_loss(80_00, 100_00) == {"gain": -20_00, "pct": -20.0}
    assert estimates.gain_loss(100_00, None) is None
    assert estimates.gain_loss(None, 100_00) is None
    assert estimates.gain_loss(0, 100_00) == {"gain": -100_00, "pct": -100.0}


# ---- routes ---------------------------------------------------------------------

def test_shares_requires_a_ticker(client):
    r = client.post("/accounts", data={"name": "No ticker", "bucket": "long_term", "shares": "10"})
    assert r.status_code == 400


def test_adding_shares_seeds_a_snapshot_and_leaves_update_balances(client):
    db_ = client.db
    db_.execute("INSERT INTO market_data VALUES ('yahoo', 'ETF1', '2026-10-17', 'price', 20.0, 'ILS', 'x')")
    db_.commit()
    client.post("/accounts", data={
        "name": "ETF Fund", "bucket": "long_term", "price_source": "yahoo", "symbol": "ETF1",
        "currency": "ILS", "shares": "50",
    })
    acc = db_.execute("SELECT * FROM accounts WHERE name = 'ETF Fund'").fetchone()
    snap = logic.latest_balances(client.db)[acc["id"]]
    assert snap["balance"] == 50 * 20 * 100
    page = client.get("/accounts?view=broker").text
    assert "Update balances" not in page


def test_selling_to_zero_shares_seeds_a_zero_snapshot(client):
    db_ = client.db
    db_.execute("INSERT INTO market_data VALUES ('yahoo', 'ETF2', '2026-10-17', 'price', 20.0, 'ILS', 'x')")
    db_.commit()
    client.post("/accounts", data={
        "name": "Sold Fund", "bucket": "long_term", "price_source": "yahoo", "symbol": "ETF2",
        "currency": "ILS", "shares": "10",
    })
    acc = db_.execute("SELECT * FROM accounts WHERE name = 'Sold Fund'").fetchone()
    client.post("/accounts", data={
        "id": acc["id"], "name": "Sold Fund", "bucket": "long_term", "price_source": "yahoo", "symbol": "ETF2",
        "currency": "ILS", "shares": "0",
    })
    assert logic.latest_balances(client.db)[acc["id"]]["balance"] == 0


def test_shares_tracked_fund_has_no_stale_balance_alert(conn):
    from datetime import date
    from app import alerts
    acc = add_account(conn, "ETF", "long_term", price_source="yahoo", symbol="Z", currency="ILS", shares=10.0)
    enter(conn, acc, 100_00, "2026-01-01")  # long ago; would normally trip the 45-day check
    found = alerts.evaluate(conn, date(2026, 10, 17))
    assert f"balance:{acc}" not in found


def test_accounts_goal_page_for_each_key_and_404_for_unknown(client):
    for key in pm.GROUPS:
        assert client.get(f"/accounts/goal/{key}").status_code == 200
    assert client.get("/accounts/goal/hishtalmut").status_code == 404


def test_accounts_goal_page_shows_only_its_group(client):
    db_ = client.db
    db_.execute("INSERT INTO accounts (name, bucket) VALUES ('Emergency cash', 'emergency')")
    db_.execute("INSERT INTO accounts (name, bucket, target_pct) VALUES ('LT Fund', 'long_term', 100)")
    db_.commit()
    page = client.get("/accounts/goal/emergency").text
    assert "Emergency cash" in page and "LT Fund" not in page


def test_accounts_view_toggle_defaults_to_goal(client):
    page = client.get("/accounts").text
    assert 'href="/accounts?view=goal" aria-current="true"' in page
    page = client.get("/accounts?view=broker").text
    assert 'href="/accounts?view=broker" aria-current="true"' in page


def test_return_to_redirects_and_falls_back_safely(client):
    r = client.post(
        "/accounts", data={"name": "X", "bucket": "short_term", "return_to": "/accounts/goal/short_term"},
        follow_redirects=False,
    )
    assert r.status_code == 303 and r.headers["location"] == "/accounts/goal/short_term"
    r = client.post(
        "/accounts", data={"name": "Y", "bucket": "short_term", "return_to": "https://evil.example/"},
        follow_redirects=False,
    )
    assert r.status_code == 303 and r.headers["location"] == "/accounts"
    r = client.post(
        "/accounts", data={"name": "Z", "bucket": "short_term", "return_to": "/accounts/broker/Example"},
        follow_redirects=False,
    )
    assert r.status_code == 303 and r.headers["location"] == "/accounts/broker/Example"
    r = client.post(
        "/accounts", data={"name": "W", "bucket": "pension", "return_to": "/retirement"},
        follow_redirects=False,
    )
    assert r.status_code == 303 and r.headers["location"] == "/retirement"


# ---- broker view -----------------------------------------------------------------

def test_broker_accounts_and_funds_filter_by_institution(conn):
    a = add_account(conn, "Fund A", "long_term", institution="Example", target_pct=100)
    enter(conn, a, 100_00, "2026-10-01")
    b = add_account(conn, "Fund B", "short_term", institution="Psagot")
    enter(conn, b, 50_00, "2026-10-01")
    c = add_account(conn, "No broker", "long_term")  # blank institution -> "Other"
    enter(conn, c, 10_00, "2026-10-01")
    pension = add_account(conn, "Pension", "pension", institution="Example")  # excluded either way

    example = {a["id"] for a in pm.broker_accounts(conn, "Example")}
    assert example == {a}
    assert {f.real_id for f in pm.broker_funds(conn, "Example")} == {a}
    assert {a["id"] for a in pm.broker_accounts(conn, "Other")} == {c}
    assert pension not in example


def test_accounts_broker_page_shows_only_its_broker(client):
    client.post("/accounts", data={"name": "Example fund", "bucket": "long_term", "institution": "Example"})
    client.post("/accounts", data={"name": "Psagot fund", "bucket": "short_term", "institution": "Psagot"})
    page = client.get("/accounts/broker/Example").text
    assert "Example fund" in page and "Psagot fund" not in page
    page = client.get("/accounts/broker/Psagot").text
    assert "Psagot fund" in page and "Example fund" not in page


def test_editing_an_existing_fund_can_change_its_bucket(client):
    client.post("/accounts", data={"name": "Movable", "bucket": "short_term"})
    acc = client.db.execute("SELECT * FROM accounts WHERE name = 'Movable'").fetchone()
    assert pm.group_of(acc) == "short_term"
    client.post("/accounts", data={"id": acc["id"], "name": "Movable", "bucket": "long_term"})
    acc = client.db.execute("SELECT * FROM accounts WHERE name = 'Movable'").fetchone()
    assert pm.group_of(acc) == "long_term"  # unlocked edit form let this through


def test_accounts_page_no_longer_lists_funds_flat(client):
    client.post("/accounts", data={"name": "Solo fund", "bucket": "long_term"})
    page = client.get("/accounts").text
    assert "Funds in this account" not in page
    assert "Add an account" not in page
    assert "Update balances" not in page
    assert "<summary><strong>Solo fund</strong>" not in page


# ---- today: the overview's map and holdings list -------------------------------

def test_today_has_share_goal_and_price_move(conn):
    a = add_account(conn, "Brokerage", "long_term")
    for name, sym, target in (("S&P 500 fund", "1183441", 60), ("Gold", "SGOL", 40)):
        conn.execute("INSERT INTO holdings (account_id, name, price_source, symbol, currency, target_pct) "
                     "VALUES (?, ?, 'yahoo', ?, 'ILS', ?)", (a, name, sym, target))
    conn.commit()
    ids = [r["id"] for r in conn.execute("SELECT id FROM holdings ORDER BY id")]
    s = logic.get_or_create_session(conn, "2026-10")
    logic.save_balances(conn, s, {ids[0]: 750_00, ids[1]: 250_00}, "A", on_date="2026-10-01", holdings=True)
    conn.executemany("INSERT INTO market_data VALUES ('yahoo', ?, ?, 'price', ?, 'ILS', 'x')",
                     [("1183441", "2026-10-01", 10.0), ("SGOL", "2026-10-01", 10.0),
                      ("SGOL", "2026-10-02", 10.0), ("SGOL", "2026-10-03", 9.8)])
    rows = {r["label"]: r for r in pm.today(conn)}
    sp, gold = rows["S&P 500 fund"], rows["SGOL"]  # a fund number reads worse than the name; a ticker better
    assert sp["group"] == gold["group"] == "long_term"
    assert round(sp["share"]) == 75 and sp["goal"] == 60
    assert sp["change_pct"] is None and sp["tone"] == "flat" and sp["spark"] == ""  # one price, no move yet
    assert abs(gold["change_pct"] - (-2.0)) < 1e-9 and gold["tone"] == "down2"
    assert gold["change"] == round(gold["value"] * -2.0 / 98.0)  # today's ₪ move from today's value
    assert gold["spark"]
