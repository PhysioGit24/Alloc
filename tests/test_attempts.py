"""The phone's way of fetching (app/attempts.py): an attempt that lacks an answer leaves no trace."""
import asyncio
import json
from datetime import datetime, timedelta, timezone

import pytest

from app import attempts, db, jobs, sources

FETCH_TASE_LIST = sources.fetch_tase_list  # conftest.py swaps it out in every test


@pytest.fixture
def relay(monkeypatch):
    monkeypatch.setattr(sources, "_fetch", attempts.fetch)
    monkeypatch.setattr(attempts, "_answers", {})
    conn = db.connect(":memory:")  # as on the phone; a WAL file can't be put back from a copy
    db.init(conn)
    return conn


def run(tap, conn, work, cookies=None):
    async def wrapped():
        return work()
    return asyncio.run(attempts.attempt(tap, conn, {} if cookies is None else cookies, wrapped))


def fill(tap, wanted, *answers):
    tap.fill(wanted, json.dumps(answers))


def test_a_missing_answer_undoes_everything_then_the_work_stands(relay):
    tap, cookies = attempts.Tap(), {"session": "before"}

    def work():
        with db.transaction(relay):
            db.set_setting(relay, "seen", "yes")
        cookies["session"] = "after"
        return sources._fetch("https://boi.org.il/x", {"a": "1"}, {"b": 2})

    before = relay.total_changes
    result, wanted = run(tap, relay, work, cookies)
    assert result is None and db.get_setting(relay, "seen") == "" and cookies == {"session": "before"}
    assert relay.total_changes - attempts.discarded <= before  # nothing for the page to save
    assert json.loads(wanted) == [{"url": "https://boi.org.il/x", "headers": {"a": "1"}, "body": {"b": 2}}]
    fill(tap, wanted, {"status": 200, "body": "answer"})
    assert run(tap, relay, work, cookies) == ("answer", None)
    assert db.get_setting(relay, "seen") == "yes" and cookies == {"session": "after"}
    # the answer is reused by the next tap, for ten minutes
    assert run(attempts.Tap(), relay, work, cookies) == ("answer", None)


def test_an_exception_on_the_way_is_undone_too(relay):
    def work():
        try:
            sources._fetch("https://boi.org.il/x")
        except ValueError:
            raise KeyError("the app tripped over the missing answer")

    assert run(attempts.Tap(), relay, work)[1]
    with pytest.raises(KeyError):
        run(attempts.Tap(), relay, lambda: {}["real"])


@pytest.mark.parametrize("answer, message", [({"status": 302, "body": ""}, "boi.org.il: HTTP 302"),
                                             ({"error": "timed out"}, "boi.org.il: timed out")])
def test_a_failure_is_a_source_error_for_that_tap_only(relay, answer, message):
    tap = attempts.Tap()

    def work():
        try:
            return sources._fetch("https://boi.org.il/x")
        except sources.SourceError as exc:
            return str(exc)

    fill(tap, run(tap, relay, work)[1], answer)
    assert run(tap, relay, work) == (message, None)
    assert run(attempts.Tap(), relay, work)[1]  # the next tap asks again


def test_a_closed_tap_stops_asking(relay):
    tap = attempts.Tap()
    tap.close()
    jobs_result = run(tap, relay, lambda: jobs.update_fx(relay))
    assert jobs_result == (None, None)
    assert relay.execute("SELECT last_error FROM source_status").fetchone()[0] == "boi.org.il: no answer"


def test_the_backup_is_not_asked_before_the_first_source_answers(relay):
    wanted = run(attempts.Tap(), relay, lambda: sources.fetch_maya("1234567"))[1]
    assert [r["url"] for r in json.loads(wanted)] == [sources.MAYA_SECURITY_URL]


def test_the_phone_brings_the_list_weekly_and_apart_from_the_job(relay, monkeypatch):
    monkeypatch.setenv("FD_LOCAL", "1")
    monkeypatch.setattr(sources, "fetch_tase_list", FETCH_TASE_LIST)

    def hosts(work):
        return {r["url"].split("/")[2] for r in json.loads(run(attempts.Tap(), relay, work)[1] or "[]")}

    assert hosts(lambda: jobs.daily(relay)) == {"boi.org.il", "api.cbs.gov.il", "query1.finance.yahoo.com"}
    assert hosts(lambda: jobs.update_fund_list(relay)) == {"api.tase.co.il"}

    def last_good(days):
        jobs._status(relay, "TASE fund list", None)
        with db.transaction(relay):
            relay.execute("UPDATE source_status SET last_ok = ?",
                          ((datetime.now(timezone.utc) - timedelta(days=days)).isoformat(),))

    last_good(6)
    assert hosts(lambda: jobs.update_fund_list(relay)) == set()
    last_good(8)
    assert hosts(lambda: jobs.update_fund_list(relay)) == {"api.tase.co.il"}
