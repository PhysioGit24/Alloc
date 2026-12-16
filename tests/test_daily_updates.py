"""Every fund with a price source moves every day, with or without units."""
from datetime import date, timedelta

from app import alerts, estimates, jobs, sources
from conftest import plain


def fund(conn, name="Kaspit", symbol="5137740", **kw):
    cols = {"name": name, "bucket": "short_term", "price_source": "maya" if symbol else "", "symbol": symbol, **kw}
    return conn.execute(f"INSERT INTO accounts ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})", list(cols.values())).lastrowid


def typed(conn, acc, day, balance):
    conn.execute("INSERT INTO snapshots (account_id, date, balance, kind, created_at) VALUES (?, ?, ?, 'entered', 'x')", (acc, day, balance))


def price(conn, day, value, symbol="5137740"):
    conn.execute("INSERT INTO market_data VALUES ('maya', ?, ?, 'price', ?, 'ILS', 'x')", (symbol, day, value))


def test_a_typed_balance_gets_its_starting_price_and_then_follows(conn, monkeypatch):
    today = date.today()
    start = (today - timedelta(days=54)).isoformat()
    acc = fund(conn)
    typed(conn, acc, start, 100_000_00)
    price(conn, today.isoformat(), 101.0)
    assert acc not in estimates.all_estimates(conn)  # the regular history starts too late
    asked = []
    monkeypatch.setattr(sources, "fetch_price_on", lambda *a: asked.append(a) or ("ILS", 100.0))
    jobs.fill_start_prices(conn)
    jobs.fill_start_prices(conn)
    assert asked == [("maya", "5137740", start)]
    assert estimates.current_values(conn)[acc] == (101_000_00, True)
    assert f"balance:{acc}" not in alerts.evaluate(conn)


def test_one_missing_price_does_not_stop_the_job(conn, monkeypatch):
    acc = fund(conn)
    typed(conn, acc, "2026-01-01", 100)
    monkeypatch.setattr(sources, "fetch_price_on", lambda *a: (_ for _ in ()).throw(sources.SourceError("none")))
    jobs.fill_start_prices(conn)


def test_accounts_page_says_how_fresh_prices_are_and_what_has_none(client):
    today = date.today()
    start = (today - timedelta(days=30)).isoformat()
    a, b = fund(client.db), fund(client.db, name="Single stocks", symbol="")
    for acc in (a, b):
        typed(client.db, acc, start, 1_000_00)
    price(client.db, start, 100.0)
    price(client.db, today.isoformat(), 102.0)
    client.db.commit()
    page = plain(client.get("/accounts?g=short_term").text)
    assert "+₪20 (+2.0%)" in page and "Updated daily. Latest prices:" in page and "No daily price: <bdi>Single stocks</bdi>" in page
    assert "updated daily" in plain(client.get(f"/accounts/{a}/edit").text)
    assert "updated daily" not in plain(client.get(f"/accounts/{b}/edit").text)


def test_funds_named_after_their_number_get_their_real_name(conn, monkeypatch):
    placeholder = fund(conn, name="5137740")
    tase = fund(conn, name="TASE 1183441", symbol="1183441")
    ticker = fund(conn, name="IVOV", symbol="IVOV", price_source="yahoo")
    typed_name = fund(conn, name="Our bond fund", symbol="1159094")
    nothing = fund(conn, name="SGOL", symbol="SGOL", price_source="yahoo")
    names = {"5137740": "Kaspit Active", "1183441": "Invesco S&P 500", "IVOV": "Vanguard S&P Mid-Cap 400 Value"}
    asked = []
    monkeypatch.setattr(jobs.lookup, "lookup", lambda c, q, b="": asked.append(q) or (
        {"found": True, "name": names[q]} if q in names else {"found": False}))
    assert jobs.fill_missing_names(conn) == 3
    got = dict(conn.execute("SELECT id, name FROM accounts").fetchall())
    assert got == {placeholder: "Kaspit Active", tase: "Invesco S&P 500", ticker: "Vanguard S&P Mid-Cap 400 Value",
                   typed_name: "Our bond fund", nothing: "SGOL"}
    assert "1159094" not in asked  # a typed name is never looked up, let alone replaced
    assert conn.execute("SELECT COUNT(*) FROM audit_log WHERE action = 'fund_name_filled'").fetchone()[0] == 3
