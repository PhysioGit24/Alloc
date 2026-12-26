"""Chart numbers (history.timeline and friends) and chart drawing (charts.py)."""
from datetime import date, timedelta

import pytest

from app import history, projection, year
from app.charts import band_chart, pie_chart, short_money, year_bars


def account(conn, name, bucket="long_term", active=1):
    return conn.execute("INSERT INTO accounts (name, bucket, active) VALUES (?, ?, ?)", (name, bucket, active)).lastrowid


def holding(conn, acc, name):
    return conn.execute("INSERT INTO holdings (account_id, name) VALUES (?, ?)", (acc, name)).lastrowid


def snap(conn, acc, day, balance, kind="entered", holding_id=None):
    conn.execute("INSERT INTO snapshots (account_id, holding_id, date, balance, kind, created_at) VALUES (?, ?, ?, ?, ?, 'x')",
                 (acc, holding_id, day, balance, kind))


# ---- the past is counted the way today is --------------------------------------

def test_split_account_is_not_counted_twice(conn):
    """An account's old overall balance stops counting once it is split into holdings."""
    ira, fund = account(conn, "IRA"), account(conn, "Fund")
    inner = holding(conn, ira, "Inner fund")
    snap(conn, ira, "2026-10-01", 1000)
    snap(conn, ira, "2026-10-10", 0, holding_id=inner)
    snap(conn, ira, "2026-10-11", 1000)  # a later overall balance must not bring it back
    snap(conn, fund, "2026-10-10", 900)
    assert history.timeline(conn) == [("2026-10-01", 1000), ("2026-10-10", 900)]


def test_history_matches_today_when_holdings_have_no_balance(conn):
    ira, fund = account(conn, "IRA"), account(conn, "Fund")
    holding(conn, ira, "Inner fund")
    snap(conn, ira, "2026-10-19", 1000)
    snap(conn, fund, "2026-10-19", 900)
    hist = projection.value_history(conn, today=date(2026, 12, 12))
    assert hist == [("2026-10-19", 900), ("2026-12-12", 900)]
    assert year.savings_at(conn, "2026-12-12") == 900


def test_several_holdings_add_up(conn):
    acc = account(conn, "Multi")
    a, b = holding(conn, acc, "A"), holding(conn, acc, "B")
    snap(conn, acc, "2026-10-01", 100, holding_id=a)
    snap(conn, acc, "2026-10-01", 200, holding_id=b)
    snap(conn, acc, "2026-10-05", 250, holding_id=b)
    assert history.timeline(conn) == [("2026-10-01", 300), ("2026-10-05", 350)]


def test_inactive_accounts_are_left_out(conn):
    snap(conn, account(conn, "Closed", active=0), "2026-10-01", 500)
    snap(conn, account(conn, "Open"), "2026-10-01", 100)
    assert history.timeline(conn) == [("2026-10-01", 100)]


def test_line_starts_once_the_first_accounts_are_all_in(conn):
    a, b, later = account(conn, "A"), account(conn, "B"), account(conn, "Later")
    snap(conn, a, "2026-10-17", 100)
    snap(conn, b, "2026-10-19", 900)
    snap(conn, later, "2026-11-20", 50)
    assert history.timeline(conn, skip_setup=True) == [("2026-10-19", 1000), ("2026-11-20", 1050)]


def test_thin_keeps_both_ends():
    days = [((date(2024, 1, 1) + timedelta(days=i)).isoformat(), i) for i in range(800)]
    out = history.thin(days)
    assert out[0] == days[0] and out[-1] == days[-1] and len(out) < 130
    assert history.thin(days[:300]) == days[:300]


# ---- "+₪X today" is only said about today --------------------------------------

def test_change_across_a_gap_names_the_day_it_starts_from():
    assert history.changes([("2026-10-19", 1000)], 1200, date(2026, 12, 12)) == [
        {"label": None, "since": "2026-10-19", "amount": 200}]


def test_changes_today_and_this_month():
    points = [("2026-11-30", 1000), ("2026-12-11", 1100)]
    assert [(c["label"], c["amount"]) for c in history.changes(points, 1150, date(2026, 12, 12))] == [
        ("today", 50), ("this month", 150)]


def test_net_worth_history_includes_assets_and_debts(conn):
    snap(conn, account(conn, "Bank"), "2026-10-01", 1000)
    conn.execute("INSERT INTO net_items (id, name, kind) VALUES (1, 'Car', 'asset'), (2, 'Loan', 'liability')")
    conn.execute("INSERT INTO net_values (item_id, date, value, created_at) VALUES (1, '2026-10-05', 500, 'x'), (2, '2026-10-08', 200, 'x')")
    assert projection.net_worth_history(conn, 1300, today=date(2026, 10, 9)) == [
        ("2026-10-01", 1000), ("2026-10-05", 1500), ("2026-10-08", 1300), ("2026-10-09", 1300)]


# ---- drawing -------------------------------------------------------------------

def xs(chart):
    return [p["x"] for p in chart["points"]]


