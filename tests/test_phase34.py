from datetime import date

import pytest

from app import alerts, db, estimates, jobs, logic, projection, sources
from conftest import row_id


def add(conn, name, bucket, **kw):
    cols = {"name": name, "bucket": bucket, **kw}
    conn.execute(f"INSERT INTO accounts ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})", list(cols.values()))
    conn.commit()
    return conn.execute("SELECT id FROM accounts WHERE name = ?", (name,)).fetchone()["id"]


def enter(conn, month, balances, on):
    s = logic.get_or_create_session(conn, month)
    logic.save_balances(conn, s, balances, "A", on_date=on)


# ---- parsing the public sources (formats as documented by each publisher) ----

def test_parse_boi():
    rows = sources.parse_boi({"exchangeRates": [
        {"key": "USD", "currentExchangeRate": 3.7, "unit": 1, "lastUpdate": "2026-10-16T12:00:00"},
        {"key": "JPY", "currentExchangeRate": 2.5, "unit": 100, "lastUpdate": "2026-10-16T12:00:00"},
    ]})
    assert rows == [("2026-10-16", "USD", 3.7), ("2026-10-16", "JPY", 0.025)]
    with pytest.raises(sources.SourceError):
        sources.parse_boi({})


def test_parse_yahoo():
    data = {"chart": {"result": [{"meta": {"currency": "USD"}, "timestamp": [1791800000, 1791886400],
            "indicators": {"quote": [{"close": [600.0, None]}]}}]}}
    currency, rows = sources.parse_yahoo(data)
    assert currency == "USD" and len(rows) == 1 and rows[0][1] == 600.0


def test_parse_twelvedata():
    data = {"meta": {"currency": "USD"}, "status": "ok", "values": [
        {"datetime": "2026-10-16", "close": "701.61"}, {"datetime": "2010-10-01", "close": "108.30"},
    ]}
    currency, rows = sources.parse_twelvedata(data)
    assert currency == "USD" and rows == [("2010-10-01", 108.30), ("2026-10-16", 701.61)]
    with pytest.raises(sources.SourceError):
        sources.parse_twelvedata({"status": "error", "message": "bad symbol"})


def test_parse_maya_security():
    data = {"Items": [
        {"TradeDate": "16/10/2026", "CloseRate": 4823.0},
        {"TradeDate": "15/10/2026", "CloseRate": 4812.0},
    ], "TotalRec": 2}
    rows = sources.parse_maya_security(data)
    assert rows == [("2026-10-15", 48.12), ("2026-10-16", 48.23)]
    with pytest.raises(sources.SourceError):
        sources.parse_maya_security({"Items": []})


def test_parse_maya_fund():
    data = [
        {"fundId": "05117700", "tradeDate": "2026-10-15T00:00:00", "purchasePrice": 120.86, "sellPrice": 120.86},
        {"fundId": "05117700", "tradeDate": "2026-10-14T00:00:00", "purchasePrice": 120.85, "sellPrice": 120.85},
    ]
    rows = sources.parse_maya_fund(data)
    assert rows == [("2026-10-14", 120.85), ("2026-10-15", 120.86)]
    with pytest.raises(sources.SourceError):
        sources.parse_maya_fund([])


def test_fetch_maya_name_tries_the_security_then_the_fund(monkeypatch):
    replies = {"securitydata": None, "mutual": {"longName": "איילון (00) כספית", "name": "איילון כספית"}}
    monkeypatch.setattr(sources, "_get_json", lambda url, *a: next(v for k, v in replies.items() if k in url))
    assert sources.fetch_maya_name("5117700") == "איילון (00) כספית"  # TASE answers null for an unknown security
    replies["securitydata"] = {"Name": "ISH.FRF MSCIEUR"}
    assert sources.fetch_maya_name("1159094") == "ISH.FRF MSCIEUR"
    replies.update(securitydata={}, mutual={})
    assert sources.fetch_maya_name("1") is None


def test_parse_fund_returns():
    data = {"result": {"records": [
        {"FUND_ID": 1234, "REPORT_PERIOD": 202609, "MONTHLY_YIELD": "1.5"},
        {"fund_id": 1234, "report_period": "202608", "monthly_yield": -0.5},
    ]}}
    assert sources.parse_fund_returns(data) == [("2026-08", -0.5), ("2026-09", 1.5)]


# ---- estimates ----------------------------------------------------------------

def test_fund_estimate_compounds_months_after_entry(conn):
    acc = add(conn, "Hishtalmut", "hishtalmut", price_source="gemelnet", symbol="1234")
    enter(conn, "2026-08", {acc: 100_000_00}, "2026-08-31")
    conn.executemany("INSERT INTO market_data VALUES ('gemelnet', '1234', ?, 'monthly_return', ?, '', 'x')",
                     [("2026-08", 5.0), ("2026-09", 2.0), ("2026-10", -1.0)])
    e = estimates.all_estimates(conn)[acc]
    assert e.value == round(100_000_00 * 1.02 * 0.99)
    assert e.as_of == "2026-10"


