"""Creating a passkey and signing in with it, end to end, with a software authenticator."""
import base64
import hashlib
import json
import re

import cbor2
import pytest
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient

from app import alerts, auth, db, main
from conftest import row_id

ORIGIN = "http://testserver"


def b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


class Authenticator:
    def __init__(self, cred_id: bytes = b"credential-id-01"):
        self.key, self.id, self.count = ec.generate_private_key(ec.SECP256R1()), cred_id, 0

    def _data(self, flags: int) -> bytes:
        self.count += 1
        return hashlib.sha256(b"testserver").digest() + bytes([flags]) + self.count.to_bytes(4, "big")

    def _client(self, kind: str, challenge: str) -> bytes:
        return json.dumps({"type": kind, "challenge": challenge, "origin": ORIGIN, "crossOrigin": False}).encode()

    def _reply(self, client: bytes, **response) -> dict:
        return {"id": b64(self.id), "rawId": b64(self.id), "type": "public-key", "clientExtensionResults": {},
                "response": {"clientDataJSON": b64(client), **{k: b64(v) for k, v in response.items()}}}

    def create(self, options: dict) -> dict:
        n = self.key.public_key().public_numbers()
        cose = cbor2.dumps({1: 2, 3: -7, -1: 1, -2: n.x.to_bytes(32, "big"), -3: n.y.to_bytes(32, "big")})
        data = self._data(0x45) + bytes(16) + len(self.id).to_bytes(2, "big") + self.id + cose
        return self._reply(self._client("webauthn.create", options["challenge"]),
                           attestationObject=cbor2.dumps({"fmt": "none", "attStmt": {}, "authData": data}))

    def get(self, options: dict) -> dict:
        client, data = self._client("webauthn.get", options["challenge"]), self._data(0x05)
        signature = self.key.sign(data + hashlib.sha256(client).digest(), ec.ECDSA(hashes.SHA256()))
        return self._reply(client, authenticatorData=data, signature=signature)


@pytest.fixture
def raw(tmp_path, monkeypatch):
    monkeypatch.setenv("FD_DB_PATH", str(tmp_path / "app.db"))
    tc = TestClient(main.create_app(), headers={"Origin": ORIGIN})
    tc.cookies.set("lang", "en", domain="testserver.local")  # so the people made here read English
    tc.db = db.connect()
    return tc


def register(tc, device, name="Alex"):
    code = auth.create_invite(tc.db, name)
    options = tc.post("/auth/register/options", json={"code": code}).json()
    return tc.post("/auth/register/verify", json=device.create(options))


def test_create_a_passkey_then_sign_out_and_in(raw):
    device = Authenticator()
    assert register(raw, device).status_code == 200
    assert raw.get("/accounts", follow_redirects=False).status_code == 200
    raw.post("/auth/logout")
    assert raw.get("/accounts", follow_redirects=False).status_code == 303
    assert raw.post("/auth/login/verify", json=device.get(raw.post("/auth/login/options").json())).status_code == 200
    assert raw.get("/accounts", follow_redirects=False).status_code == 200


def test_another_devices_signature_is_refused(raw):
    register(raw, Authenticator())
    raw.post("/auth/logout")
    stranger = Authenticator()  # the same credential id, another key
    assert raw.post("/auth/login/verify", json=stranger.get(raw.post("/auth/login/options").json())).status_code == 403
    assert raw.post("/auth/login/verify", content=b"\xff\xfe").status_code == 400


def sign_in(tc, device):
    return tc.post("/auth/login/verify", json=device.get(tc.post("/auth/login/options").json()))


def open_link(tc, device, page):
    code = re.search(r"/register\?code=([\w-]+)", page.text)[1]
    options = tc.post("/auth/register/options", json={"code": code}).json()
    return tc.post("/auth/register/verify", json=device.create(options))


def rows(tc, sql):
    return [tuple(r) for r in tc.db.execute(sql)]


def another(raw):
    """A second browser on the same app."""
    tc = TestClient(raw.app, headers={"Origin": ORIGIN})
    tc.cookies.set("lang", "en", domain="testserver.local")
    tc.db = raw.db
    return tc


def test_sign_in_records_which_passkey_and_when(raw):
    device = Authenticator()
    register(raw, device)
    assert rows(raw, "SELECT credential_id FROM login_sessions") == [(row_id(raw.db, "credentials", 1),)]
    assert rows(raw, "SELECT last_used_at FROM credentials") == [(None,)]
    raw.post("/auth/logout")
    sign_in(raw, device)
    assert rows(raw, "SELECT credential_id FROM login_sessions") == [(row_id(raw.db, "credentials", 1),)]
    assert rows(raw, "SELECT last_used_at FROM credentials")[0][0]


