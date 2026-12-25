"""The hourly updater: one full run a day, then only what failed."""
from datetime import date, timedelta

import pytest

from app import alerts, db, funds_list, jobs, sources, track_list


@pytest.fixture
def net(conn, monkeypatch):
    """Every fetch is faked and noted in `calls`; names in `down` fail. `time` is the job's clock."""
    class Net:
        calls, down, time, price = [], set(), "2026-10-20T01:00:00+00:00", 10.0

    def fake(name, value):
        def fetch(*args):
            key = args[0] if args else name
            Net.calls.append(key)
            if key in Net.down:
                raise sources.SourceError("down")
            return value()
        return fetch

    monkeypatch.setattr(jobs, "now", lambda: Net.time)
    monkeypatch.setattr(sources, "fetch_fx", fake("fx", lambda: []))
    monkeypatch.setattr(sources, "fetch_cbs_cpi", fake("cpi", lambda: []))
    monkeypatch.setattr(sources, "fetch_price", fake("price", lambda: ("ILS", [("2026-10-19", Net.price)])))
    monkeypatch.setattr(sources, "fetch_tase_list", fake("list", lambda: [
        {"number": "1", "name_he": "a", "name_en": "a", "symbol": "", "kind": "fund"}]))
    monkeypatch.setattr(funds_list, "refresh_fees", lambda c: Net.calls.append("fees"))
    monkeypatch.setattr(track_list, "due", lambda c, s: False)
    monkeypatch.setattr(sources, "_fetch", lambda url, *a: pytest.fail(f"real request: {url}"))
    for symbol in ("AAA", "BBB"):
        conn.execute("INSERT INTO accounts (name, bucket, price_source, symbol) VALUES (?, 'long', 'yahoo', ?)", ("Fund " + symbol, symbol))
    conn.commit()
    return Net


def test_later_run_fetches_only_what_failed(conn, net):
    net.down = {"BBB", "cpi"}
    jobs.daily(conn)
    assert {"fx", "cpi", "AAA", "BBB", "SPY", "list", "fees"} <= set(net.calls)
    net.calls.clear()
    jobs.daily(conn)
    assert sorted(net.calls) == ["BBB", "cpi"]


def test_nothing_is_requested_or_redone_when_all_succeeded(conn, net, monkeypatch):
    jobs.daily(conn)
    net.calls.clear()
    monkeypatch.setattr(jobs, "_apply", lambda *a: pytest.fail("nothing new"))
    jobs.daily(conn)
    assert net.calls == []


def test_nothing_new_leaves_alerts_alone(conn, net, monkeypatch):
    net.down = {"BBB"}
    jobs.daily(conn)
    monkeypatch.setattr(jobs, "_apply", lambda *a: pytest.fail("nothing new"))
    jobs.daily(conn)


def test_crashed_full_run_is_repeated_in_full(conn, net, monkeypatch):
    with monkeypatch.context() as m:
        m.setattr(jobs, "fill_start_prices", lambda c: 1 / 0)
        with pytest.raises(ZeroDivisionError):
            jobs.daily(conn)
    net.calls.clear()
    jobs.daily(conn)
    assert {"fx", "AAA", "fees"} <= set(net.calls)


def test_next_day_and_forced_runs_are_full(conn, net):
    jobs.daily(conn)
    for full, time in ((True, net.time), (False, "2026-10-21T05:00:00+00:00")):
        net.calls.clear()
        net.time = time
        jobs.daily(conn, full)
        assert {"fx", "AAA", "fees"} <= set(net.calls)


def test_retry_adds_no_second_estimate_the_same_day(conn, net):
    conn.execute("INSERT INTO snapshots (account_id, date, balance, kind, created_at) VALUES (1, '2026-10-01', 1000, 'entered', 'x')")
    conn.execute("INSERT INTO market_data VALUES ('yahoo', 'AAA', '2026-10-01', 'price', 8.0, 'ILS', 'x')")
    conn.commit()
    net.down = {"BBB"}
    jobs.daily(conn)
    net.down, net.price = set(), 12.0
    jobs.daily(conn)
    assert conn.execute("SELECT COUNT(*) FROM snapshots WHERE kind = 'estimated'").fetchone()[0] == 1


def test_reopened_move_alert_is_not_pushed_twice(conn, monkeypatch):
    today, key = date.today(), "move:1:x"
    for found in ({key: ("anomaly", "m")}, {}, {key: ("anomaly", "m")}):
        monkeypatch.setattr(alerts, "evaluate", lambda *a, f=found: f)
        alerts.refresh(conn, today)
        with db.transaction(conn):
            conn.execute("UPDATE alerts SET notified = 1 WHERE resolved_at IS NULL")
    assert conn.execute("SELECT notified, resolved_at FROM alerts").fetchone()[:] == (1, None)