def test_ticker_estimate_uses_price_and_dollar_rate(conn):
    acc = add(conn, "ETF", "long_term", price_source="yahoo", symbol="SPY", currency="USD")
    enter(conn, "2026-09", {acc: 37_000_00}, "2026-09-30")
    conn.executemany("INSERT INTO market_data VALUES ('yahoo', 'SPY', ?, 'price', ?, 'USD', 'x')",
                     [("2026-09-30", 100.0), ("2026-10-16", 110.0)])
    conn.executemany("INSERT INTO fx VALUES (?, 'USD', ?)", [("2026-09-30", 3.70), ("2026-10-16", 3.60)])
    e = estimates.all_estimates(conn)[acc]
    assert e.value == round(37_000_00 * (110 * 3.60) / (100 * 3.70))
    vals = estimates.current_values(conn)
    assert vals[acc] == (e.value, True)


def test_entering_a_balance_resets_the_estimate(conn):
    acc = add(conn, "Hishtalmut", "hishtalmut", price_source="gemelnet", symbol="1")
    enter(conn, "2026-08", {acc: 100_00}, "2026-08-31")
    conn.execute("INSERT INTO market_data VALUES ('gemelnet', '1', '2026-09', 'monthly_return', 10, '', 'x')")
    assert estimates.all_estimates(conn)[acc].value == 110_00
    enter(conn, "2026-09", {acc: 120_00}, "2026-09-30")
    e = estimates.all_estimates(conn)[acc]
    assert e.entered == 120_00 and e.value == 120_00


# ---- alerts -------------------------------------------------------------------

def test_alerts_open_and_close(conn):
    acc = add(conn, "Bank", "short_term")
    today = date(2026, 10, 17)
    alerts.refresh(conn, today)
    keys = {a["key"] for a in conn.execute("SELECT key FROM alerts WHERE resolved_at IS NULL")}
    assert f"balance:{acc}" in keys and "session:2026-09" in keys
    enter(conn, "2026-10", {acc: 100}, "2026-10-17")
    conn.execute("INSERT INTO users (name, created_at) VALUES ('A', 'x')")
    s = logic.get_or_create_session(conn, "2026-09")
    logic.save_plan(conn, s, 0, {}, {}, "", "A")
    logic.approve(conn, s, 1, "A")  # the only user approves, so the month locks
    alerts.refresh(conn, today)
    assert conn.execute("SELECT key FROM alerts WHERE resolved_at IS NULL").fetchall() == []


def test_anomaly_alert_on_sharp_move(conn):
    acc = add(conn, "ETF", "long_term", price_source="yahoo", symbol="X", currency="ILS")
    enter(conn, "2026-10", {acc: 100_00}, "2026-10-01")
    conn.execute("INSERT INTO snapshots (account_id, date, balance, kind, created_at) VALUES (?, '2026-10-16', 100_00, 'estimated', 'x')".replace("100_00", "10000"), (acc,))
    conn.executemany("INSERT INTO market_data VALUES ('yahoo', 'X', ?, 'price', ?, 'ILS', 'x')",
                     [("2026-10-01", 100.0), ("2026-10-17", 90.0)])
    found = alerts.evaluate(conn, date(2026, 10, 17))
    assert any(k.startswith(f"move:{acc}") and v[0] == "anomaly" for k, v in found.items())


def test_stale_source_alert(conn):
    conn.execute("INSERT INTO source_status (source, last_ok, last_error) VALUES ('yahoo OLD', '2026-10-01T06:00:00', 'x')")
    add(conn, "ETF", "long_term", price_source="yahoo", symbol="X")
    conn.execute("INSERT INTO source_status (source, last_ok, last_error) VALUES ('yahoo X', '2026-10-01T06:00:00', 'timeout')")
    found = alerts.evaluate(conn, date(2026, 10, 17))
    assert [m for _, m in found.values() if "price" in m.lower()] == ["No price found for ETF. Check its number or ticker."]


def test_notification_never_contains_amounts(conn, monkeypatch):
    sent = {}
    class Resp:
        def read(self): return b""
    def fake_open(req, timeout):
        sent["body"] = req.data.decode()
        return Resp()
    monkeypatch.setenv("FD_NTFY_URL", "https://ntfy.example/topic")
    monkeypatch.setattr(alerts.urllib.request, "urlopen", fake_open)
    add(conn, "Secret Account Name", "short_term")
    alerts.refresh(conn, date(2026, 10, 17))
    assert alerts.notify(conn) is True
    assert "Secret" not in sent["body"] and "₪" not in sent["body"]
    assert alerts.notify(conn) is False  # already notified


