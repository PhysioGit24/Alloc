import re
from argparse import Namespace
from pathlib import Path

from app import calculator, cli, db

TABLES = ("users|credentials|accounts|holdings|trades|goals|sessions|withdrawals|snapshots|transfers|alerts|"
          "net_items|net_values|audit_log")


def test_new_ids_grow():
    ids = [db.new_id() for _ in range(1000)]
    assert ids[0] > 10**9
    assert all(a < b for a, b in zip(ids, ids[1:]))


def test_new_ids_fit_javascript():
    assert all(db.new_id() < 2**53 for _ in range(1000))


def test_new_ids_unique_in_burst():
    assert len({db.new_id() for _ in range(10_000)}) == 10_000


def test_every_insert_uses_new_id():
    root = Path(__file__).parent.parent
    found, missing = 0, []
    for path in [*(root / "app").rglob("*.py"), *(root / "scripts").glob("*.py")]:
        text = path.read_text()
        statements = list(re.finditer(r"(?:INSERT(?:\s+OR\s+\w+)?|REPLACE)\s+INTO\s+(\w+)", text, re.I))
        ends = [m.start() for m in statements[1:]] + [len(text)]
        for m, end in zip(statements, ends):
            if not re.fullmatch(TABLES, m[1], re.I):
                continue
            found += 1
            if "new_id()" not in text[m.end():end]:
                missing.append(f"{path.name}:{text.count(chr(10), 0, m.start()) + 1}")
    assert found >= 29 and not missing, missing


def test_old_rows_kept(conn, tmp_path):
    conn.execute("INSERT INTO accounts (id, name, bucket) VALUES (1, 'Old', 'emergency')")
    conn.commit()
    db.init(conn)  # the upgrade: its backfills run before the comparison
    before = dict(conn.execute("SELECT * FROM accounts WHERE id = 1").fetchone())
    csv = tmp_path / "balances.csv"
    csv.write_text("date,account,bucket,balance\n2026-01-01,New,emergency,5\n")
    cli.cmd_import_csv(conn, Namespace(path=str(csv)))
    assert dict(conn.execute("SELECT * FROM accounts WHERE id = 1").fetchone()) == before
    assert conn.execute("SELECT id FROM accounts WHERE name = 'New'").fetchone()["id"] > 1


def test_sql_new_id(conn):
    assert conn.execute("SELECT new_id()").fetchone()[0] > 10**9


def test_new_ids_stay_above_existing_rows(conn, monkeypatch):
    monkeypatch.setattr(db, "_last_id", 0)  # a fresh process; restored so later tests get ordinary IDs
    conn.execute("INSERT INTO accounts (id, name, bucket) VALUES (?, 'Ahead', 'emergency')", (2**52,))
    conn.commit()
    db.init(conn)
    assert db.new_id() > 2**52


def test_holding_ids_stay_apart_from_account_ids():
    assert db.new_id() < calculator.HOLDING_ID_OFFSET
