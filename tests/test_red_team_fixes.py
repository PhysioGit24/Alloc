"""The red team findings of 2026-12-12. First: goal dates that locked the app, purchases
that erased growth, and a pension forecast carried away by a few good years."""
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from app import alerts, db, estimates, logic, lookup, main, planner, portfolio, projection, setup
from conftest import plain
from conftest import row_id

TODAY = date.today().isoformat()
AGO = (date.today() - timedelta(days=60)).isoformat()


# ---- dates ------------------------------------------------------------------

@pytest.mark.parametrize("bad", ["20278-06-01", "garbage", "2027-02-30", "0027-06-01", "9999-12-31"])
def test_a_goal_with_an_impossible_date_is_refused(client, bad):
    r = client.post("/goals", data={"name": "Kitchen", "bucket": "short_term", "target_amount": "40000", "target_date": bad})
    assert r.status_code == 200 and "Kitchen wasn&#39;t saved: check the target date" in r.text
    assert client.db.execute("SELECT COUNT(*) c FROM goals").fetchone()["c"] == 0


def test_a_bad_date_already_saved_can_be_seen_and_corrected(client):
    client.db.execute("INSERT INTO goals (name, bucket, target_amount, target_date) VALUES ('Kitchen', 'short_term', 4000000, '20278-06-01')")
    client.db.execute("INSERT INTO accounts (name, bucket, opened_on) VALUES ('Study', 'hishtalmut', '20220-01-01')")
    client.db.commit()
    for page in ("/", "/?view=goals", "/goals", "/retirement", "/networth", f"/year/{TODAY[:4]}"):
        assert client.get(page).status_code == 200, page
    client.post("/goals", data={"id": "1", "name": "Kitchen", "bucket": "short_term", "target_amount": "40000", "target_date": "2090-06-01"})
    assert planner.goal_plans(client.db)[0].months_left > 1


@pytest.mark.parametrize("bad", ["20220-01-01", "9999-12-31", "garbage"])
def test_an_impossible_opening_date_is_refused(client, bad):
    client.db.execute("INSERT INTO accounts (name, bucket) VALUES ('Study', 'hishtalmut')")
    client.db.commit()
    assert "Check the opening date" in client.post("/accounts/1/set", data={"field": "opened", "value": bad}).text
    assert client.db.execute("SELECT opened_on FROM accounts").fetchone()[0] is None


# ---- purchases ----------------------------------------------------------------

def followed(conn, table="accounts"):
    """10,000 typed 60 days ago in a fund whose price has since risen 20%."""
    conn.execute("INSERT INTO accounts (name, bucket, price_source, symbol) VALUES ('World', 'long_term', 'maya', '111')")
    holding = None
    if table == "holdings":
        conn.execute("INSERT INTO holdings (account_id, name, price_source, symbol) VALUES (1, 'World', 'maya', '111')")
        holding = 1
    conn.executemany("INSERT INTO market_data VALUES ('maya', '111', ?, 'price', ?, 'ILS', 'x')", [(AGO, 100.0), (TODAY, 120.0)])
    conn.execute("INSERT INTO snapshots (account_id, holding_id, date, balance, kind, created_at) VALUES (1, ?, ?, 1000000, 'entered', 'x')",
                 (holding, AGO))
    return lambda: estimates.current_values(conn)[1][0]


def test_a_purchase_keeps_the_growth_since_the_balance_was_typed(conn):
    worth = followed(conn)
    assert worth() == 12_000_00
    applied = logic.apply_purchase(conn, 1, 7, 840_00)
    assert worth() == 12_840_00
    logic.undo_purchase(conn, applied)
    assert worth() == 12_000_00
    logic.apply_purchase(conn, 1, None, 2_000_00, sell=True)
    assert worth() == 10_000_00


