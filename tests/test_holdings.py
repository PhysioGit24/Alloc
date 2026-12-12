"""An account can hold several funds, each priced and targeted independently."""
from app import estimates, logic, portfolio as pm
from app.main import pie_chart


def test_pie_chart_single_slice_is_a_full_circle():
    chart = pie_chart([("Only Fund", "ABC", 100_00)])
    assert chart["slices"][0]["pct"] == 100.0
    assert chart["slices"][0]["path"].count("A ") == 2  # drawn in two arcs, not a degenerate one


def test_pie_chart_proportions_and_colors():
    chart = pie_chart([("A", "AAA", 60_00), ("B", "BBB", 40_00)])
    pcts = {s["label"]: s["pct"] for s in chart["slices"]}
    assert pcts == {"A": 60.0, "B": 40.0}
    assert {s["color"] for s in chart["slices"]} == {0, 1}  # fixed order, never cycled for just 2


def test_pie_chart_folds_excess_into_other():
    items = [(f"Fund {i}", f"T{i}", 10_00) for i in range(10)]
    chart = pie_chart(items)
    assert len(chart["slices"]) == 8  # PIE_COLORS
    assert chart["slices"][-1]["label"] == "Other"
    assert chart["slices"][-1]["value"] == 30_00  # the 3 smallest folded together


def test_pie_chart_empty_is_none():
    assert pie_chart([]) is None
    assert pie_chart([("Zero", "Z", 0)]) is None


def add_account(conn, name, bucket, **kw):
    cols = {"name": name, "bucket": bucket, **kw}
    conn.execute(f"INSERT INTO accounts ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})", list(cols.values()))
    conn.commit()
    return conn.execute("SELECT id FROM accounts WHERE name = ?", (name,)).fetchone()["id"]


def add_holding(conn, account_id, name, **kw):
    cols = {"account_id": account_id, "name": name, **kw}
    conn.execute(f"INSERT INTO holdings ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})", list(cols.values()))
    conn.commit()
    return conn.execute("SELECT id FROM holdings WHERE account_id = ? AND name = ?", (account_id, name)).fetchone()["id"]


def enter_holding(conn, holding_id, balance, on):
    acc_id = conn.execute("SELECT account_id FROM holdings WHERE id = ?", (holding_id,)).fetchone()["account_id"]
    s = logic.get_or_create_session(conn, on[:7])
    logic.save_balances(conn, s, {holding_id: balance}, "A", on_date=on, holdings=True)


def test_account_balance_is_the_sum_of_its_holdings(conn):
    acc = add_account(conn, "Example Brokerage", "long_term")
    h1 = add_holding(conn, acc, "S&P 500", target_pct=60)
    h2 = add_holding(conn, acc, "Bonds", target_pct=40)
    enter_holding(conn, h1, 60_000_00, "2026-10-01")
    enter_holding(conn, h2, 40_000_00, "2026-10-01")
    latest = logic.latest_balances(conn)
    assert latest[acc]["balance"] == 100_000_00
    summary = next(s for s in logic.bucket_summaries(conn) if s.key == "long_term")
    assert summary.balance == 100_000_00


def test_holdings_are_priced_independently(conn):
    acc = add_account(conn, "Example Brokerage", "long_term")
    h1 = add_holding(conn, acc, "S&P 500", target_pct=60, price_source="gemelnet", symbol="1")
    h2 = add_holding(conn, acc, "Bonds", target_pct=40)
    enter_holding(conn, h1, 60_000_00, "2026-09-30")
    enter_holding(conn, h2, 40_000_00, "2026-09-30")
    conn.execute("INSERT INTO market_data VALUES ('gemelnet', '1', '2026-10', 'monthly_return', 5.0, '', 'x')")

    values = estimates.current_values(conn)
    # S&P 500 holding grew 5%; Bonds holding is untouched; the account sums both.
    assert values[acc] == (round(60_000_00 * 1.05) + 40_000_00, True)


def test_calculator_sees_each_holding_as_its_own_fund(conn):
    acc = add_account(conn, "Example Brokerage", "long_term")
    h1 = add_holding(conn, acc, "S&P 500", target_pct=60, unit_price=100_00)
    h2 = add_holding(conn, acc, "Bonds", target_pct=40, unit_price=50_00)
    enter_holding(conn, h1, 60_000_00, "2026-10-01")
    enter_holding(conn, h2, 40_000_00, "2026-10-01")

    funds = pm.funds(conn, "long_term")
    assert {f.real_id for f in funds} == {h1, h2}
    assert all(f.kind == "holding" for f in funds)
    assert {f.name for f in funds} == {"Example Brokerage – S&P 500", "Example Brokerage – Bonds"}

    result = pm.calculate(conn, "long_term", 10_000_00)
    assert result.plans  # a real buy plan, not the "set a target" message


def test_holding_ids_never_collide_with_account_ids(conn):
    """A holding and an unrelated account can share the same numeric id; the
    calculator must still treat them as distinct funds."""
    acc1 = add_account(conn, "Plain Fund", "long_term", target_pct=100, unit_price=10_00)
    conn.execute("INSERT INTO snapshots (account_id, date, balance, kind, created_at) VALUES (?, '2026-10-01', 500000, 'entered', 'x')", (acc1,))
    acc2 = add_account(conn, "Brokerage", "short_term")
    h1 = add_holding(conn, acc2, "Short Fund", target_pct=100, unit_price=5_00)
    enter_holding(conn, h1, 300000, "2026-10-01")
    assert acc1 == h1  # same raw id in two different tables, by construction of this test

    long_funds = pm.funds(conn, "long_term")
    short_funds = pm.funds(conn, "short_term")
    assert long_funds[0].real_id == acc1 and long_funds[0].kind == "account"
    assert short_funds[0].real_id == h1 and short_funds[0].kind == "holding"
    assert long_funds[0].account_id != short_funds[0].account_id  # the offset keeps them apart


def test_a_holdings_own_page_saves_its_balance_and_target(client):
    db = client.db
    acc = add_account(db, "Example Brokerage", "long_term")
    hold = add_holding(db, acc, "S&P 500", target_pct=60, unit_price=100_00)
    add_holding(db, acc, "Bonds", target_pct=40, unit_price=50_00)
    db.commit()
    client.post(f"/accounts/holdings/{hold}", data={"name": "S&P 500", "balance": "60000", "target_pct": "65", "full_form": "1"})
    page = client.get("/accounts").text
    assert "S&amp;P 500" in page and "Bonds" in page and "₪60,000" in page
    assert db.execute("SELECT target_pct FROM holdings WHERE id = ?", (hold,)).fetchone()["target_pct"] == 65.0
