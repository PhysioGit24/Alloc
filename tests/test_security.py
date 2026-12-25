"""Sign-in plumbing: server-side sessions, single-use challenges, rate limits, host check."""
import os
import subprocess
import sys

import pytest
from fastapi.testclient import TestClient

from app import auth, db, main


@pytest.fixture
def raw(tmp_path, monkeypatch):
    """The app with real sign-in (no test override)."""
    monkeypatch.setenv("FD_DB_PATH", str(tmp_path / "app.db"))
    app = main.create_app()
    c = db.connect()
    c.execute("INSERT INTO users (name, created_at) VALUES ('Alex', 'x')")
    c.commit()
    tc = TestClient(app, headers={"Origin": "http://testserver"})
    tc.db = c
    return tc


def _sign_in(tc):
    """Start a real server-side session through a tiny test-only route."""
    from starlette.routing import Route
    from starlette.responses import PlainTextResponse

    async def start(request):
        auth._start_session(request, {"id": 1, "name": "Alex"})
        return PlainTextResponse("ok")

    tc.app.router.routes.append(Route("/_test_sign_in", start, methods=["POST"]))
    assert tc.post("/_test_sign_in").status_code == 200


def test_pages_need_sign_in(raw):
    r = raw.get("/", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/login"


def test_session_is_server_side_and_logout_revokes_it(raw):
    _sign_in(raw)
    assert raw.get("/").status_code == 200
    stolen = dict(raw.cookies)
    assert "Alex" not in str(stolen)  # the cookie holds only a random token
    assert raw.post("/auth/logout").status_code == 200
    replay = TestClient(raw.app, cookies=stolen)
    assert replay.get("/", follow_redirects=False).status_code == 303


def test_session_expires_even_when_active(raw):
    _sign_in(raw)
    raw.db.execute("UPDATE login_sessions SET expires_at = '2000-01-01T00:00:00+00:00'")
    raw.db.commit()
    assert raw.get("/", follow_redirects=False).status_code == 303


def test_login_challenge_is_single_use(raw):
    assert raw.post("/auth/login/options").status_code == 200
    assert raw.db.execute("SELECT COUNT(*) FROM auth_challenges").fetchone()[0] == 1
    bad = raw.post("/auth/login/verify", content=b'{"rawId": "AAAA"}')
    assert bad.status_code == 403
    assert raw.db.execute("SELECT COUNT(*) FROM auth_challenges").fetchone()[0] == 0


def test_failed_attempts_are_rate_limited(raw):
    for _ in range(auth.FAIL_LIMIT_PER_IP):
        assert raw.post("/auth/register/options", json={"code": "guess"}).status_code == 403
    assert raw.post("/auth/register/options", json={"code": "guess"}).status_code == 429
    assert raw.post("/auth/login/options").status_code == 429


def test_unknown_host_is_refused(raw):
    assert raw.get("/healthz", headers={"Host": "evil.example"}).status_code == 421
    assert raw.get("/healthz", headers={"Host": "127.0.0.1:8080"}).status_code == 200


def test_security_headers(raw):
    h = raw.get("/login").headers
    assert h["Cross-Origin-Opener-Policy"] == "same-origin"
    assert "frame-ancestors 'none'" in h["Content-Security-Policy"]


def test_error_messages_are_url_encoded():
    assert main._err(ValueError("a&b=c #d")) == "error=a%26b%3Dc+%23d"


def test_a_secret_key_is_made_once_and_kept_private(tmp_path, monkeypatch):
    monkeypatch.delenv("FD_SECRET_KEY")
    monkeypatch.delenv("FD_SECRET_KEY_FILE", raising=False)
    monkeypatch.setenv("FD_DB_PATH", str(tmp_path / "new" / "app.db"))
    key = main._secret_key()
    assert len(key) == 64 and main._secret_key() == key
    assert (tmp_path / "new" / "secret_key").stat().st_mode & 0o777 == 0o600


def test_the_signed_in_person_gets_their_own_language(raw):
    _sign_in(raw)
    assert '<html lang="en" dir="ltr">' in raw.get("/").text
    raw.db.execute("UPDATE users SET language = 'he' WHERE name = 'Alex'")
    raw.db.commit()
    assert '<html lang="he" dir="rtl">' in raw.get("/").text


def test_an_error_page_is_in_the_signed_in_persons_language(raw):
    _sign_in(raw)
    raw.db.execute("UPDATE users SET language = 'he' WHERE name = 'Alex'")
    raw.db.commit()
    page = raw.get("/nothing-here")
    assert page.status_code == 404 and "העמוד לא נמצא" in page.text and "אין כלום בכתובת הזו." in page.text


def test_app_imports_without_webauthn():
    """The phone version has no webauthn package; only the passkey routes may need it."""
    code = "import sys; sys.modules['webauthn'] = None; import app.main"
    subprocess.run([sys.executable, "-c", code], check=True, env={**os.environ, "FD_NO_AUTOAPP": "1"})