@pytest.mark.parametrize("agent, label", [
    ("Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36 Chrome/130.0 Mobile Safari/537.36", "Chrome on Android"),
    ("Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 Version/18.0 Safari/604.1", "Safari on iPhone"),
    ("Mozilla/5.0 (Windows NT 10.0) AppleWebKit/537.36 Chrome/130.0 Safari/537.36 Edg/130.0", "Edge on Windows"),
    ("curl/8", ""),
])
def test_label_from_the_browser(agent, label):
    assert auth.device_label(agent) == label


def test_page_lists_only_your_own_passkeys_and_renames_them(raw):
    register(another(raw), Authenticator(b"partner-device-1"), "Partner")
    raw.headers["user-agent"] = "Firefox/1 (Windows)"
    register(raw, Authenticator())
    raw.post(f"/passkeys/{row_id(raw.db, "credentials", 2)}/label", data={"label": "Desk"})
    page = raw.get("/passkeys").text
    assert 'value="Desk"' in page and page.count("/remove") == 1 and "Used for this sign-in" in page
    assert raw.post(f"/passkeys/{row_id(raw.db, "credentials", 1)}/label", data={"label": "x"}).status_code == 404


def test_removing_a_passkey(raw):
    laptop, phone, theirs = Authenticator(), Authenticator(b"phone-device-001"), Authenticator(b"partner-device-1")
    register(raw, laptop)
    register(another(raw), theirs, "Partner")
    refused = raw.post(f"/passkeys/{row_id(raw.db, "credentials", 1)}/remove")
    assert "Add another first." in refused.text
    assert raw.post(f"/passkeys/{row_id(raw.db, "credentials", 2)}/remove").status_code == 404

    lost = another(raw)
    assert open_link(lost, phone, raw.post("/passkeys/add")).status_code == 200
    assert lost.get("/passkeys", follow_redirects=False).status_code == 200
    assert raw.get("/passkeys").text.count("/remove") == 2
    raw.post(f"/passkeys/{row_id(raw.db, "credentials", 3)}/remove")
    assert lost.get("/passkeys", follow_redirects=False).status_code == 303
    assert sign_in(lost, phone).status_code == 403
    assert raw.get("/passkeys", follow_redirects=False).status_code == 200
    assert len(rows(raw, "SELECT * FROM credentials")) == 2

    open_link(another(raw), phone, raw.post("/passkeys/add"))
    gone = raw.post(f"/passkeys/{row_id(raw.db, "credentials", 1)}/remove", follow_redirects=False)  # the one in use
    assert gone.headers["location"] == "/login"
    assert raw.get("/passkeys", follow_redirects=False).status_code == 303
    assert rows(raw, "SELECT detail FROM audit_log WHERE action = 'passkey_removed'") != []


def test_partner_recovery(raw, monkeypatch):
    pushed = []
    monkeypatch.setattr(alerts, "ping", pushed.append)
    partner = another(raw)
    register(partner, Authenticator(b"partner-device-1"), "Partner")
    register(raw, Authenticator())
    assert raw.post(f"/passkeys/recover/{row_id(raw.db, 'users', 2)}").status_code == 404  # yourself
    page = raw.post(f"/passkeys/recover/{row_id(raw.db, 'users', 1)}")
    assert open_link(partner, Authenticator(b"partner-device-2"), page).status_code == 200
    assert pushed == ["A recovery link was created", "A new passkey was added"]
    db.set_setting(raw.db, "setup_done", "1")  # or "/" is the first-time setup
    raw.db.commit()
    assert "A recovery link was made for you on" in partner.get("/").text
    assert partner.get("/passkeys").text.count("/remove") == 2
    assert "A recovery link was made" not in raw.get("/passkeys").text
    partner.post("/passkeys/notice/dismiss")
    assert "A recovery link was made" not in partner.get("/passkeys").text


def test_removing_a_passkey_voids_every_outstanding_link(raw):
    register(another(raw), Authenticator(b"partner-device-1"), "Partner")
    register(raw, Authenticator())
    open_link(another(raw), Authenticator(b"phone-device-001"), raw.post("/passkeys/add"))
    recovery = raw.post(f"/passkeys/recover/{row_id(raw.db, 'users', 1)}")
    raw.post(f"/passkeys/{row_id(raw.db, "credentials", 3)}/remove")
    assert rows(raw, "SELECT COUNT(*) FROM invites WHERE used = 0") == [(0,)]
    code = re.search(r"/register\?code=([\w-]+)", recovery.text)[1]
    assert raw.post("/auth/register/options", json={"code": code}).status_code == 403


