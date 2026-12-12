"""Creating a passkey and signing in with it, end to end, with a software authenticator."""
import base64
import hashlib
import json

import cbor2
import pytest
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient

from app import auth, db, main

ORIGIN = "http://testserver"


def b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


class Authenticator:
    def __init__(self):
        self.key, self.id, self.count = ec.generate_private_key(ec.SECP256R1()), b"credential-id-01", 0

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
