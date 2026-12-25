"""Fetching on the phone (web/). Python there is synchronous, so a fetch can't wait. Instead a piece
of work is an attempt that either finishes or leaves no trace: one that asks for an answer not fetched
yet is undone, its requests are fetched by the page, and the whole work is attempted again."""
import json
import time
import urllib.parse

from . import sources

KEEP = 600  # seconds an answer is reused, so saving a fund right after looking it up asks nothing
_answers: dict[str, tuple[float, str]] = {}  # request -> (until, text)
_tap = None  # whose attempt is running
discarded = 0  # rows written by undone attempts, which total_changes still counts


class NotFetched(ValueError):
    """Not a SourceError, so a fetcher doesn't turn to its backup before the first source has answered."""


def _key(request: dict) -> str:
    return json.dumps(request, sort_keys=True)


def fetch(url: str, headers: dict | None = None, body: dict | None = None) -> str:
    """Stands in for sources._fetch."""
    request = {"url": url, "headers": headers or {}, "body": body}
    key, host = _key(request), urllib.parse.urlsplit(url).netloc
    until, text = _answers.get(key, (0, ""))
    if until > time.monotonic():
        return text
    if _tap is None or _tap.final or key in _tap.failed:
        raise sources.SourceError(f"{host}: {_tap and _tap.failed.get(key) or 'no answer'}")
    _tap.wanted[key] = request
    raise NotFetched(host)


class Tap:
    """One tap or one job, through all its attempts. Failures are remembered only here."""

    def __init__(self):
        self.wanted, self.failed, self.final = {}, {}, False

    def fill(self, requests: str, answers: str) -> None:
        """What web/net.js got for some of the wanted requests, both as JSON lists."""
        now = time.monotonic()
        for key in [k for k, (until, _) in _answers.items() if until <= now]:
            del _answers[key]
        for request, answer in zip(json.loads(requests), json.loads(answers)):
            if 200 <= answer.get("status", 0) < 300:
                _answers[_key(request)] = (now + KEEP, answer["body"])
            else:
                self.failed[_key(request)] = answer.get("error") or f"HTTP {answer['status']}"

    def close(self) -> None:
        """No more fetching: what is still missing fails like any source that is down."""
        self.final = True


async def attempt(tap: Tap, conn, cookies: dict, work):
    """-> (the result, None) if it stands, else (None, the requests to fetch as JSON)."""
    global _tap, discarded
    conn.commit()
    copy, jar, before = conn.serialize(), dict(cookies), conn.total_changes
    _tap, tap.wanted, result = tap, {}, None
    try:
        result = await work()
    except Exception:
        if not tap.wanted:
            raise
    finally:
        _tap = None
    if not tap.wanted:
        return result, None
    conn.rollback()
    discarded += conn.total_changes - before
    conn.deserialize(copy)
    cookies.clear()
    cookies.update(jar)
    return None, json.dumps(list(tap.wanted.values()))
