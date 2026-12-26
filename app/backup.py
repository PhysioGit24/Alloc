"""Checked copies of the database: the daily one, which old ones to keep, loading one back, and the CSV export."""
import contextlib
import csv
import io
import os
import re
import shutil
import sqlite3
import sys
import tempfile
import time
import zipfile
from datetime import date
from pathlib import Path

from . import db
from .db import audit, get_setting, now, set_setting, transaction

CORE_TABLES = {"users", "accounts", "snapshots", "sessions", "settings", "audit_log"}
DAMAGED = "This file is damaged."
FOREIGN = "This isn't an Alloc backup."
NEWER = "This backup was made by a newer version of Alloc. Update Alloc first, then try again."
UNREADABLE = "That file couldn't be read."
NOT_EMPTY = "This app already has data. A backup can only be loaded into an empty one."
NOT_LOADED = "The backup couldn't be loaded, so nothing was changed."

# restore(): every table but these makes an app "used".
PUBLIC_TABLES = {"market_data", "fx", "source_status", "price_runs", "fund_list", "fund_fees", "fund_tracks"}
NOT_RESTORED = {"login_sessions", "auth_challenges", "invites"}  # an old sign-in or link must not come back
MAY_HAVE_ROWS = PUBLIC_TABLES | NOT_RESTORED | {"settings", "alerts", "audit_log"}

# export_zip(): sign-in secrets and half-typed drafts stay out.
LEFT_OUT = {"credentials", "invites", "login_sessions", "auth_challenges", "riseup_connection"}
# Columns (and, below, settings) that hold agorot, written out as shekels.
MONEY = {
    "accounts": {"monthly_deposit", "unit_price", "invested", "invested_fx", "tracked_basis"},
    "holdings": {"unit_price"},
    "trades": {"amount", "fee"},
    "goals": {"target_amount"},
    "sessions": {"savings_amount"},
    "allocations": {"amount"},
    "withdrawals": {"amount"},
    "snapshots": {"balance"},
    "transfers": {"amount"},
    "net_values": {"value"},
}
MONEY_SETTINGS = {"monthly_expenses", "hishtalmut_monthly", "pension_monthly_contribution", "calc_fee",
                  "calc_min_trade", "calc_reserve", "surtax_threshold", "riseup_cushion"}
MONEY_SETTING_PREFIXES = ("income_", "other_income_")
FORMULA_STARTS = ("=", "+", "-", "@", "\t", "\r")  # a spreadsheet would run these

README = """Your Alloc data, one CSV file per table (UTF-8, comma separated, first row is the column names).

- Money is in shekels with two decimals (agorot). accounts.invested_fx is in the fund's own currency, not shekels.
- In settings.csv the value is shekels for: {money_settings}, and keys starting with {prefixes}.
- sessions.answers and transfers.applied are JSON, kept as stored: amounts inside them are in agorot.
- Dates and times are ISO 8601. An empty cell means there is no value.
- A text cell that starts with = + - @, a tab or a return has a ' added in front, so that a
  spreadsheet doesn't run it as a formula.

Left out: the tables {left_out} (passkeys, sign-ins, invite links and the RiseUp code), and the
settings setup_draft and broker_import:* (unfinished forms).

These files are not encrypted. Anyone who has them can read all your data.

Tables and columns:
"""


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


@contextlib.contextmanager
def _private_copy(path):
    """A working copy in a private temporary folder, so SQLite never opens (or changes) the file itself."""
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp) / "copy.db"
        try:
            shutil.copyfile(path, work)
            if os.path.exists(f"{path}-wal"):  # a raw copy of a live database keeps its newest rows there
                shutil.copyfile(f"{path}-wal", f"{work}-wal")
        except OSError as exc:
            raise BackupError(UNREADABLE) from exc
        yield work


def check(path) -> dict[str, int]:
    """Row count per table, or BackupError."""
    with _private_copy(path) as work:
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
    handle, tmp = tempfile.mkstemp(prefix=".alloc-", suffix=".tmp", dir=dest.parent)  # created 0600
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


def restore(conn, path) -> dict[str, int]:
    """Load a backup into an empty app, all of it or nothing. -> rows loaded per table."""
    with _private_copy(path) as work:
        check(work)
        try:
            with contextlib.closing(db.connect(str(work))) as source:
                source.execute("PRAGMA trusted_schema = OFF")
                db.init(source)  # adds what an older backup lacks, to the copy
                counts = _load(conn, source)
        except sqlite3.Error as exc:
            raise BackupError(NOT_LOADED) from exc
    db.init(conn)  # new IDs stay above the restored ones
    return counts


