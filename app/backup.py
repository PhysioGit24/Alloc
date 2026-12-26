"""Checked copies of the database, and which of the daily ones to keep."""
import contextlib
import os
import shutil
import sqlite3
import tempfile
from datetime import date
from pathlib import Path

from . import db

CORE_TABLES = {"users", "accounts", "snapshots", "sessions", "settings", "audit_log"}
DAMAGED = "This file is damaged, so nothing was loaded."
FOREIGN = "This isn't an Alloc backup."
NEWER = "This backup was made by a newer version of Alloc. Update Alloc first, then try again."


class BackupError(Exception):
    """The message is shown to people."""


def folder() -> Path:
    return Path(os.environ.get("FD_BACKUP_DIR") or Path(db.db_path()).parent / "backup")


def _schema(conn) -> tuple[set, set]:
    """-> ({(type, name)}, {(table, column)})"""
    objects = {(r[0], r[1]) for r in conn.execute("SELECT type, name FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'")}
    columns = {(table, r[1]) for kind, table in objects if kind == "table"
               for r in conn.execute(f'PRAGMA table_info("{table}")')}
    return objects, columns


def check(path) -> dict[str, int]:
    """Row count per table, or BackupError. The file itself is never opened by SQLite, so never changed."""
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp) / "check.db"
        shutil.copyfile(path, work)
        if os.path.exists(f"{path}-wal"):  # a raw copy of a live database keeps its newest rows there
            shutil.copyfile(f"{path}-wal", f"{work}-wal")
        with open(work, "rb") as f:
            if f.read(16) != b"SQLite format 3\x00":
                raise BackupError(FOREIGN)
        try:
            with contextlib.closing(sqlite3.connect(work)) as conn:
                if conn.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                    raise BackupError(DAMAGED)
                objects, columns = _schema(conn)
                tables = {name for kind, name in objects if kind == "table"}
                if not CORE_TABLES <= tables:
                    raise BackupError(FOREIGN)
                with contextlib.closing(db.connect(":memory:")) as fresh:
                    db.init(fresh)
                    known_objects, known_columns = _schema(fresh)
                if (conn.execute("PRAGMA user_version").fetchone()[0] > db.SCHEMA_VERSION
                        or objects - known_objects or columns - known_columns):
                    raise BackupError(NEWER)
                return {t: conn.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0] for t in sorted(tables)}
        except (sqlite3.DatabaseError, UnicodeDecodeError) as exc:
            raise BackupError(DAMAGED) from exc


def copy(conn, dest) -> dict[str, int]:
    """A consistent, checked, private copy of a live database. `dest` is replaced only by a good one."""
    dest = Path(dest)
    handle, tmp = tempfile.mkstemp(prefix=".", suffix=".tmp", dir=dest.parent)  # created 0600
    os.close(handle)
    try:
        with contextlib.closing(sqlite3.connect(tmp)) as out:
            conn.backup(out)
            out.execute("PRAGMA journal_mode = DELETE")  # one file, no -wal beside it
        counts = check(tmp)
        with open(tmp, "rb+") as f:
            os.fsync(f.fileno())
        os.replace(tmp, dest)
        return counts
    finally:
        for suffix in ("", "-wal", "-shm", "-journal"):
            Path(tmp + suffix).unlink(missing_ok=True)


def keep(days: list[date]) -> set[date]:
    """The newest 7 days, and the newest of each of the latest 4 weeks and 12 months that have one."""
    newest = sorted(set(days), reverse=True)
    kept = set(newest[:7])
    for period, count in ((lambda d: d.isocalendar()[:2], 4), (lambda d: (d.year, d.month), 12)):
        last = {}
        for day in newest:
            last.setdefault(period(day), day)
        kept.update(list(last.values())[:count])
    return kept