def test_the_same_inside_a_multi_fund_account(conn):
    worth = followed(conn, "holdings")
    applied = logic.apply_holding_purchase(conn, 1, 840_00)
    assert worth() == 12_840_00
    logic.undo_purchase(conn, applied)
    assert worth() == 12_000_00


def test_unticking_later_keeps_the_growth_since(conn):
    worth = followed(conn)
    applied = logic.apply_purchase(conn, 1, 7, 840_00)
    tomorrow = (date.today() + timedelta(days=1)).isoformat()
    conn.execute("INSERT INTO market_data VALUES ('maya', '111', ?, 'price', 132.0, 'ILS', 'x')", (tomorrow,))  # +10%
    assert worth() == 14_124_00
    logic.undo_purchase(conn, applied)
    assert logic.latest_entered(conn, 1) == 13_284_00


def test_a_fund_held_in_units_goes_back_to_its_units(conn):
    worth = followed(conn)
    conn.execute("UPDATE accounts SET shares = 100")
    applied = logic.apply_purchase(conn, 1, 7, 850_00)  # a fee made it a little dearer
    assert worth() == 12_840_00
    logic.undo_purchase(conn, applied)
    assert worth() == 12_000_00 == logic.latest_entered(conn, 1)


# ---- the pension forecast --------------------------------------------------------

def pension(conn, months, monthly_pct, balance=250_000_00, symbol="5"):
    acc = conn.execute("INSERT INTO accounts (name, bucket, price_source, symbol) VALUES ('Pension', 'pension', 'pensianet', ?)", (symbol,)).lastrowid
    for i in range(months):
        conn.execute("INSERT INTO market_data VALUES ('pensianet', ?, ?, 'monthly_return', ?, '', 'x')",
                     (symbol, f"{1990 + i // 12}-{i % 12 + 1:02d}", monthly_pct))
    conn.execute("INSERT INTO snapshots (account_id, date, balance, kind, created_at) VALUES (?, ?, ?, 'entered', 'x')", (acc, TODAY, balance))


def test_a_few_good_years_barely_move_the_forecast(conn):
    pension(conn, 46, 1.2)  # 15% a year
    proj = projection.retirement(conn)
    rates = {r["name"]: r["rate"] for r in proj["scenarios"]}
    real = 1.012 ** 12 / 1.025 - 1
    assert real > 0.12 and rates["Expected"] == pytest.approx(0.04 + (real - 0.04) * 46 / 360)
    assert 0.04 < rates["Expected"] < 0.055
    assert (rates["Strong"] - rates["Expected"], rates["Expected"] - rates["Cautious"]) == pytest.approx((0.02, 0.02))
    assert proj["history_years"] == pytest.approx(46 / 12)


def test_thirty_years_of_history_count_in_full_and_an_unknown_fund_at_the_assumption(conn):
    pension(conn, 360, 0.5)
    real = 1.005 ** 12 / 1.025 - 1
    assert projection.retirement(conn)["scenarios"][1]["rate"] == pytest.approx(real)
    pension(conn, 0, 0, symbol="6")
    assert projection.retirement(conn)["scenarios"][1]["rate"] == pytest.approx((real + 0.04) / 2)


def test_the_page_explains_the_forecast(client):
    pension(client.db, 46, 1.2)
    client.db.commit()
    assert "The record is 3.8 years long, so it counts for that much out of 30" in client.get("/retirement").text


# ---- the rest of the list (2026-12-14) ----------------------------------------------

def fund(conn, name="World", bucket="long_term", symbol="111", price=100.0, shares=10, target=100, day=TODAY):
    acc = conn.execute("INSERT INTO accounts (name, bucket, price_source, symbol, shares, target_pct) VALUES (?, ?, 'maya', ?, ?, ?)",
                       (name, bucket, symbol, shares, target)).lastrowid
    if price:
        conn.execute("INSERT INTO market_data VALUES ('maya', ?, ?, 'price', ?, 'ILS', 'x')", (symbol, day, price))
        conn.execute("INSERT INTO snapshots (account_id, date, balance, kind, created_at) VALUES (?, ?, ?, 'entered', 'x')",
                     (acc, day, round(shares * price * 100)))
    conn.commit()
    return acc