def _load(conn, source) -> dict[str, int]:
    def count(table: str) -> int:
        return conn.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0]

    counts = {}
    with transaction(conn):
        conn.execute("BEGIN IMMEDIATE")  # nobody writes between the emptiness check and the commit
        conn.execute("PRAGMA defer_foreign_keys = ON")
        tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table' "
                                             "AND name NOT LIKE 'sqlite_%'")]
        if (any(count(t) for t in tables if t not in MAY_HAVE_ROWS)
                or get_setting(conn, "setup_draft")):
            raise BackupError(NOT_EMPTY)
        # sessions last: the triggers that lock an approved month pass while its session isn't there yet
        for table in sorted(tables, key=lambda t: t == "sessions"):
            if table in NOT_RESTORED:
                continue
            columns = [r[1] for r in conn.execute(f'PRAGMA table_info("{table}")')]
            listed = ", ".join(f'"{c}"' for c in columns)
            rows = [tuple(r) for r in source.execute(f'SELECT {listed} FROM "{table}"')]
            how = "INSERT"
            if table == "settings":
                rows = [r for r in rows if not r[columns.index("key")].startswith("backup_")]
            if table in ("settings", "alerts"):
                how = "INSERT OR REPLACE"  # the backup wins
            elif table in PUBLIC_TABLES:
                how = "INSERT OR IGNORE"  # what the new app fetched stays
            before = count(table)
            conn.executemany(f'{how} INTO "{table}" ({listed}) VALUES ({", ".join("?" * len(columns))})', rows)
            if how == "INSERT" and count(table) - before != len(rows):
                raise BackupError(NOT_LOADED)
            counts[table] = len(rows)
        if conn.execute("PRAGMA foreign_key_check").fetchone():
            raise BackupError(NOT_LOADED)
        audit(conn, "server", "backup_restored", {"rows": sum(counts.values()), "tables": len(counts)})
    return counts


def _cell(value, money: bool):
    if money and value not in (None, ""):
        agorot = int(value)
        return f"{'-' if agorot < 0 else ''}{abs(agorot) // 100}.{abs(agorot) % 100:02d}"
    if isinstance(value, str) and value.startswith(FORMULA_STARTS):
        return "'" + value
    return value


def export_zip(conn, dest) -> None:
    readme = README.format(money_settings=", ".join(sorted(MONEY_SETTINGS)),
                           prefixes=" or ".join(MONEY_SETTING_PREFIXES), left_out=", ".join(sorted(LEFT_OUT)))
    conn.execute("BEGIN")  # every table from the same moment, even while the price job writes
    try:
        with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as out:
            tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table' "
                                                 "AND name NOT LIKE 'sqlite_%' ORDER BY name")]
            for table in tables:
                if table in LEFT_OUT:
                    continue
                columns = [r[1] for r in conn.execute(f'PRAGMA table_info("{table}")')]
                text = io.StringIO()
                writer = csv.writer(text)
                writer.writerow(columns)
                for row in conn.execute(f'SELECT * FROM "{table}"'):
                    money = MONEY.get(table, set())
                    if table == "settings":
                        key = row["key"]
                        if key == "setup_draft" or key.startswith("broker_import:"):
                            continue
                        if key in MONEY_SETTINGS or key.startswith(MONEY_SETTING_PREFIXES):
                            money = {"value"}
                    writer.writerow([_cell(row[c], c in money) for c in columns])
                out.writestr(f"{table}.csv", text.getvalue().encode("utf-8-sig"))
                readme += f"\n{table}.csv: {', '.join(columns)}"
            out.writestr("README.txt", readme + "\n")
    finally:
        conn.rollback()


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


def last_good(conn) -> str:
    return get_setting(conn, "backup_last_ok")


def _daily_copy(conn) -> None:
    directory = folder()
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    for left in directory.glob(".alloc-*.tmp*"):  # a killed run leaves a full copy behind
        if left.stat().st_mtime < time.time() - 86400:  # a younger one may be another copy at work
            left.unlink(missing_ok=True)
    today = date.fromisoformat(now()[:10])
    dest = directory / f"alloc-{today}.db"
    copy(conn, dest)
    days = {}
    for path in directory.iterdir():
        if match := re.fullmatch(r"alloc-(\d{4}-\d{2}-\d{2})\.db", path.name):
            with contextlib.suppress(ValueError):
                days[date.fromisoformat(match[1])] = path
    kept = keep(list(days))
    for day, path in days.items():
        if day not in kept and path != dest:  # a clock set back must not delete the copy just made
            path.unlink()


def run_daily(conn) -> bool:
    """One checked copy per UTC day, retried until it works. True when it changed between good and
    failed. Never raises: the price updates that follow must still run."""
    try:
        if last_good(conn)[:10] == now()[:10]:
            return False
        if not conn.execute("SELECT 1 FROM users LIMIT 1").fetchone():
            return False  # a new, empty app must not replace today's copy in a folder it inherited
        had_failed = bool(get_setting(conn, "backup_last_error"))
        try:
            _daily_copy(conn)
            failed = False
        except Exception as exc:  # the type only: a message can carry a path or a name
            print(f"backup failed: {type(exc).__name__}", file=sys.stderr)
            failed = True
        with transaction(conn):
            if not failed:
                set_setting(conn, "backup_last_ok", now())
            set_setting(conn, "backup_last_error", "1" if failed else "")
        return failed != had_failed
    except Exception as exc:
        print(f"backup failed: {type(exc).__name__}", file=sys.stderr)
        return False


def disk_low() -> bool:
    """Under 1 GB or three times the database free, where the data or the copies are."""
    try:
        data = Path(db.db_path())
        need = max(1 << 30, 3 * data.stat().st_size if data.exists() else 0)
        for path in (data.parent, folder()):
            while not path.exists() and path != path.parent:
                path = path.parent
            if shutil.disk_usage(path).free < need:
                return True
    except OSError:  # an unreadable folder shows up as a failed backup
        pass
    return False