def test_points_sit_at_their_real_dates_and_gaps_are_dashed():
    chart = band_chart({"Savings": [("2026-10-01", 100), ("2026-10-11", 110), ("2026-12-10", 120)]})
    a, b, c = xs(chart)
    assert (b - a) / (c - a) == pytest.approx(10 / 70, abs=0.01)
    line = chart["series"][0]
    assert len(line["runs"]) == 1 and len(line["gaps"]) == 1 and chart["has_gap"]


def test_axis_has_amounts_and_starts_at_zero_only_when_that_is_honest():
    near = band_chart({"S": [("2026-10-01", 740_000_00), ("2026-10-05", 760_000_00)]})
    assert near["y_ticks"][0]["label"] == "₪740K" and near["area"] is None
    wide = band_chart({"S": [("2026-10-01", 100_000_00), ("2026-10-05", 760_000_00)]})
    assert wide["y_ticks"][0]["label"] == "₪0" and wide["area"]


def test_nothing_to_draw_when_everything_is_zero():
    assert band_chart({"S": [("0", 0), ("30", 0)]}) is None


def test_first_day_is_a_flat_line():
    chart = band_chart({"S": [("2026-10-01", 500)] * 2})
    assert chart["x_ticks"][0]["label"] == "Today" and len(chart["points"]) == 2


def test_short_money():
    assert short_money(742_000_00, 1_000_00) == "₪742K"
    assert short_money(2_500_000_00, 500_000_00) == "₪2.5M"
    assert short_money(0, 100) == "₪0"
    assert short_money(-5_000_00, 5_000_00) == "−₪5K"


def test_year_bars_always_show_twelve_months():
    chart = year_bars(2026, {"2026-10": 2_000_00})
    assert len(chart["bars"]) == 12 and sum(1 for b in chart["bars"] if b["h"]) == 1
    assert year_bars(2026, {}) is None


def test_pie_puts_untagged_last_in_gray():
    chart = pie_chart([("Untagged", "", 700), ("Gold", "", 100), ("US tech", "", 200)])
    assert [s["label"] for s in chart["slices"]] == ["US tech", "Gold", "Untagged"]
    assert chart["slices"][-1]["color"] == "none"


# ---- pages ---------------------------------------------------------------------

def test_overview_shows_no_false_drop(client):
    """Regression: an old IRA total plus the same money entered fund by fund read as a loss "today"."""
    db = client.db
    ira, fund = account(db, "IRA"), account(db, "Fund")
    holding(db, ira, "Inner fund")
    long_ago = (date.today() - timedelta(days=54)).isoformat()
    snap(db, ira, long_ago, 75_000_00)
    snap(db, fund, long_ago, 70_000_00)
    db.commit()
    page = client.get("/").text
    assert "₪70,000" in page and "−₪" not in page and "75,000" not in page


def test_empty_projection_explains_itself(client):
    client.post("/settings", data={"years_to_retirement": "30"})
    page = client.get("/?range=retire").text
    assert "<figure" not in page and "pension fund" in page


def test_swapping_funds_is_not_a_gain(client):
    """The IRA was cleared and entered again from the broker's app: the past must keep the old funds."""
    db = client.db
    old = account(db, "Old")
    snap(db, old, "2026-10-19", 88_000_00)
    db.commit()
    put = lambda acc, field, value: client.post(f"/accounts/{acc}/set", data={"field": field, "value": value})
    put(old, "active", "0")
    new = account(db, "New")
    today = date.today().isoformat()
    snap(db, new, today, 82_000_00)
    db.commit()
    assert history.timeline(db) == [("2026-10-19", 88_000_00), (today, 82_000_00)]
    put(old, "active", "1")  # brought back with the balance it had
    assert history.timeline(db)[-1] == (today, 170_000_00)


# ---- Today's map and the holdings sparklines -----------------------------------

def test_treemap_tiles_fill_the_box_in_proportion():
    from app.charts import treemap
    tiles = treemap([("a", 50), ("b", 25), ("c", 15), ("d", 10), ("zero", 0)], 300, 200)
    assert [t["key"] for t in tiles] == ["a", "b", "c", "d"]  # biggest first, empty ones left out
    for t in tiles:
        assert t["x"] >= -1e-6 and t["y"] >= -1e-6
        assert t["x"] + t["w"] <= 300 + 1e-6 and t["y"] + t["h"] <= 200 + 1e-6
    areas = {t["key"]: t["w"] * t["h"] for t in tiles}
    assert abs(sum(areas.values()) - 300 * 200) < 1e-3
    assert abs(areas["a"] / areas["d"] - 5) < 1e-6
    assert treemap([], 300, 200) == [] and treemap([("x", 0)], 300, 200) == []


def test_sparkline_runs_low_to_high_inside_its_box():
    from app.charts import sparkline
    pts = [tuple(map(float, p.split(","))) for p in sparkline([1, 3, 2], 64, 24).split()]
    assert [x for x, _ in pts] == [0, 32, 64]
    assert pts[1][1] < pts[2][1] < pts[0][1]  # higher value = higher on screen = smaller y
    assert all(0 <= y <= 24 for _, y in pts)
    assert sparkline([5], 64, 24) == "" and sparkline([2, 2], 64, 24)  # flat line still draws