def units(client, acc=1):
    return client.db.execute("SELECT shares FROM accounts WHERE id = ?", (acc,)).fetchone()[0]


@pytest.mark.parametrize("text,agorot", [("12,345.6", 12_345_60), ("1250", 1_250_00), ("₪ 1,250.50", 1_250_50), ("", 0), ("0", 0), (".5", 50)])
def test_amounts_are_read(text, agorot):
    assert logic.parse_money(text) == agorot


@pytest.mark.parametrize("text", ["2.500,00", "12,50", "1.500", "1.500.000", "12k", "nan", "inf", "1e5", "-5", "9" * 20, "1,2345", "٣"])
def test_unclear_amounts_are_refused(text):
    with pytest.raises(ValueError):
        logic.parse_money(text)


@pytest.mark.parametrize("value", [10.0, 0.1 + 0.2, 1234.5678, 0.00001])
def test_units_survive_being_passed_through_a_form(value):
    assert logic.parse_number(logic.plain_number(value)) == value


def test_recording_the_same_plan_twice_needs_a_second_yes(client):
    fund(client.db)
    plan = {"group": "long_term", "amount": "1000"}
    client.post("/accounts/record-plan", data=plan)
    page = client.post("/accounts/record-plan", data=plan).text  # pressed twice, or Back and again
    assert units(client) == 20 and "You already recorded a plan for this amount" in page
    client.post("/accounts/record-plan", data={**plan, "again": "1"})
    assert units(client) == 30
    assert client.post("/accounts/record-plan", data={**plan, "plan_index": "-1"}).status_code == 422


def test_a_ticker_without_any_price_gets_no_money_and_an_alert(client):
    fund(client.db, target=50)
    acc = fund(client.db, name="TYPO", symbol="999", price=None, target=50)
    page = client.get("/calculator?amount=1000").text
    assert "no price was ever found for TYPO" in page and "</span> TYPO</td>" not in page
    assert "Prices arrive overnight for TYPO" in alerts.evaluate(client.db)[f"price:{acc}"][1]
    client.db.execute("INSERT INTO source_status (source, last_ok) VALUES ('maya 999', ?)", (date.today().isoformat(),))
    assert "No price found for TYPO" in alerts.evaluate(client.db)[f"price:{acc}"][1]


def test_an_old_price_raises_an_alert(conn):
    acc = fund(conn, day=(date.today() - timedelta(days=90)).isoformat())
    assert "latest price is from" in alerts.evaluate(conn)[f"price:{acc}"][1]
    conn.execute("INSERT INTO market_data VALUES ('maya', '111', ?, 'price', 101, 'ILS', 'x')", (TODAY,))
    assert f"price:{acc}" not in alerts.evaluate(conn)


def test_after_tax_leaves_the_pension_out(client):
    pension(client.db, 0, 0)
    client.db.execute("INSERT INTO accounts (name, bucket) VALUES ('Deposit', 'emergency')")
    client.db.execute("INSERT INTO snapshots (account_id, date, balance, kind, created_at) VALUES (2, ?, 3000000, 'entered', 'x')", (TODAY,))
    client.db.commit()
    for page in ("/networth", f"/year/{TODAY[:4]}"):
        text = client.get(page).text
        after = text[text.index("After tax"):][:170].split("With pension")[0]
        assert "₪30,000" in after and "₪280,000" not in after, page


def test_european_funds_are_europe(conn):
    assert lookup.guess_market("iShares Core MSCI Europe UCITS ETF") == "europe"
    assert lookup.guess_market("MSCI World") == "global" and lookup.guess_market("MSCI Japan") == ""
    conn.execute("INSERT INTO accounts (name, bucket, exposure_market) VALUES ('ISHARES CORE MSCI EUROPE', 'long_term', 'global')")
    db.init(conn)
    assert conn.execute("SELECT exposure_market FROM accounts").fetchone()[0] == "europe"


