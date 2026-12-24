from datetime import date

import pytest

from app import db, logic, planner, projection
from conftest import row_id


def setup(conn, emergency=30_000_00, short=10_000_00, expenses=12_000_00):
    conn.execute("INSERT INTO accounts (name, bucket) VALUES ('E', 'emergency'), ('S', 'short_term')")
    db.set_setting(conn, "monthly_expenses", str(expenses))
    s = logic.get_or_create_session(conn, "2026-09")
    logic.save_balances(conn, s, {1: emergency, 2: short}, "A", on_date="2026-09-30")


def test_months_between():
    assert planner.months_between(date(2026, 10, 17), date(2026, 10, 31)) == 1
    assert planner.months_between(date(2026, 10, 17), date(2027, 10, 1)) == 12
    assert planner.months_between(date(2026, 10, 17), date(2025, 1, 1)) == 1


def test_goal_plan_credits_earliest_goal_first(conn):
    setup(conn)
    conn.execute("INSERT INTO goals (bucket, name, target_amount, target_date) VALUES "
                 "('short_term', 'Trip', 800000, '2027-03-01'), ('short_term', 'Car', 5000000, '2028-09-01')")
    plans = {p.goal["name"]: p for p in planner.goal_plans(conn, date(2026, 10, 17))}
    assert plans["Trip"].funded == 8000_00 and plans["Trip"].status == "reached"
    car = plans["Car"]
    assert car.funded == 2000_00
    assert car.months_left == 23
    assert car.monthly_needed == -(-48000_00 // 23)
    assert car.status == "starting"  # nothing approved yet, so there is no pace to judge


def test_suggest_split_follows_priority_rules(conn):
    setup(conn)  # emergency 30k, expenses 12k -> 3-month minimum is 36k, shortfall 6k
    conn.execute("INSERT INTO goals (bucket, name, target_amount, target_date) VALUES ('short_term', 'Car', 3400000, '2027-09-30')")
    # Keren Hishtalmut is funded automatically (payroll), never suggested from this split.
    db.set_setting(conn, "hishtalmut_monthly", str(500_00))
    split = planner.suggest_split(conn, 10_000_00, date(2026, 10, 17))
    alloc = planner.as_allocation(split)
    assert alloc["emergency"] == 6000_00
    assert alloc["short_term"] == 2000_00  # 24k remaining over 12 months
    assert alloc["hishtalmut"] == 0
    assert alloc["long_term"] == 2000_00
    assert sum(alloc.values()) == 10_000_00


def test_suggest_split_never_exceeds_savings(conn):
    setup(conn, emergency=0)
    alloc = planner.as_allocation(planner.suggest_split(conn, 1000_00))
    assert alloc == {**alloc, "emergency": 1000_00, "long_term": 0}


def test_required_monthly_matches_future_value_inverted():
    funded, rate, years = 1000_00, 0.06, 1
    target = projection.future_value(funded, 500_00, years, rate)
    remaining = target - funded
    payment = planner.required_monthly(remaining, years * 12, funded, rate)
    assert payment == pytest.approx(500_00, abs=1)


def test_required_monthly_without_yield_matches_flat_ceiling_division():
    assert planner.required_monthly(1000, 3, 0, None) == -(-1000 // 3)
    assert planner.required_monthly(1000, 3, 500_00, 0) == -(-1000 // 3)  # yield=0 -> same as None


def test_goal_plan_still_matches_flat_division_without_fund_history(conn):
    # Regression guard: a goal in a bucket with no priced funds (bucket_annual_yield
    # is None) must produce the exact same monthly_needed as before this feature.
    setup(conn)
    conn.execute("INSERT INTO goals (bucket, name, target_amount, target_date) VALUES "
                 "('short_term', 'Car', 5000000, '2028-09-01')")
    car = next(p for p in planner.goal_plans(conn, date(2026, 10, 17)) if p.goal["name"] == "Car")
    assert car.months_left == 23
    assert car.monthly_needed == -(-car.remaining // 23)


def test_apply_suggestion_route(client):
    client.post("/settings", data={"monthly_expenses": "10000"})
    client.post("/accounts", data={"name": "Emergency savings", "bucket": "emergency"})
    client.post(f"/session/{date.today():%Y-%m}/balances", data={f"acc_{row_id(client.db, 'accounts', 1)}": "25000"})
    client.post("/session/2026-10/plan", data={"savings_amount": "8000"})
    page = client.get("/session/2026-10").text
    assert "Suggested for your goals" in page
    client.post("/session/2026-10/apply-suggestion")
    rows = dict(client.db.execute("SELECT bucket, amount FROM allocations").fetchall())
    assert rows == {"emergency": 5000_00, "long_term": 3000_00}
    goals = client.get("/goals").text
    assert "Goal planner" not in goals  # no goals yet


def _goals(conn, rows, pace):
    setup(conn)
    for r in rows:
        conn.execute("INSERT INTO goals (bucket, name, target_amount, target_date) VALUES ('short_term', ?, ?, ?)", r)
    conn.execute("UPDATE sessions SET status = 'approved', approved_at = 'x'")
    return {p.goal["name"]: p for p in planner.goal_plans(conn, date(2026, 10, 17))}


def test_status_is_per_goal(conn, monkeypatch):
    monkeypatch.setattr(planner, "recent_monthly", lambda *a, **k: 1000_00)
    # Trip needs ~833 a month and fits; Car needs ~2,000 a month on top of that and does not.
    plans = _goals(conn, [("Trip", 20000_00, "2027-10-01"), ("Car", 25000_00, "2027-10-01")], 0)
    assert plans["Trip"].status == "on_track" and plans["Car"].status == "behind"
    car = plans["Car"]
    assert 0 < car.short < car.monthly_needed


def test_past_due_and_unreachable(conn, monkeypatch):
    monkeypatch.setattr(planner, "recent_monthly", lambda *a, **k: 1000_00)
    plans = _goals(conn, [("Old", 50000_00, "2026-01-01"), ("Huge", 300_000_00, "2027-04-01")], 0)
    assert plans["Old"].status == "past_due"
    huge = plans["Huge"]
    assert huge.status == "unreachable"
    assert huge.suggest_amount is not None and huge.suggest_amount < huge.goal["target_amount"]
    assert huge.suggest_date and huge.suggest_date > "2027-04-01"


def test_past_dated_goal_is_funded_after_current_ones(conn):
    setup(conn)  # 10,000 in short term
    conn.execute("INSERT INTO goals (bucket, name, target_amount, target_date) VALUES "
                 "('short_term', 'Holiday', 1333333, '2027-09-01')")
    funded = lambda: {p.goal["name"]: p.funded for p in planner.goal_plans(conn, date(2026, 10, 17))}
    before = funded()["Holiday"]
    conn.execute("INSERT INTO goals (bucket, name, target_amount, target_date) VALUES "
                 "('short_term', 'Stale', 500000, '2026-01-01')")
    assert funded() == {"Holiday": before, "Stale": 0}


def test_small_goal_in_an_idle_bucket_is_behind_not_unreachable(conn, monkeypatch):
    monkeypatch.setattr(planner, "recent_monthly", lambda c, b, *a: 5000_00 if b == "long_term" else 0)
    setup(conn, short=0)
    conn.execute("INSERT INTO goals (bucket, name, target_amount, target_date) VALUES "
                 "('short_term', 'Bike', 50000, '2027-04-01')")
    conn.execute("UPDATE sessions SET status = 'approved', approved_at = 'x'")
    assert planner.goal_plans(conn, date(2026, 10, 17))[0].status == "behind"


def test_suggest_split_ignores_past_due_goals(conn):
    setup(conn, emergency=36_000_00, short=0)
    conn.execute("INSERT INTO goals (bucket, name, target_amount, target_date) VALUES "
                 "('short_term', 'Stale', 500000, '2026-01-01')")
    alloc = planner.as_allocation(planner.suggest_split(conn, 10_000_00, date(2026, 10, 17)))
    assert alloc["short_term"] == 0 and alloc["long_term"] == 10_000_00