# ---- daily job ------------------------------------------------------------------

def test_daily_job_survives_a_failing_source(conn, monkeypatch, capsys):
    acc = add(conn, "Hishtalmut", "hishtalmut", price_source="gemelnet", symbol="77")
    add(conn, "ETF", "long_term", price_source="yahoo", symbol="BAD")
    enter(conn, "2026-08", {acc: 100_00}, "2026-08-31")
    monkeypatch.setattr(sources, "fetch_fx", lambda: [("2026-10-16", "USD", 3.6)])
    monkeypatch.setattr(sources, "fetch_fund_returns", lambda src, fid: [("2026-09", 10.0)])
    def boom(symbol):
        raise sources.SourceError("down")
    monkeypatch.setattr(sources, "fetch_price", boom)
    jobs.daily(conn)
    st = {r["source"]: r for r in conn.execute("SELECT * FROM source_status")}
    assert st["gemelnet 77"]["last_ok"] and st["yahoo BAD"]["last_error"] == "down"
    est = conn.execute("SELECT balance FROM snapshots WHERE kind = 'estimated'").fetchone()
    assert est["balance"] == 110_00
    # Estimates never replace what you entered.
    assert logic.latest_balances(conn)[acc]["balance"] == 100_00


# ---- projection and net worth ------------------------------------------------------

def test_future_value():
    assert projection.future_value(100_000, 0, 10, 0.0) == 100_000
    assert projection.future_value(0, 1000, 1, 0.0) == 12_000
    assert projection.future_value(100_000, 0, 1, 0.05) == 105_000


def test_hishtalmut_liquidity():
    l = projection.hishtalmut_liquidity("2021-03-15", date(2026, 10, 17))
    assert l["date"] == "2027-03-15" and not l["liquid"]
    assert projection.hishtalmut_liquidity("2020-02-29", date(2026, 10, 17))["liquid"]


def test_net_worth(conn):
    acc = add(conn, "Bank", "short_term")
    enter(conn, "2026-10", {acc: 50_000_00}, "2026-10-01")
    conn.execute("INSERT INTO net_items (name, kind) VALUES ('Apartment', 'asset'), ('Mortgage', 'liability')")
    conn.execute("INSERT INTO net_values (item_id, date, value, created_at) VALUES (1, '2026-10-01', 20000000, 'x'), (2, '2026-10-01', 15000000, 'x')")
    nw = projection.net_worth(conn)
    assert nw["net"] == 50_000_00 + 200_000_00 - 150_000_00


# ---- retirement(): historical basis vs the unchanged flat fallback ----------------

def test_retirement_uses_pension_historical_yield_when_available(conn):
    acc = add(conn, "Pension fund", "pension", price_source="yahoo", symbol="PENSTEST", currency="ILS")
    enter(conn, "2024-10", {acc: 500_000_00}, "2024-10-17")
    conn.executemany("INSERT INTO market_data VALUES ('yahoo', 'PENSTEST', ?, 'price', ?, 'ILS', 'x')", [
        ("2024-10-17", 100.0), ("2025-10-17", 110.0), ("2026-10-17", 99.0),
    ])
    db.set_setting(conn, "years_to_retirement", "20")
    proj = projection.retirement(conn)
    assert proj["basis"] == "historical"
    nominal = projection.bucket_annual_yield(conn, "pension")
    real = (1 + nominal) / (1 + 0.025) - 1
    expected = 0.04 + (real - 0.04) * (2 / 30)  # two years on file count for 2 of 30
    names_rates = {r["name"]: r["rate"] for r in proj["scenarios"]}
    assert names_rates["Expected"] == pytest.approx(expected)
    assert names_rates["Cautious"] < names_rates["Expected"] < names_rates["Strong"]
    assert proj["chart"] is not None and len(proj["chart"]["Expected"]) == 21  # years 0..20 inclusive


def test_retirement_falls_back_to_flat_scenarios_without_history(conn):
    # No pension accounts at all - exactly today's behavior, unchanged.
    proj = projection.retirement(conn)
    assert proj["basis"] == "assumed"
    assert [(r["name"], r["rate"]) for r in proj["scenarios"]] == projection.SCENARIOS


def test_retirement_sufficiency_needs_expenses_set(conn):
    proj = projection.retirement(conn)
    assert proj["sufficiency"]["pct"] is None  # monthly_expenses defaults to 0
    db.set_setting(conn, "monthly_expenses", str(12_000_00))
    proj = projection.retirement(conn)
    assert proj["sufficiency"]["pct"] is not None


# ---- band_chart(): 1 series (plain trend) vs 3 (shaded range) ---------------------

