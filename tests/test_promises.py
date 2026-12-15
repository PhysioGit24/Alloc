"""Promises the README makes: a locked month stays locked, opening a page changes nothing,
and a wrong setting stops the app instead of being ignored."""
import sqlite3

import pytest

from app import logic, main


@pytest.fixture
def locked(conn):
    conn.executescript("""
        INSERT INTO users (id, name, created_at) VALUES (1, 'Alex', 'x'), (2, 'Partner', 'x');
        INSERT INTO sessions (id, month, created_at) VALUES (1, '2026-09', 'x'), (2, '2026-10', 'x');
        INSERT INTO allocations VALUES (1, 'long_term', 100), (2, 'long_term', 100);
        INSERT INTO approvals VALUES (1, 1, 'x'), (2, 1, 'x');
        INSERT INTO transfers (id, session_id, description, amount) VALUES (1, 1, 'Move', 100), (2, 2, 'Move', 100);
        UPDATE sessions SET status = 'approved' WHERE id = 1;
    """)
    return conn


@pytest.mark.parametrize("change", [
    "UPDATE allocations SET amount = 9 WHERE session_id = 1",
    "UPDATE allocations SET session_id = 1, bucket = 'short_term' WHERE session_id = 2",
    "INSERT INTO approvals VALUES (1, 2, 'x')",
    "UPDATE approvals SET approved_at = 'y' WHERE session_id = 1",
    "UPDATE approvals SET session_id = 1, user_id = 2 WHERE session_id = 2",
    "DELETE FROM approvals WHERE session_id = 1",
    "INSERT INTO transfers (session_id, description, amount) VALUES (1, 'Extra', 1)",
    "UPDATE transfers SET amount = 9 WHERE id = 1",
    "UPDATE transfers SET description = 'Other', done = 1 WHERE id = 1",
    "UPDATE transfers SET session_id = 1 WHERE id = 2",
    "DELETE FROM transfers WHERE id = 1",
    "UPDATE transfers SET id = 9, done = 1 WHERE id = 1",
    "INSERT OR REPLACE INTO transfers (id, session_id, description, amount) VALUES (1, 2, 'Other', 1)",
])
def test_the_database_refuses_to_change_an_approved_month(locked, change):
    with pytest.raises(sqlite3.IntegrityError, match="approved months are locked"):
        locked.execute(change)


def test_a_transfer_can_still_be_ticked_off_and_back_on(locked):
    locked.execute("INSERT INTO accounts (id, name, bucket) VALUES (1, 'Fund', 'long_term')")
    logic.mark_transfer(locked, 1, True, "Alex", amount=80, fund_id=1)
    t = locked.execute("SELECT * FROM transfers WHERE id = 1").fetchone()
    assert (t["done"], t["amount"], t["account_id"]) == (1, 80, 1)
    with pytest.raises(sqlite3.IntegrityError):  # what was bought is history too
        locked.execute("UPDATE transfers SET amount = 9 WHERE id = 1")
    logic.mark_transfer(locked, 1, False, "Alex")
    assert locked.execute("SELECT done FROM transfers WHERE id = 1").fetchone()["done"] == 0


def test_opening_a_page_changes_nothing(client):
    client.db.execute("INSERT INTO accounts (id, name, bucket) VALUES (1, 'Fund', 'long_term')")
    client.db.commit()
    version = client.db.execute("PRAGMA data_version").fetchone()[0]  # moves when the app's connection writes
    skip = {"/setup", "/funds/lookup"}  # closed after setup; a button, not a page: it keeps the public prices it finds
    paths = [r.path for r in client.app.routes if "GET" in getattr(r, "methods", ()) and r.path not in skip]
    values = {"{month}": logic.current_month(), "{key}": "long_term", "{account_id}": "1", "{year}": "2026",
              "{institution}": "x", "{holding_id}": "1"}
    for path in paths:
        for name, value in values.items():
            path = path.replace(name, value)
        assert client.get(path).status_code < 500, path
        assert client.db.execute("PRAGMA data_version").fetchone()[0] == version, path


def test_a_missing_key_file_stops_the_app(tmp_path, monkeypatch):
    monkeypatch.delenv("FD_SECRET_KEY")
    monkeypatch.setenv("FD_SECRET_KEY_FILE", str(tmp_path / "missing"))
    with pytest.raises(RuntimeError, match="FD_SECRET_KEY_FILE"):
        main._secret_key()
    (tmp_path / "missing").write_text("\n")  # there, but empty
    with pytest.raises(RuntimeError, match="FD_SECRET_KEY_FILE"):
        main._secret_key()


def test_an_address_that_does_not_fit_the_passkey_name_stops_the_app(tmp_path, monkeypatch):
    monkeypatch.setenv("FD_DB_PATH", str(tmp_path / "t.db"))
    monkeypatch.setenv("FD_ORIGIN", "https://server.example.ts.net:8443")
    monkeypatch.setenv("FD_RP_ID", "localhost")
    with pytest.raises(RuntimeError, match="FD_RP_ID"):
        main.create_app()
    monkeypatch.setenv("FD_RP_ID", "server.example.ts.net")
    main.create_app()
