"""Runs inside Pyodide: starts the app and answers requests without a server."""
import json
import os
import secrets
import sys
import types
from http.cookies import SimpleCookie
from urllib.parse import unquote, urlsplit

import anyio.to_thread

os.environ.update(FD_NO_AUTOAPP="1", FD_DB_PATH=":memory:", FD_SECRET_KEY=secrets.token_hex(32),
                  FD_ORIGIN="http://localhost", FD_RP_ID="localhost", FD_LOCAL="1")
sys.path.insert(0, "/srv")


async def run_inline(func, *args, **kwargs):  # Pyodide has no threads
    return func(*args)


anyio.to_thread.run_sync = run_inline

from pyodide.ffi import to_js  # noqa: E402

from app import attempts, db, jobs, main, sources, track_list  # noqa: E402


cookies = {}  # the one browser's cookie jar: request.session lives here between taps


def start(saved, language: str = "he") -> None:
    """Starts the app on the saved database (a JS byte array), or on an empty one."""
    global app, conn
    os.environ["FD_LANGUAGE"] = language  # picked before the app loads; only a new database uses it
    real_connect = db.connect

    def connect():
        global conn
        conn = real_connect()
        if saved is not None:
            conn.deserialize(saved.to_bytes())  # before db.init(), so an older copy is upgraded
        return conn

    db.connect = connect
    app = main.create_app()


def use_relay() -> None:
    """Prices can be fetched: every piece of work below is then an attempt (app/attempts.py)."""
    sources._fetch = attempts.fetch
    os.environ["FD_PRICES"] = "1"


def changes() -> int:
    return conn.total_changes - attempts.discarded


def snapshot():
    return to_js(conn.serialize())


async def call(method: str, path: str, query: str, body: bytes, content_type: str):
    sent = []

    async def receive():
        return {"type": "http.request", "body": body, "more_body": False}

    async def send(message):
        sent.append(message)

    headers = [(b"host", b"localhost"), (b"origin", b"http://localhost"),
               (b"content-type", content_type.encode()), (b"content-length", str(len(body)).encode())]
    if cookies:
        headers.append((b"cookie", "; ".join(f"{k}={v}" for k, v in cookies.items()).encode("latin-1")))
    await app({"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": method, "scheme": "http",
               "path": unquote(path), "raw_path": path.encode(), "query_string": query.encode(), "root_path": "",
               "headers": headers, "client": ("127.0.0.1", 0), "server": ("localhost", 80)}, receive, send)
    for name, value in sent[0]["headers"]:
        if name == b"set-cookie":
            for key, morsel in SimpleCookie(value.decode("latin-1")).items():
                cookies[key] = morsel.coded_value  # a cleared session is sent as "null", which reads as empty
    return sent[0]["status"], dict(sent[0]["headers"]), b"".join(m.get("body", b"") for m in sent[1:])


async def request(method: str, url: str, body, content_type: str, tap=None) -> dict:
    """One tap: follows redirects and returns the final answer, or {"wanted"} to fetch first."""
    data = body.to_bytes()

    async def work(method=method, url=url, sent=data):
        for _ in range(5):
            parts = urlsplit(url)
            status, headers, content = await call(method, parts.path, parts.query, sent, content_type)
            if status not in (301, 302, 303, 307, 308):
                break
            url, method, sent = headers[b"location"].decode(), "GET", b""
        return {"status": status, "url": url, "method": method, "content": content,
                "type": headers.get(b"content-type", b"").decode(),
                "disposition": headers.get(b"content-disposition", b"").decode("latin-1")}

    if tap is None:
        return await work()
    result, wanted = await attempts.attempt(tap, conn, cookies, work)
    return {"wanted": wanted} if wanted else result


# The daily job and then each list, apart, so a long one doesn't hold up taps.
JOBS = [lambda: jobs.daily(conn), lambda: jobs.update_fund_list(conn),
        *(lambda source=source: jobs.update_tracks(conn, [source]) for source in track_list.SOURCES)]


def missing(number: int) -> bool:
    """Whether the list that JOBS[number] brings has never arrived."""
    if number == 1:
        return not conn.execute("SELECT 1 FROM fund_list LIMIT 1").fetchone()
    return number > 1 and not conn.execute("SELECT 1 FROM fund_tracks WHERE source = ? LIMIT 1",
                                           (track_list.SOURCES[number - 2],)).fetchone()


async def job(number: int, tap) -> dict:
    async def work():
        JOBS[number]()

    return {"wanted": (await attempts.attempt(tap, conn, cookies, work))[1]}