def test_band_chart_three_series_builds_a_band():
    from app.main import band_chart
    chart = band_chart({
        "Cautious": [("0", 100), ("1", 90)], "Expected": [("0", 100), ("1", 110)], "Strong": [("0", 100), ("1", 130)],
    })
    assert chart is not None and chart["mid"] == "Expected"
    assert len(chart["band"].split()) == 4  # 2 points per line x 2 lines (low + high)
    assert set(chart["lines"]) == {"Cautious", "Expected", "Strong"}


def test_band_chart_one_series_has_no_band():
    from app.main import band_chart
    chart = band_chart({"Net worth": [("2026-01", 100), ("2026-02", 110)]})
    assert chart is not None and chart["band"] is None
    assert list(chart["lines"]) == ["Net worth"]


def test_band_chart_needs_at_least_two_points():
    from app.main import band_chart
    assert band_chart({"X": [("a", 1)]}) is None
    assert band_chart({"X": []}) is None


def test_new_pages_render(client):
    client.post("/accounts", data={"name": "Example Hishtalmut", "bucket": "hishtalmut", "price_source": "gemelnet",
                                   "symbol": "1234", "opened_on": "2021-03-15"})
    client.post(f"/session/{date.today():%Y-%m}/balances", data={f"acc_{row_id(client.db, 'accounts', 1)}": "150000"})
    client.post("/settings", data={"monthly_expenses": "12000", "years_to_retirement": "30",
                                   "pension_monthly_contribution": "3000", "pension_conversion_factor": "200", "anomaly_pct": "5"})
    client.post("/networth", data={"name": "Apartment", "kind": "asset", "value": "2,000,000"})
    for path, text in [("/retirement", "Withdrawable tax-free from"), ("/tracks", "Investment tracks"),
                       ("/networth", "₪2,150,000"), ("/", "Needs attention")]:
        r = client.get(path)
        assert r.status_code == 200 and text in r.text, path
    r = client.post("/accounts", data={"name": "x", "bucket": "pension", "price_source": "gemelnet", "symbol": "abc"})
    assert r.status_code == 400


def test_retirement_page_renders_the_band_chart(client):
    client.post("/settings", data={"monthly_expenses": "12000", "years_to_retirement": "20",
                                    "pension_monthly_contribution": "3000", "pension_conversion_factor": "200",
                                    "anomaly_pct": "5", "assumed_inflation_pct": "2.5"})
    page = client.get("/retirement").text
    assert 'class="chart trend"' in page
    assert "assumed rates" in page  # no pension fund history yet - the honest-fallback copy


def test_networth_chart_only_appears_with_at_least_two_months_of_history(client):
    page = client.get("/networth").text
    assert 'class="chart trend"' not in page  # no snapshots at all yet
    client.post("/accounts", data={"name": "Bank", "bucket": "short_term"})
    client.db.execute(
        "INSERT INTO snapshots (account_id, date, balance, kind, created_at) VALUES (?, '2026-08-31', 100000, 'entered', 'x')", (row_id(client.db, "accounts", 1),)
    )
    client.db.execute(
        "INSERT INTO snapshots (account_id, date, balance, kind, created_at) VALUES (?, '2026-09-30', 150000, 'entered', 'x')", (row_id(client.db, "accounts", 1),)
    )
    client.db.commit()
    page = client.get("/networth").text
    assert 'class="chart trend"' in page


def test_fund_returns_read_newest_resource_first(monkeypatch):
    """data.gov.il splits Gemel-Net/Pensia-Net by years; the latest months are in the last resource."""
    from app import sources
    monkeypatch.delenv("FD_PENSIANET_RESOURCE", raising=False)
    calls = []

    def fake_get(url, headers=None):
        calls.append(url)
        if "package_show" in url:
            return {"result": {"resources": [
                {"id": "old", "datastore_active": True, "name": "נתוני 1999-2022"},
                {"id": "new", "datastore_active": True, "name": "נתוני 2024-היום"},
                {"id": "fmt", "datastore_active": True, "name": "פירוט שינויים"},
            ]}}
        if "resource_id=new" in url:
            return {"result": {"records": [{"REPORT_PERIOD": 202610, "MONTHLY_YIELD": 1.5}]}}
        return {"result": {"records": [{"REPORT_PERIOD": 202201, "MONTHLY_YIELD": 0.5}]}}

    monkeypatch.setattr(sources, "_get_json", fake_get)
    assert sources.resource_ids("pensianet") == ["new", "old"]
    rows = sources.fetch_fund_returns("pensianet", "1589")
    assert rows == [("2022-01", 0.5), ("2026-10", 1.5)]
    assert "package_show" in calls[0] and "pensia-net" in calls[0]
