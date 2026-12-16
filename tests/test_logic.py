import re
import sqlite3

import pytest

from app import logic, main


def add_account(conn, name, bucket):
    conn.execute("INSERT INTO accounts (name, bucket) VALUES (?, ?)", (name, bucket))
    conn.commit()
    return conn.execute("SELECT id FROM accounts WHERE name = ?", (name,)).fetchone()["id"]


def test_money_round_trip():
    assert logic.parse_money("12,345.6") == 1234560
    assert logic.parse_money("") == 0
    assert logic.fmt_money(1234560) == "\u2066₪12,346\u2069"


def test_amounts_and_changes_keep_their_sign_on_the_left():
    assert logic.fmt_money(-50000) == "\u2066−₪500\u2069"
    assert logic.fmt_money(50000, sign=True) == "\u2066+₪500\u2069"
    assert logic.fmt_money(-40, sign=True) == "\u2066+₪0\u2069"  # rounds to nothing, so no minus
    assert logic.fmt_pct(-1.04) == "\u2066−1.0%\u2069" and logic.fmt_pct(2.5) == "\u2066+2.5%\u2069"
    assert logic.fmt_pct(None) == "—"


def test_an_amount_copied_from_a_page_can_be_typed_back():
    shown = logic.fmt_money(123400)
    assert logic.parse_money(shown) == 123400 and logic.parse_number(shown) == 1234
    assert re.fullmatch(re.search(r'pattern="([^"]*)"', main.MONEY_RULE).group(1), shown)  # the browser's check too
    with pytest.raises(ValueError):
        logic.parse_money("-5")


def test_emergency_status(conn):
    from app import db
    db.set_setting(conn, "monthly_expenses", str(10_000_00))
    s = logic.emergency_status(conn, 25_000_00)
    assert s["state"] == "below" and round(s["months"], 1) == 2.5
    assert s["shortfall"] == 5_000_00
    assert logic.emergency_status(conn, 35_000_00)["state"] == "ok"
    assert logic.emergency_status(conn, 50_000_00)["state"] == "above"


def test_snapshots_are_append_only(conn):
    acc = add_account(conn, "Bank", "short_term")
    session = logic.get_or_create_session(conn, "2026-10")
    logic.save_balances(conn, session, {acc: 100}, "Alex")
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("UPDATE snapshots SET balance = 5")
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("DELETE FROM snapshots")


def test_plan_must_add_up(conn):
    session = logic.get_or_create_session(conn, "2026-10")
    with pytest.raises(ValueError):
        logic.save_plan(conn, session, 1000, {"long_term": 900}, {}, "", "Alex")


def test_month_locks_after_both_approve(conn):
    conn.execute("INSERT INTO users (name, created_at) VALUES ('A', 'x'), ('B', 'x')")
    acc = add_account(conn, "Fund", "long_term")
    session = logic.get_or_create_session(conn, "2026-10")
    logic.save_balances(conn, session, {acc: 500_00}, "A")
    logic.save_plan(conn, session, 3000_00, {"long_term": 2000_00, "emergency": 1000_00}, {}, "", "A")
    assert logic.approve(conn, session, 1, "A") is False
    session = logic.get_or_create_session(conn, "2026-10")
    assert logic.approve(conn, session, 2, "B") is True
    session = logic.get_or_create_session(conn, "2026-10")
    assert session["status"] == "approved"
    with pytest.raises(logic.LockedError):
        logic.save_plan(conn, session, 1, {"long_term": 1}, {}, "", "A")
    # The database itself refuses changes too, even bypassing the app.
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("UPDATE sessions SET savings_amount = 1 WHERE id = ?", (session["id"],))
    transfers = conn.execute("SELECT description, amount FROM transfers ORDER BY id").fetchall()
    assert [(t["description"], t["amount"]) for t in transfers] == [
        ("Move to Emergency fund", 1000_00),
        ("Invest in Long-term savings", 2000_00),
    ]


def test_edit_resets_approvals(conn):
    conn.execute("INSERT INTO users (name, created_at) VALUES ('A', 'x'), ('B', 'x')")
    session = logic.get_or_create_session(conn, "2026-10")
    logic.save_plan(conn, session, 100, {"long_term": 100}, {}, "", "A")
    logic.approve(conn, session, 1, "A")
    logic.save_plan(conn, session, 200, {"long_term": 200}, {}, "", "B")
    assert logic.approvers(conn, session["id"]) == []


def test_saving_the_same_plan_keeps_approvals(conn):
    conn.execute("INSERT INTO users (name, created_at) VALUES ('A', 'x'), ('B', 'x')")
    session = logic.get_or_create_session(conn, "2026-10")
    logic.save_plan(conn, session, 100, {"long_term": 100}, {}, "note", "A")
    logic.approve(conn, session, 1, "A")
    logic.save_plan(conn, session, 100, {"long_term": 100, "short_term": 0}, {}, "note", "B")
    assert logic.approvers(conn, session["id"]) == ["A"]
    logic.save_plan(conn, session, 100, {"long_term": 60, "short_term": 40}, {}, "note", "B")
    assert logic.approvers(conn, session["id"]) == []


def test_bucket_summary_uses_latest_snapshot(conn):
    acc = add_account(conn, "Hishtalmut", "hishtalmut")
    s1 = logic.get_or_create_session(conn, "2026-09")
    logic.save_balances(conn, s1, {acc: 100_00}, "A", on_date="2026-09-30")
    s2 = logic.get_or_create_session(conn, "2026-10")
    logic.save_balances(conn, s2, {acc: 150_00}, "A", on_date="2026-10-31")
    h = next(s for s in logic.bucket_summaries(conn) if s.key == "hishtalmut")
    assert h.balance == 150_00 and h.last_updated == "2026-10-31"


def test_infinity_is_not_an_amount():
    import pytest
    for text in ("inf", "1e400", "nan"):
        with pytest.raises(ValueError):
            logic.parse_money(text)
