"""Gain since a fund was entered, when the money invested isn't typed in (app/gains.py)."""
import json
from datetime import date

import pytest

from app import gains, logic
from conftest import plain


def fund(conn, shares=None, invested=None, symbol="111", price=10.0, day=None, name="Fund"):
    acc = conn.execute("INSERT INTO accounts (name, bucket, price_source, symbol, shares, invested) VALUES (?, 'long_term', 'maya', ?, ?, ?)",
                       (name, symbol, shares, invested)).lastrowid
    set_price(conn, price, day, symbol)
    return acc


def set_price(conn, price, day=None, symbol="111"):
    conn.execute("INSERT OR REPLACE INTO market_data VALUES ('maya', ?, ?, 'price', ?, 'ILS', 'x')",
                 (symbol, day or date.today().isoformat(), price))


def row(conn, acc):
    return conn.execute("SELECT * FROM accounts WHERE id = ?", (acc,)).fetchone()


def snap(conn, acc, day, balance):
    conn.execute("INSERT INTO snapshots (account_id, date, balance, kind, created_at) VALUES (?, ?, ?, 'entered', 'x')", (acc, day, balance))


def test_gain_runs_from_the_day_it_was_entered(conn):
    acc = fund(conn, shares=100)
    gains.follow_units(conn, acc)
    set_price(conn, 11.0)
    gl = gains.of(1_100_00, row(conn, acc))
    assert (gl["gain"], round(gl["pct"], 6), gl["since"]) == (100_00, 10, date.today().isoformat())


def test_units_and_dates_win_over_an_old_typed_amount(conn):
    acc = fund(conn, shares=100, invested=500_00)
    gains.follow_units(conn, acc)
    gl = gains.of(1_100_00, row(conn, acc))
    assert (gl["gain"], gl["since"]) == (100_00, date.today().isoformat())
    deposit = fund(conn, invested=500_00, symbol="", name="Deposit")  # no units: the typed amount is all there is
    assert gains.of(600_00, row(conn, deposit))["gain"] == 100_00


