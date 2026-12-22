"""Retirement income comes in two parts: an annuity from pension and Hishtalmut, and a
withdrawal rate on liquid savings."""
from app import db, logic, projection


def test_retirement_income_parts_add_up(conn):
    ids = {}
    for bucket in ("pension", "hishtalmut", "long_term"):
        ids[bucket] = conn.execute("INSERT INTO accounts (name, bucket) VALUES (?, ?)", (bucket, bucket)).lastrowid
    s = logic.get_or_create_session(conn, "2026-10")
    logic.save_balances(conn, s, {ids["pension"]: 300_000_00, ids["hishtalmut"]: 100_000_00,
                                  ids["long_term"]: 600_000_00}, "A", on_date="2026-10-01")
    db.set_setting(conn, "years_to_retirement", "0")  # no growth, so the balances are today's
    db.set_setting(conn, "pension_conversion_factor", "200")
    for row in projection.retirement(conn)["scenarios"]:
        assert row["total"] == row["pension_income"] + row["savings_income"]
        assert row["pension_income"] == 400_000_00 // 200
        assert row["savings_income"] == 600_000_00 * 4 // 100 // 12
