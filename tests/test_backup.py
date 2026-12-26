import shutil
import sqlite3
from datetime import date, timedelta

import pytest

from app import backup, db

DAMAGED = "This file is damaged, so nothing was loaded."
FOREIGN = "This isn't an Alloc backup."
NEWER = "This backup was made by a newer version of Alloc. Update Alloc first, then try again."


def _fill(conn):
    with db.transaction(conn):
        conn.execute("INSERT INTO users (name, created_at) VALUES ('Alex', 'x')")
        conn.execute("INSERT INTO accounts (id, name, bucket) VALUES (1, 'Secret fund', 'emergency')")
        conn.executemany("INSERT INTO snapshots (id, account_id, date, balance, created_at) "
                         "VALUES (new_id(), 1, '2026-01-01', ?, 'x')", [(n,) for n in range(2000)])


def test_a_copy_has_every_row_and_is_private(conn, tmp_path):
    _fill(conn)
    dest = tmp_path / "copy.db"
    counts = backup.copy(conn, dest)
    assert counts["snapshots"] == 2000 and counts["users"] == 1 and counts["accounts"] == 1
    for table, n in counts.items():
        assert conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == n
    assert dest.stat().st_mode & 0o777 == 0o600
    assert backup.check(dest) == counts
    assert [p.name for p in tmp_path.glob("*copy.db*")] == ["copy.db"]


def test_a_failed_copy_keeps_the_old_one(conn, tmp_path, monkeypatch):
    dest = tmp_path / "out" / "copy.db"
    dest.parent.mkdir()
    dest.write_bytes(b"old")

    def broken(path):
        raise backup.BackupError(DAMAGED)

    monkeypatch.setattr(backup, "check", broken)
    with pytest.raises(backup.BackupError):
        backup.copy(conn, dest)
    assert dest.read_bytes() == b"old" and list(dest.parent.iterdir()) == [dest]


def _sql(statement):
    def change(path):
        other = sqlite3.connect(path)
        other.execute(statement)
        other.commit()
        other.close()
    return change


def _overwrite(path):
    data = bytearray(path.read_bytes())
    quarter = len(data) // 4
    data[quarter:3 * quarter] = b"\xab" * (2 * quarter)
    path.write_bytes(data)


def _another_app(path):
    path.unlink()
    _sql("CREATE TABLE notes (t TEXT)")(path)


@pytest.mark.parametrize("damage, message", [
    (lambda p: p.write_bytes(p.read_bytes()[:p.stat().st_size // 2]), DAMAGED),
    (_overwrite, DAMAGED),
    (lambda p: p.write_text("date,balance\n"), FOREIGN),
    (lambda p: p.write_bytes(b""), FOREIGN),
    (_another_app, FOREIGN),
    (_sql("PRAGMA user_version = 2"), NEWER),
    (_sql("ALTER TABLE accounts ADD COLUMN from_the_future TEXT"), NEWER),
    (_sql("CREATE INDEX from_the_future ON accounts(name)"), NEWER),
], ids=["truncated", "overwritten", "text", "empty", "another_app", "version", "column", "index"])
def test_check_refuses(conn, tmp_path, damage, message):
    _fill(conn)
    path = tmp_path / "copy.db"
    backup.copy(conn, path)
    damage(path)
    before = path.read_bytes()
    with pytest.raises(backup.BackupError) as err:
        backup.check(path)
    assert str(err.value) == message and path.read_bytes() == before


def test_check_reads_a_raw_copy_of_a_live_database(conn, tmp_path):
    _fill(conn)
    raw = tmp_path / "raw.db"
    shutil.copy(tmp_path / "t.db", raw)
    shutil.copy(tmp_path / "t.db-wal", tmp_path / "raw.db-wal")
    before = raw.read_bytes()
    assert backup.check(raw)["snapshots"] == 2000 and raw.read_bytes() == before


def test_an_older_backup_is_accepted(conn, tmp_path):
    path = tmp_path / "copy.db"
    backup.copy(conn, path)
    _sql("PRAGMA user_version = 0")(path)
    _sql("DROP TABLE net_values")(path)
    assert backup.check(path)["users"] == 0
    assert conn.execute("PRAGMA user_version").fetchone()[0] == db.SCHEMA_VERSION


def test_keep():
    end = date(2026, 12, 26)
    days = [end - timedelta(days=n) for n in range(400)]
    months = [(12, 26), (11, 30), (10, 31), (9, 30), (8, 31), (7, 31), (6, 30), (5, 31), (4, 30), (3, 31), (2, 28), (1, 31)]
    assert backup.keep(days) == ({end - timedelta(days=n) for n in range(7)}
                                 | {date(2026, 12, 13), date(2026, 12, 6)}
                                 | {date(2026, m, d) for m, d in months})
    quarterly = [date(y, m, 3) for y in range(2022, 2027) for m in (1, 4, 7, 10)]
    assert backup.keep(quarterly) == set(quarterly[-12:])
    assert backup.keep([end]) == {end} and backup.keep([]) == set()