def test_the_emergency_fund_can_be_part_of_your_own_split(client):
    month = logic.current_month()
    r = client.post(f"/session/{month}/plan", data={"savings_amount": "50,000", "alloc_emergency": "6000", "alloc_short_term": "3200", "notes": "hi"})
    assert "error" not in str(r.url)
    assert logic.allocations(client.db, row_id(client.db, "sessions", 1)) == {"emergency": 6_000_00, "short_term": 3_200_00, "long_term": 40_800_00}
    assert 'name="alloc_emergency"' in client.get(f"/session/{month}?step=split").text


def test_money_moved_to_a_fund_held_in_units_becomes_units(conn):
    fund(conn)
    applied = logic.apply_purchase(conn, 1, None, 250_00)
    assert estimates.current_values(conn)[1][0] == 1_250_00
    logic.undo_purchase(conn, applied)
    assert estimates.current_values(conn)[1][0] == 1_000_00


def test_only_real_months_up_to_now_have_a_session(client):
    for month in ("2026-1", "1900-01", "9999-12", "2026-13"):
        r = client.get(f"/session/{month}")
        assert r.status_code == 404 and "There is no session for that month" in r.text, month
    assert client.db.execute("SELECT COUNT(*) FROM sessions").fetchone()[0] == 0
    assert client.get(f"/session/{logic.current_month()}").status_code == 200


SETTINGS = {"monthly_expenses": "12,000"}


@pytest.mark.parametrize("field,value,message", [
    ("monthly_expenses", "12k", "Monthly living expenses"), ("emergency_months_max", "inf", "maximum months"),
    ("years_to_retirement", "3000", "Years until retirement"), ("years_to_retirement", "2.5", "whole number"),
    ("pension_conversion_factor", "nan", "Conversion factor"), ("emergency_months_min", "9", "above the maximum")])
def test_a_settings_mistake_names_the_field_on_a_real_page(client, field, value, message):
    r = client.post("/settings", data={**SETTINGS, field: value})
    assert r.status_code == 400 and message in r.text and "<!doctype html>" in r.text
    assert client.db.execute("SELECT value FROM settings WHERE key = 'monthly_expenses'").fetchone()[0] == "0"


def test_settings_still_save(client):
    assert str(client.post("/settings", data=SETTINGS).url).endswith("/settings")
    assert client.db.execute("SELECT value FROM settings WHERE key = 'monthly_expenses'").fetchone()[0] == "1200000"


def test_extreme_numbers_never_crash(client):
    acc, month = fund(client.db), logic.current_month()
    for url, data in (("/goals", {"name": "X", "bucket": "long_term", "target_amount": "9" * 20}), ("/networth", {"name": "X", "value": "9" * 20}),
                      (f"/accounts/{acc}/set", {"field": "units", "value": "9" * 20}), (f"/session/{month}/plan", {"savings_amount": "9" * 20}),
                      (f"/accounts/{acc}/set", {"field": "units", "value": "nan"}), ("/networth", {"id": "999", "value": "5"})):
        assert client.post(url, data=data).status_code < 500, (url, data)
    assert client.get("/accounts/holdings/99999999999999999999/edit").status_code == 400
    assert units(client) == 10


def test_negative_units_are_refused_on_the_checklist(client):
    fund(client.db)
    client.db.execute("INSERT INTO sessions (month, created_at) VALUES ('2026-10', 'x')")
    client.db.execute("INSERT INTO transfers (session_id, description, amount, account_id, units) VALUES (1, 'Buy', 10000, 1, 1)")
    client.db.commit()
    client.post("/transfers/1", data={"done": "1", "units": "-4"})
    assert units(client) == 10


