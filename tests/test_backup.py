import re
import shutil
import sqlite3
from datetime import date, timedelta

import pytest

from app import alerts, backup, db, i18n, jobs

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


# Task 2: the daily copy and its alerts

def _clock(monkeypatch, day):
    monkeypatch.setattr(backup, "now", lambda: f"{day}T10:00:00+00:00")


def _copies():
    return sorted(p.name for p in backup.folder().glob("*"))


def _backup_alerts(conn, today):
    return {k: m for k, (_, m) in alerts.evaluate(conn, today).items() if k.startswith("backup:")}


def test_one_copy_a_day(conn, monkeypatch):
    _clock(monkeypatch, "2026-03-01")
    assert backup.run_daily(conn) is False  # good, and nothing had failed
    assert backup.last_good(conn) == "2026-03-01T10:00:00+00:00"
    made = (backup.folder() / "alloc-2026-03-01.db").stat().st_mtime_ns
    assert backup.run_daily(conn) is False
    assert _copies() == ["alloc-2026-03-01.db"]
    assert (backup.folder() / "alloc-2026-03-01.db").stat().st_mtime_ns == made


def test_retention_leaves_other_files_alone(conn, monkeypatch):
    backup.folder().mkdir()
    for name in ["finance.db", "alloc-notes.db"] + [f"alloc-2025-01-{d:02d}.db" for d in range(1, 21)]:
        (backup.folder() / name).write_bytes(b"x")
    _clock(monkeypatch, "2026-03-01")
    backup.run_daily(conn)
    left = _copies()
    assert "finance.db" in left and "alloc-notes.db" in left and "alloc-2026-03-01.db" in left
    assert "alloc-2025-01-01.db" not in left and len(left) < 15


def _no_fetching(monkeypatch):
    priced = []
    for name in ("update_fx", "update_cpi", "update_fund_list", "update_tracks", "update_purchase_rates"):
        monkeypatch.setattr(jobs, name, lambda *a, **k: None)
    monkeypatch.setattr(jobs.funds_list, "refresh_fees", lambda c: None)
    monkeypatch.setattr(jobs, "update_accounts", lambda *a: priced.append(1))
    return priced


def test_a_failed_copy_alerts_and_clears(conn, monkeypatch, capsys):
    priced = _no_fetching(monkeypatch)
    _fill(conn)
    _clock(monkeypatch, "2026-03-01")
    jobs.daily(conn)
    good = backup.folder() / "alloc-2026-03-01.db"
    _clock(monkeypatch, "2026-03-02")
    sound = backup.check

    def broken(path):
        raise backup.BackupError(f"{path} Secret fund")

    monkeypatch.setattr(backup, "check", broken)
    jobs.daily(conn, True)
    assert len(priced) == 2 and good.exists() and _copies() == [good.name]
    assert conn.execute("SELECT 1 FROM alerts WHERE key = 'backup:failed' AND resolved_at IS NULL").fetchone()
    assert backup.last_good(conn).startswith("2026-03-01")
    out = capsys.readouterr()
    assert "backup failed: BackupError" in out.err and "Secret" not in out.out + out.err
    monkeypatch.setattr(backup, "check", sound)
    assert backup.run_daily(conn) is True  # tried again the same day, and it changed to good
    assert "backup:failed" not in _backup_alerts(conn, date(2026, 3, 2))


def test_a_change_of_outcome_reaches_the_alerts_on_a_quiet_run(conn, monkeypatch):
    applied = []
    _no_fetching(monkeypatch)
    monkeypatch.setattr(jobs, "_apply", lambda c, full, push: applied.append(full))
    monkeypatch.setattr(jobs, "_ok_since", lambda c, day: set())
    with db.transaction(conn):
        db.set_setting(conn, "full_run_day", db.now()[:10])
    jobs.daily(conn)
    assert applied == []
    monkeypatch.setattr(backup, "run_daily", lambda c: True)
    jobs.daily(conn)
    assert applied == [False]


def test_old_or_missing_backup(conn, monkeypatch):
    today = date(2026, 3, 10)
    assert _backup_alerts(conn, today) == {}  # a new app
    with db.transaction(conn):
        conn.execute("INSERT INTO users (name, created_at) VALUES ('Alex', '2026-03-08T10:00:00+00:00')")
    assert _backup_alerts(conn, today) == {}
    assert _backup_alerts(conn, today + timedelta(days=1)) == {"backup:old": "There is no backup yet."}
    with db.transaction(conn):
        db.set_setting(conn, "backup_last_ok", "2026-03-08T10:00:00+00:00")
    assert _backup_alerts(conn, today) == {}
    assert _backup_alerts(conn, today + timedelta(days=1)) == {"backup:old": "The last good backup is from 8 Mar 2026."}
    assert alerts._href("backup:old") == "/settings#backups"


def _full_disk(monkeypatch):
    monkeypatch.setattr(backup.shutil, "disk_usage", lambda p: shutil._ntuple_diskusage(10**12, 10**12, 10**8))


def test_nearly_full_disk(conn, monkeypatch):
    assert not backup.disk_low()
    _full_disk(monkeypatch)
    assert "backup:disk" in _backup_alerts(conn, date(2026, 3, 10))


def test_unwritable_folder(conn, tmp_path, monkeypatch):
    (tmp_path / "file").write_text("")
    monkeypatch.setenv("FD_BACKUP_DIR", str(tmp_path / "file" / "backup"))
    assert backup.run_daily(conn) is True
    assert "backup:failed" in _backup_alerts(conn, date(2026, 3, 10))


def test_nothing_on_the_phone(conn, monkeypatch):
    _no_fetching(monkeypatch)
    monkeypatch.setenv("FD_LOCAL", "1")
    with db.transaction(conn):
        conn.execute("INSERT INTO users (name, created_at) VALUES ('Alex', '2020-01-01')")
        db.set_setting(conn, "backup_last_error", "1")
    _full_disk(monkeypatch)
    jobs.daily(conn)
    assert not backup.folder().exists() and _backup_alerts(conn, date(2026, 3, 10)) == {}


def test_backup_alerts_in_hebrew_and_the_push_says_nothing(conn, monkeypatch):
    with db.transaction(conn):
        conn.execute("INSERT INTO users (name, created_at) VALUES ('Alex', '2020-01-01')")
        db.set_setting(conn, "backup_last_error", "1")
    _full_disk(monkeypatch)
    messages = list(_backup_alerts(conn, date(2026, 3, 10)).values())
    with db.transaction(conn):
        db.set_setting(conn, "backup_last_ok", "2026-03-01T10:00:00+00:00")
    messages.append(_backup_alerts(conn, date(2026, 3, 10))["backup:old"])
    assert len(messages) == 4
    for message in messages:
        assert not re.search("[A-Za-z]", i18n.tr(message, "he")), message
    sent = []
    monkeypatch.setenv("FD_NTFY_URL", "http://ntfy.invalid/x")
    monkeypatch.setattr(alerts, "_push", sent.append)
    alerts.refresh(conn, date(2026, 3, 10))
    assert alerts.notify(conn) and re.fullmatch(r"Alloc: \d+ new alerts\. Open the app to see them\.", sent[0])