def test_correcting_units_by_hand_is_not_a_gain(conn):
    acc = fund(conn, shares=100)
    gains.follow_units(conn, acc)
    set_price(conn, 20.0)  # doubled: +1,000
    for units in (150, 75):
        before = gains.of(round(row(conn, acc)["shares"] * 2000), row(conn, acc))
        conn.execute("UPDATE accounts SET shares = ? WHERE id = ?", (units, acc))
        gains.follow_units(conn, acc)
        after = gains.of(units * 2000, row(conn, acc))
        assert after["gain"] == (before["gain"] if units == 150 else before["gain"] // 2)


def test_purchase_adds_its_money_and_undo_restores_it(conn):
    acc = fund(conn, shares=100)
    gains.follow_units(conn, acc)
    snap(conn, acc, "2026-01-01", 1_000_00)
    set_price(conn, 20.0)
    applied = logic.apply_purchase(conn, acc, 10, 201_00)  # a fee made it a little dearer
    assert row(conn, acc)["tracked_basis"] == 1_201_00 and row(conn, acc)["invested"] is None
    logic.undo_purchase(conn, applied)
    assert (row(conn, acc)["tracked_basis"], row(conn, acc)["tracked_units"]) == (1_000_00, 100)
    sold = logic.apply_purchase(conn, acc, 50, 1_000_00, sell=True)
    assert row(conn, acc)["tracked_basis"] == 500_00
    logic.undo_purchase(conn, sold)
    assert row(conn, acc)["tracked_basis"] == 1_000_00


def test_total_mixes_one_measure_only(conn):
    typed, blank = fund(conn, shares=10, invested=50_00), fund(conn, shares=10, symbol="222", name="B")
    for a in (typed, blank):
        gains.follow_units(conn, a)
    gl = gains.total([(120_00, row(conn, typed)), (110_00, row(conn, blank))])
    assert (gl["gain"], gl["since"], gl["partial"]) == (30_00, date.today().isoformat(), False)  # both since entry
    deposit = fund(conn, invested=50_00, symbol="", name="Deposit")
    gl = gains.total([(60_00, row(conn, deposit))])
    assert (gl["gain"], gl["since"], gl["text"]) == (10_00, None, "against what you put in")
    assert gains.total([(120_00, row(conn, typed)), (60_00, row(conn, deposit))])["partial"]
    assert gains.total([(99_00, None)]) is None


def test_set_up_starts_from_the_first_entry_and_adds_ticked_purchases_at_cost(conn):
    """100 units entered in October, then 4 more ticked off in a session."""
    acc = fund(conn, shares=104, price=10.0, day="2026-10-16")
    snap(conn, acc, "2026-10-19", 1_000_00)
    s = conn.execute("INSERT INTO sessions (month, status, savings_amount, created_at) VALUES ('2026-10', 'draft', 0, 'x')").lastrowid
    conn.execute("INSERT INTO transfers (session_id, description, amount, applied) VALUES (?, 'Buy', 4100, ?)",
                 (s, json.dumps({"account_id": acc, "shares": 4, "invested": 41_00, "balance": 4000})))
    gains.set_up(conn)
    gains.set_up(conn)
    r = row(conn, acc)
    assert (r["tracked_since"], r["tracked_basis"]) == ("2026-10-19", 1_041_00)


def test_changing_the_security_starts_over(client, monkeypatch):
    db = client.db
    acc = fund(db, shares=100)
    set_price(db, 50.0, symbol="333")
    gains.follow_units(db, acc)
    db.commit()
    client.post("/accounts", data={"id": acc, "name": "Fund", "bucket": "long_term", "price_source": "maya", "symbol": "333", "shares": "100"})
    assert row(db, acc)["tracked_basis"] == pytest.approx(5_000_00)


# ---- purchase date ----------------------------------------------------------------------

def _past(monkeypatch, price=5.0, currency="ILS", fx=3.5):
    from app import sources
    asked = []
    monkeypatch.setattr(sources, "fetch_price_on", lambda source, symbol, day: asked.append((source, symbol, day)) or (currency, price))
    monkeypatch.setattr(sources, "fetch_fx_on", lambda cur, day: fx)
    return asked


FORM = {"name": "Fund", "bucket": "long_term", "price_source": "maya", "symbol": "111", "return_to": "/accounts?g=long_term"}


def test_gain_counts_from_the_purchase_date(client, monkeypatch):
    asked = _past(monkeypatch)
    set_price(client.db, 10.0)
    client.db.commit()
    client.post("/accounts", data={**FORM, "shares": "100", "invested_date": "2024-03-03"})
    r = client.db.execute("SELECT * FROM accounts").fetchone()
    assert (r["tracked_since"], r["tracked_basis"], asked) == ("2024-03-03", 500_00, [("maya", "111", "2024-03-03")])
    assert "+₪500 (+100.0%)</span> since 3 Mar 2024" in plain(client.get("/accounts?g=long_term").text)
    # Saving again without changes asks nobody; correcting the units keeps the same date.
    client.post("/accounts", data={**FORM, "id": r["id"], "shares": "100", "invested_date": "2024-03-03"})
    assert len(asked) == 1
    client.post("/accounts", data={**FORM, "id": r["id"], "shares": "200", "invested_date": "2024-03-03"})
    assert client.db.execute("SELECT tracked_basis FROM accounts").fetchone()[0] == 1_000_00
    # Without the date, back to the day it was entered.
    client.post("/accounts", data={**FORM, "id": r["id"], "shares": "200", "invested_date": ""})
    r = client.db.execute("SELECT * FROM accounts").fetchone()
    assert (r["tracked_since"], r["tracked_basis"]) == (date.today().isoformat(), 2_000_00)


def test_foreign_fund_uses_that_days_exchange_rate(client, monkeypatch):
    _past(monkeypatch, price=100.0, currency="USD", fx=3.5)
    client.db.execute("INSERT INTO market_data VALUES ('yahoo', 'VOO', ?, 'price', 200.0, 'USD', 'x')", (date.today().isoformat(),))
    client.db.execute("INSERT INTO fx VALUES (?, 'USD', 3.0)", (date.today().isoformat(),))
    client.db.commit()
    client.post("/accounts", data={**FORM, "price_source": "yahoo", "symbol": "VOO", "currency": "USD", "shares": "2", "invested_date": "2024-03-01"})
    assert client.db.execute("SELECT tracked_basis FROM accounts").fetchone()[0] == 700_00


def test_no_price_that_day_falls_back_and_says_so(client, monkeypatch):
    from app import sources
    monkeypatch.setattr(sources, "fetch_price_on", lambda *a: (_ for _ in ()).throw(sources.SourceError("none")))
    set_price(client.db, 10.0)
    client.db.commit()
    page = client.post("/accounts", data={**FORM, "shares": "100", "invested_date": "1999-01-04"}).text
    assert "no price for that purchase date" in page
    assert client.db.execute("SELECT tracked_since FROM accounts").fetchone()[0] == date.today().isoformat()
    assert client.post("/accounts", data={**FORM, "shares": "1", "invested_date": "2999-01-01"}).status_code == 400


def test_old_tase_price_is_put_in_todays_units():
    """1183441 was split 100 to 1: ₪3,534 then is ₪35.34 for one of today's units."""
    from app import sources
    rows = sources.parse_maya_adjusted({"Items": [
        {"TradeDate": "03/03/2024", "CloseRate": 353400.0, "AdjustmentRate": 3519.8},
        {"TradeDate": "11/12/2026", "CloseRate": 4709.0, "AdjustmentRate": 4709.0}]})
    assert rows == [("2024-03-03", 35.34), ("2026-12-11", 47.09)]
    assert sources._closing_by(rows, "2024-03-09") == 35.34 and sources._closing_by(rows, "2024-01-01") == 35.34


def test_parse_boi_series():
    from app import sources
    assert sources.parse_boi_series("A,TIME_PERIOD,OBS_VALUE\nx,2024-03-04,3.575\nx,2024-03-01,3.565\n") == [
        ("2024-03-01", 3.565), ("2024-03-04", 3.575)]