def test_the_review_says_an_account_without_funds_is_not_saved():
    rows = dict((what, answer) for what, answer, _ in setup.summary({"accounts": {"broker": {}, "pension": {}}}))
    assert rows["Accounts"] == "Investment account (nothing to save until you add its funds), Pension"


# ---- found in review of the fixes above ---------------------------------------------

def approve_month(client, savings):
    month = logic.current_month()
    client.post(f"/session/{month}/plan", data={"savings_amount": savings})
    client.approve(month)
    client.switch("Partner")
    client.approve(month)
    return [tuple(r) for r in client.db.execute("SELECT description, amount, account_id FROM transfers")]


def test_a_plan_that_buys_nothing_leaves_cash_and_no_purchase(client):
    fund(client.db)  # one unit costs 100
    assert approve_month(client, "50") == [("Left as cash from Long-term portfolio", 50_00, None)]


def test_a_mistyped_ticker_alone_in_its_bucket_is_not_where_the_money_goes(client):
    fund(client.db, name="TYPO", symbol="999", price=None)
    assert approve_month(client, "1000") == [("Invest in Long-term savings", 1000_00, None)]


def test_each_repeat_of_a_recorded_plan_asks_again(client):
    fund(client.db)
    plan = {"group": "long_term", "amount": "1000"}
    client.post("/accounts/record-plan", data=plan)
    client.post("/accounts/record-plan", data={**plan, "again": "1"})
    client.post("/accounts/record-plan", data={**plan, "again": "1"})  # the second button pressed twice
    assert units(client) == 30


def test_an_unpriced_ira_fund_does_not_make_the_others_trade(client):
    acc = fund(client.db, shares=100, target=50)
    typo = fund(client.db, name="TYPO", symbol="999", price=None, target=50)
    client.db.execute("UPDATE accounts SET portfolio = 'ira' WHERE id IN (?, ?)", (acc, typo))
    result = portfolio.calculate(client.db, "ira", 0)
    assert [p.mode for p in result.plans] == ["buy_only"] and "nothing needs selling" not in result.note


@pytest.mark.parametrize("name,market", [("iShares Europe Government Bond", "bonds"), ("MSCI World ex Europe", "global"),
                                         ("MSCI Emerging Markets Europe", "emerging"), ("STOXX 600", "europe")])
def test_europe_is_the_last_guess(name, market):
    assert lookup.guess_market(name) == market


def test_the_what_if_starts_on_the_plan_itself(client):
    pension(client.db, 0, 0)
    client.db.execute("UPDATE settings SET value = '70' WHERE key = 'years_to_retirement'")
    client.db.execute("UPDATE settings SET value = '15000000' WHERE key = 'pension_monthly_contribution'")
    client.db.commit()
    page = plain(client.get("/retirement").text)
    assert '<span id="whatif-difference">₪0</span>' in page and 'max="70"' in page and 'max="150000"' in page


def test_money_moved_to_units_keeps_the_digits_a_form_shows(conn):
    fund(conn, price=3.0)
    logic.apply_purchase(conn, 1, None, 100_00)
    shares = conn.execute("SELECT shares FROM accounts").fetchone()[0]
    assert float(logic.fmt_units(shares, grouped=False)) == shares


def test_one_price_alert_per_ticker_and_none_for_a_fund_sold_out(conn):
    old = (date.today() - timedelta(days=90)).isoformat()
    fund(conn, day=old)
    conn.execute("INSERT INTO accounts (name, bucket, price_source, symbol, shares) VALUES ('Same', 'short_term', 'maya', '111', 5)")
    fund(conn, name="Sold", symbol="222", shares=0, day=old)
    assert [k for k in alerts.evaluate(conn) if k.startswith("price:")] == ["price:1"]


def test_an_imported_amount_with_many_decimals_is_rounded():
    assert logic.parse_money("1234.5678") == 1_234_57
