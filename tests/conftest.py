import os

import pytest


def plain(text: str) -> str:
    """Page text as people see it: without the invisible marks that keep amounts left to right."""
    return text.replace("\u2066", "").replace("\u2069", "")

os.environ["FD_NO_AUTOAPP"] = "1"
os.environ["FD_SECRET_KEY"] = "test-secret"
os.environ["FD_ORIGIN"] = "http://testserver"
os.environ["FD_RP_ID"] = "testserver"


@pytest.fixture(autouse=True)
def no_tase_list(monkeypatch):
    """Never fetch TASE's list in tests; tests that need it patch their own."""
    from app import sources
    def down():
        raise sources.SourceError("no network in tests")
    monkeypatch.setattr(sources, "fetch_tase_list", down)


@pytest.fixture(autouse=True)
def no_track_list(monkeypatch):
    """Never fetch Pensia-Net / Gemel-Net's fund list in tests."""
    from app import sources
    def down(source):
        raise sources.SourceError("no network in tests")
    monkeypatch.setattr(sources, "fetch_tracks", down)


@pytest.fixture(autouse=True)
def no_past_rates(monkeypatch):
    """Never ask Bank of Israel for a past rate in tests; tests that need one patch their own."""
    from app import sources
    def down(currency, day):
        raise sources.SourceError("no network in tests")
    monkeypatch.setattr(sources, "fetch_fx_on", down)


@pytest.fixture
def conn(tmp_path, monkeypatch):
    monkeypatch.setenv("FD_DB_PATH", str(tmp_path / "t.db"))
    from app import db
    c = db.connect()
    db.init(c)
    return c


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("FD_DB_PATH", str(tmp_path / "app.db"))
    from fastapi.testclient import TestClient
    from app import main, db

    app = main.create_app()
    c = db.connect()
    c.execute("INSERT INTO users (name, created_at) VALUES ('Alex', 'x'), ('Partner', 'x')")
    c.execute("INSERT INTO settings (key, value) VALUES ('setup_done', '1')")  # tests/test_setup.py reopens it
    c.commit()
    users = {"Alex": {"id": 1, "name": "Alex"}, "Partner": {"id": 2, "name": "Partner"}}
    state = {"user": users["Alex"]}
    app.dependency_overrides[app.state.current_user] = lambda: state["user"]
    tc = TestClient(app, headers={"Origin": "http://testserver"})
    tc.cookies.set("lang", "en", domain="testserver.local")  # signed-out pages default to Hebrew; the suite reads English
    tc.switch = lambda name: state.update(user=users[name])
    tc.users = users

    def approve(month):  # what the Approve button on an up-to-date sheet sends
        from app import logic
        return tc.post(f"/session/{month}/approve",
                       data={"plan": logic.plan_fingerprint(c, logic.get_session(c, month))})
    tc.approve = approve
    tc.db = c
    return tc


def row_id(conn, table, n):
    """The id of the n-th row made (1 is the first): ids are random, but grow."""
    return conn.execute(f"SELECT id FROM {table} ORDER BY id LIMIT 1 OFFSET ?", (n - 1,)).fetchone()[0]