def test_sensitive_actions_need_a_fresh_sign_in(raw):
    register(another(raw), Authenticator(b"partner-device-1"), "Partner")
    register(raw, Authenticator())
    open_link(another(raw), Authenticator(b"phone-device-001"), raw.post("/passkeys/add"))
    exports = ("/settings/export/csv", "/settings/export/db")
    for path in exports:  # just signed in with a passkey
        assert "attachment" in raw.post(path).headers["content-disposition"], path
    raw.db.execute("UPDATE login_sessions SET created_at = '2000-01-01T00:00:00+00:00'")
    raw.db.commit()
    before = rows(raw, "SELECT COUNT(*) FROM invites") + rows(raw, "SELECT COUNT(*) FROM credentials")
    for path in ("/passkeys/add", f"/passkeys/recover/{row_id(raw.db, 'users', 1)}", f"/passkeys/{row_id(raw.db, "credentials", 2)}/remove"):
        assert "For safety, sign in again first." in raw.post(path).text, path
    for path in exports:
        r = raw.post(path)
        assert "For safety, sign in again first." in r.text and "content-disposition" not in r.headers, path
    assert rows(raw, "SELECT COUNT(*) FROM audit_log WHERE action = 'data_exported'") == [(2,)]
    assert rows(raw, "SELECT COUNT(*) FROM invites") + rows(raw, "SELECT COUNT(*) FROM credentials") == before
    assert raw.post("/passkeys/reauth", follow_redirects=False).headers["location"] == "/login"
    assert raw.get("/passkeys", follow_redirects=False).status_code == 303


def test_an_added_passkey_is_announced(raw, monkeypatch):
    pushed = []
    monkeypatch.setattr(alerts, "ping", pushed.append)
    register(raw, Authenticator())
    assert pushed == [] and "A new passkey was added" not in raw.get("/passkeys").text
    open_link(another(raw), Authenticator(b"phone-device-001"), raw.post("/passkeys/add"))
    assert pushed == ["A new passkey was added"]
    assert "A new passkey was added on" in raw.get("/passkeys").text
    raw.post("/passkeys/notice/dismiss")
    assert "A new passkey was added" not in raw.get("/passkeys").text


def test_inviting_the_partner_from_the_app(raw):
    register(raw, Authenticator())
    me = rows(raw, "SELECT name FROM users")[0][0]
    for taken in (me.upper(), "  ", "x" * 41):
        assert "not already used" in raw.post("/passkeys/invite", data={"name": taken}).text, taken
    typo = raw.post("/passkeys/invite", data={"name": "Partnr"})
    page = raw.post("/passkeys/invite", data={"name": "Partner"})
    code = re.search(r"/register\?code=([\w-]+)", typo.text)[1]
    assert raw.post("/auth/register/options", json={"code": code}).status_code == 403
    assert open_link(another(raw), Authenticator(b"partner-device-1"), page).status_code == 200
    assert "Invite your partner" not in raw.get("/passkeys").text
    raw.post("/passkeys/invite", data={"name": "Third"})
    assert rows(raw, "SELECT COUNT(*) FROM invites WHERE user_name = 'Third'") == [(0,)]


def test_the_people_limit_holds_when_a_link_is_used(raw):
    register(raw, Authenticator())
    links = [auth.create_invite(raw.db, name) for name in ("Second", "Third")]
    answers = []
    for n, code in enumerate(links):
        device, tc = Authenticator(b"limit-device-00%d" % n), another(raw)
        options = tc.post("/auth/register/options", json={"code": code}).json()
        answers.append(tc.post("/auth/register/verify", json=device.create(options)).status_code)
    assert answers == [200, 403]
    assert rows(raw, "SELECT COUNT(*) FROM users") == [(2,)]


@pytest.mark.parametrize("cookie, language", [("en", "en"), (None, "he"), ("xx", "he")])
def test_a_new_person_gets_the_language_they_were_shown(raw, cookie, language):
    raw.cookies.clear()
    if cookie:
        raw.cookies.set("lang", cookie, domain="testserver.local")
    assert register(raw, Authenticator(), name="New").status_code == 200
    assert rows(raw, "SELECT language FROM users WHERE name = 'New'") == [(language,)]
