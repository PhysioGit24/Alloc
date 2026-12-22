"""One printable year-end summary."""
from datetime import date

from app import logic, year as year_module


def add_approved_allocation(conn, month, bucket, amount, approved_at):
    conn.execute("INSERT INTO sessions (month, savings_amount, status, created_at) VALUES (?, ?, 'draft', 'x')",
                 (month, amount))
    sid = conn.execute("SELECT id FROM sessions WHERE month = ?", (month,)).fetchone()["id"]
    conn.execute("INSERT INTO allocations (session_id, bucket, amount) VALUES (?, ?, ?)", (sid, bucket, amount))
    conn.execute("UPDATE sessions SET status = 'approved', approved_at = ? WHERE id = ?", (approved_at, sid))
    conn.commit()
    return sid


def add_account(conn, name, bucket, **kw):
    cols = {"name": name, "bucket": bucket, **kw}
    conn.execute(f"INSERT INTO accounts ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})", list(cols.values()))
    conn.commit()
    return conn.execute("SELECT id FROM accounts WHERE name = ?", (name,)).fetchone()["id"]


def enter(conn, acc_id, balance, on):
    s = logic.get_or_create_session(conn, on[:7])
    logic.save_balances(conn, s, {acc_id: balance}, "A", on_date=on)


# ---- empty state -----------------------------------------------------------------

def test_year_with_no_data_is_a_friendly_empty_state(conn):
    s = year_module.summary(conn, 2025, today=date(2026, 10, 18))
    assert s["has_data"] is False


def test_year_page_shows_empty_state(client):
    page = client.get("/year/2019").text
    assert "nothing to summarize yet" in page


# ---- totals match allocations ----------------------------------------------------

def test_yearly_allocations_totals_match_what_was_approved(conn):
    add_approved_allocation(conn, "2025-01", "long_term", 1000_00, "2025-01-15T00:00:00")
    add_approved_allocation(conn, "2025-02", "short_term", 500_00, "2025-02-15T00:00:00")
    add_approved_allocation(conn, "2026-01", "long_term", 999_00, "2026-01-15T00:00:00")  # a different year
    alloc = year_module.yearly_allocations(conn, 2025)
    assert alloc["total"] == 1500_00
    assert alloc["by_bucket"] == {"long_term": 1000_00, "short_term": 500_00}
    assert alloc["by_month"] == {"2025-01": 1000_00, "2025-02": 500_00}


def test_summary_total_saved_matches_allocations(conn):
    add_approved_allocation(conn, "2025-01", "long_term", 1000_00, "2025-01-15T00:00:00")
    s = year_module.summary(conn, 2025, today=date(2026, 1, 1))
    assert s["has_data"] is True
    assert s["alloc"]["total"] == 1000_00


# ---- net worth at a date ----------------------------------------------------------

def test_net_worth_at_uses_the_latest_snapshot_no_later_than_the_date(conn):
    acc = add_account(conn, "Bank", "short_term")
    enter(conn, acc, 100_00, "2025-06-01")
    enter(conn, acc, 200_00, "2025-12-01")
    assert year_module.net_worth_at(conn, "2025-09-01")["savings"] == 100_00
    assert year_module.net_worth_at(conn, "2025-12-31")["savings"] == 200_00
    assert year_module.net_worth_at(conn, "2025-01-01")["savings"] == 0


# ---- checklist saves and reloads --------------------------------------------------

def test_checklist_state_saves_and_reloads(conn):
    assert year_module.checklist_state(conn, 2025) == set()
    year_module.save_checklist(conn, 2025, {"donations", "annual_reports"})
    assert year_module.checklist_state(conn, 2025) == {"donations", "annual_reports"}
    # A second year's checklist is independent.
    assert year_module.checklist_state(conn, 2024) == set()


def test_checklist_ignores_unknown_keys(conn):
    year_module.save_checklist(conn, 2025, {"donations", "not_a_real_item"})
    assert year_module.checklist_state(conn, 2025) == {"donations"}


def test_year_checklist_route_saves_and_reloads(client):
    r = client.post("/year/2025/checklist", data={"item_donations": "1", "item_academic_credit": "1"})
    assert r.status_code == 200
    page = client.get("/year/2025").text
    assert page.count("checked") == 2


def test_year_shows_money_taken_out_and_rates_the_net(client):
    conn = client.db
    sid = add_approved_allocation(conn, "2025-01", "long_term", 1000_00, "2025-01-15T00:00:00")
    conn.execute("INSERT INTO sessions (month, savings_amount, status, created_at) VALUES ('2025-02', 0, 'draft', 'x')")
    sid = conn.execute("SELECT id FROM sessions WHERE month = '2025-02'").fetchone()[0]
    conn.execute("INSERT INTO withdrawals (session_id, bucket, amount, created_at) VALUES (?, 'long_term', 40000, 'x')", (sid,))
    conn.execute("UPDATE sessions SET status = 'approved' WHERE id = ?", (sid,))
    conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('income_2025', '1000000')")
    conn.commit()
    page = client.get("/year/2025").text
    assert "Taken out: \u2066₪400\u2069" in page and "<strong>6.0%</strong>" in page
