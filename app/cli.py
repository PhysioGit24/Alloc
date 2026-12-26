"""Server-side admin commands. Run inside the container:

    docker compose exec app python -m app.cli invite <name>
    docker compose exec app python -m app.cli import-csv /data/import/history.csv
    docker compose exec app python -m app.cli backup /data/backup/finance.db
    docker compose exec app python -m app.cli restore /data/backup/finance.db    (empty app only)
    docker compose exec app python -m app.cli load-holdings /data/import/holdings.json [--dry-run]
"""
import argparse
import csv
import json
import os
import sqlite3
import sys
from datetime import date

from . import gains, auth, backup, db, logic, portfolio
from .db import BUCKETS, audit, now, transaction


def cmd_invite(conn, args):
    code = auth.create_invite(conn, args.name, hours=args.hours)
    print(f"Invite for {args.name} (valid {args.hours}h, single use):")
    print(f"  {auth.origin()}/register?code={code}")


def cmd_import_csv(conn, args):
    """Columns: date (YYYY-MM-DD), account, bucket, balance, and optional owner, institution, track.
    Creates missing accounts; appends one snapshot per row."""
    created = added = 0
    with open(args.path, newline="", encoding="utf-8-sig") as f, transaction(conn):
        for i, row in enumerate(csv.DictReader(f), start=2):
            bucket = row["bucket"].strip()
            if bucket not in BUCKETS:
                sys.exit(f"line {i}: unknown bucket '{bucket}' (use one of {', '.join(BUCKETS)})")
            acc = conn.execute("SELECT id FROM accounts WHERE name = ?", (row["account"].strip(),)).fetchone()
            if not acc:
                conn.execute(
                    "INSERT INTO accounts (id, name, bucket, institution, owner, track) VALUES (new_id(), ?, ?, ?, ?, ?)",
                    (row["account"].strip(), bucket, (row.get("institution") or "").strip(),
                     (row.get("owner") or "joint").strip(), (row.get("track") or "").strip()),
                )
                acc = conn.execute("SELECT id FROM accounts WHERE name = ?", (row["account"].strip(),)).fetchone()
                created += 1
            conn.execute(
                "INSERT INTO snapshots (id, account_id, date, balance, kind, created_at) VALUES (new_id(), ?, ?, ?, 'entered', ?)",
                (acc["id"], row["date"].strip(), logic.parse_money(row["balance"]), now()),
            )
            added += 1
        audit(conn, "server", "csv_imported", {"file": os.path.basename(args.path), "rows": added})
    print(f"Imported {added} balances; created {created} accounts.")


# load-holdings "group" -> (bucket, portfolio); IRA funds live in the long-term bucket.
HOLDING_GROUPS = {"emergency": ("emergency", ""), "short_term": ("short_term", ""),
                  "long_term": ("long_term", ""), "ira": ("long_term", "ira")}


def _find_account(conn, fund):
    """By symbol first, ignoring any exchange suffix (IMID finds IMID.L and back), then by name."""
    base = (fund.get("symbol") or "").strip().upper().split(".")[0]
    for row in conn.execute("SELECT * FROM accounts WHERE active = 1 AND symbol != '' ORDER BY id"):
        if base and row["symbol"].upper().split(".")[0] == base:
            return row
    return conn.execute("SELECT * FROM accounts WHERE active = 1 AND name = ? ORDER BY id LIMIT 1",
                        (fund["name"],)).fetchone()


