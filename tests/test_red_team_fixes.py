"""The first three red team findings (2026-12-12): goal dates that locked the app, purchases
that erased growth, and a pension forecast carried away by a few good years."""
from datetime import date, timedelta

import pytest

from app import estimates, logic, planner, projection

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
