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
    found, missing = 0, []
    for path in (Path(__file__).parent.parent / "app").glob("*.py"):
        text = path.read_text()
        for m in re.finditer(rf"INSERT(?:\s+OR\s+\w+)?\s+INTO\s+(?:{TABLES})\b", text):
            found += 1
            # the column list, then everything up to the end of the VALUES list or SELECT
            head = re.compile(r"(?:VALUES\s*\((?:new_id\(\))?|SELECT\s+(?:new_id\(\))?)").search(text, m.end())
            if not (head and "new_id()" in head.group()):
                missing.append(f"{path.name}:{text.count(chr(10), 0, m.start()) + 1}")
    assert found >= 25 and not missing, missing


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


def test_holding_ids_stay_apart_from_account_ids():
    assert db.new_id() < calculator.HOLDING_ID_OFFSET
