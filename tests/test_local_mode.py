"""FD_LOCAL=1: the phone version, one person and no sign-in."""
import pytest
from fastapi.testclient import TestClient


def make(tmp_path, monkeypatch, local=True):
    monkeypatch.setenv("FD_DB_PATH", str(tmp_path / "local.db"))
    if local:
        monkeypatch.setenv("FD_LOCAL", "1")
    else:
        monkeypatch.delenv("FD_LOCAL", raising=False)
    from app import main
    return TestClient(main.create_app(), headers={"Origin": "http://testserver"}, follow_redirects=False)


def users():
    from app import db
    return [tuple(r) for r in db.connect().execute("SELECT id, name FROM users")]


def test_home_works_without_a_cookie(tmp_path, monkeypatch):
    client = make(tmp_path, monkeypatch)
    r = client.get("/", follow_redirects=True)
    assert r.status_code == 200
    assert 'href="/lock"' in r.text and 'id="logout"' not in r.text
    settings = client.get("/settings").text
    assert "/passkeys" not in settings and 'href="/security"' in settings
    assert "/settings/riseup" not in settings


@pytest.mark.parametrize("method,path", [
    ("GET", "/login"), ("GET", "/register"), ("POST", "/auth/login/options"), ("POST", "/auth/register/options"),
    ("POST", "/auth/logout"), ("GET", "/passkeys"), ("POST", "/passkeys/invite"),
    ("GET", "/settings/riseup"), ("POST", "/settings/riseup/connect"),
])
def test_sign_in_pages_are_gone(tmp_path, monkeypatch, method, path):
    assert make(tmp_path, monkeypatch).request(method, path).status_code == 404


def test_second_start_reuses_the_user(tmp_path, monkeypatch):
    make(tmp_path, monkeypatch)
    first = users()
    make(tmp_path, monkeypatch)
    assert len(first) == 1 and users() == first


def test_without_local_mode_sign_in_is_still_required(tmp_path, monkeypatch):
    client = make(tmp_path, monkeypatch, local=False)
    r = client.get("/")
    assert r.status_code == 303 and r.headers["location"] == "/login"
    assert client.get("/login").status_code == 200
    assert client.get("/lock").status_code == 404
    assert '/security' not in client.get("/login").text
    assert users() == []


def test_local_mode_refuses_to_run_on_a_server(tmp_path, monkeypatch):
    monkeypatch.setenv("FD_ORIGIN", "https://money.example.com")
    monkeypatch.setenv("FD_RP_ID", "money.example.com")
    with pytest.raises(RuntimeError, match="FD_LOCAL"):
        make(tmp_path, monkeypatch)