def cmd_load_holdings(conn, args):
    """Load current holdings from a JSON file: {"date": "YYYY-MM-DD", "funds": [{"group", "name",
    "amount" (ILS), optional "source", "symbol", "currency", "target_pct", "institution"}]}.
    Matches existing accounts by symbol or name, creates missing ones, records each amount as
    an entered balance and, where a market price is known, sets units = amount / price."""
    with open(args.path, encoding="utf-8") as f:
        data = json.load(f)
    on = data.get("date") or date.today().isoformat()
    rows, created = [], 0
    with transaction(conn):
        for i, fund in enumerate(data["funds"], start=1):
            group = fund["group"]
            if group not in HOLDING_GROUPS:
                sys.exit(f"fund {i}: unknown group '{group}' (use one of {', '.join(HOLDING_GROUPS)})")
            bucket, port = HOLDING_GROUPS[group]
            acc = _find_account(conn, fund)
            if not acc:
                conn.execute(
                    "INSERT INTO accounts (id, name, bucket, portfolio, institution, price_source, symbol, currency) "
                    "VALUES (new_id(), ?, ?, ?, ?, ?, ?, ?)",
                    (fund["name"], bucket, port, fund.get("institution", ""), fund.get("source", ""),
                     fund.get("symbol", ""), fund.get("currency", "ILS")))
                acc = conn.execute("SELECT * FROM accounts WHERE id = last_insert_rowid()").fetchone()
                created += 1
            updates = {"bucket": bucket, "portfolio": port}
            for key, col in (("target_pct", "target_pct"), ("institution", "institution")):
                if fund.get(key) is not None:
                    updates[col] = fund[key]
            conn.execute(f"UPDATE accounts SET {', '.join(c + ' = ?' for c in updates)} WHERE id = ?",
                         [*updates.values(), acc["id"]])
            acc = conn.execute("SELECT * FROM accounts WHERE id = ?", (acc["id"],)).fetchone()
            balance = logic.parse_money(str(fund["amount"]))
            conn.execute(
                "INSERT INTO snapshots (id, account_id, date, balance, kind, created_at) VALUES (new_id(), ?, ?, ?, 'entered', ?)",
                (acc["id"], on, balance, now()))
            price = portfolio.market_price(conn, acc)
            units = round(balance / price, 4) if price else None
            if units is not None:
                conn.execute("UPDATE accounts SET shares = ? WHERE id = ?", (units, acc["id"]))
                gains.follow_units(conn, acc["id"])
            rows.append((acc["name"], group, balance, acc["target_pct"], price, units))
        audit(conn, "server", "holdings_loaded", {"file": os.path.basename(args.path), "funds": len(rows)})
        if args.dry_run:
            conn.rollback()
    for name, group, balance, target, price, units in rows:
        unit_txt = f"{units:g} units at {logic.fmt_money(price).strip(logic.LTR + logic.END)}" if units is not None else "no price, amount only"
        print(f"{group:<10} {name[:40]:<40} {logic.fmt_money(balance).strip(logic.LTR + logic.END):>12}  target {target:g}%  {unit_txt}")
    print(f"{'Would load' if args.dry_run else 'Loaded'} {len(rows)} funds; "
          f"{'would create' if args.dry_run else 'created'} {created} accounts.")


def cmd_backup(conn, args):
    """Consistent copy of the live database (safe while the app runs)."""
    if os.path.exists(args.path) and os.path.samefile(args.path, db.db_path()):
        sys.exit("That is the live database. Choose another file.")
    try:
        backup.copy(conn, args.path)
    except backup.BackupError as exc:
        sys.exit(str(exc))
    except (OSError, sqlite3.Error):
        sys.exit(f"Couldn't write a backup to {args.path}")
    print(f"Backed up to {args.path}")


def cmd_restore(conn, args):
    """Load a backup into an empty app."""
    try:
        counts = backup.restore(conn, args.path)
    except backup.BackupError as exc:
        sys.exit(str(exc))
    for table, rows in counts.items():
        print(f"{table:<20} {rows}")
    print("Loaded. If the app's address has changed, run `invite <name>` to add a passkey.")
    print("Passkeys removed since this backup work again. Check Settings, Your passkeys, and remove any you don't "
          "recognise or no longer have.")


def main(argv=None):
    p = argparse.ArgumentParser(prog="python -m app.cli")
    sub = p.add_subparsers(dest="cmd", required=True)
    inv = sub.add_parser("invite", help="create a one-time passkey registration link")
    inv.add_argument("name")
    inv.add_argument("--hours", type=int, default=24)
    imp = sub.add_parser("import-csv", help="import past balances")
    imp.add_argument("path")
    bak = sub.add_parser("backup", help="write a consistent copy of the database")
    bak.add_argument("path")
    res = sub.add_parser("restore", help="load a backup into an empty app")
    res.add_argument("path")
    hold = sub.add_parser("load-holdings", help="load current holdings (amounts, targets) from JSON")
    hold.add_argument("path")
    hold.add_argument("--dry-run", action="store_true", help="show what would change without saving")
    args = p.parse_args(argv)
    conn = db.connect()
    db.init(conn)
    {"invite": cmd_invite, "import-csv": cmd_import_csv, "backup": cmd_backup,
     "restore": cmd_restore, "load-holdings": cmd_load_holdings}[args.cmd](conn, args)


if __name__ == "__main__":
    main()
