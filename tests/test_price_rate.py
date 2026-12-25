"""The share of prices fetched by noon UTC."""
from datetime import datetime, timedelta, timezone

import pytest

from app import jobs, sources, watch


def at(day, hour=6):
    return datetime(2026, 10, day, hour, tzinfo=timezone.utc)


def funds(conn, n=16, ok=15, day=20):
    for i in range(n):
        conn.execute("INSERT INTO accounts (name, bucket, price_source, symbol) VALUES ('F', 'long', 'yahoo', ?)", (f"S{i}",))
    conn.execute("INSERT INTO accounts (name, bucket, price_source, symbol) VALUES ('G', 'long', 'gemelnet', '7')")
    conn.execute("INSERT INTO accounts (name, bucket, price_source, symbol) VALUES ('Again', 'long', 'yahoo', 'S0')")
    for i in range(ok):
        conn.execute("INSERT INTO source_status (source, last_ok) VALUES (?, ?)", (f"yahoo S{i}", at(day).isoformat()))
    conn.commit()


def rows(conn):
    return [tuple(r) for r in conn.execute("SELECT * FROM price_runs ORDER BY day")]


def test_15_of_16_is_stored(conn):
    funds(conn)
    watch.record_run(conn, at(20))
    assert rows(conn) == [("2026-10-20", 15, 16)]


def test_row_follows_runs_until_noon_then_freezes(conn):
    funds(conn)
    watch.record_run(conn, at(20, 1))
    conn.execute("INSERT INTO source_status (source, last_ok) VALUES ('yahoo S15', ?)", (at(20).isoformat(),))
    watch.record_run(conn, at(20, 11))
    assert rows(conn) == [("2026-10-20", 16, 16)]
    conn.execute("UPDATE source_status SET last_ok = NULL")
    watch.record_run(conn, at(20, 12))
    assert rows(conn) == [("2026-10-20", 16, 16)]


def test_after_noon_without_a_row(conn):
    funds(conn)
    watch.record_run(conn, at(20, 13))  # the table's first day is not counted
    assert rows(conn) == []
    watch.record_run(conn, at(20, 6))
    watch.record_run(conn, at(21, 13))
    assert rows(conn)[-1] == ("2026-10-21", 0, 16)


def test_a_missing_day_counts_as_nothing_fetched(conn):
    conn.executemany("INSERT INTO price_runs VALUES (?, ?, ?)", [("2026-10-18", 4, 4), ("2026-10-20", 8, 8)])
    assert watch.rate(conn, at(20, 12)) == (12 / 16, 3)  # the 19th: 0 of the 18th's 4
    assert watch.rate(conn, at(20, 11)) == (4 / 8, 2)    # today's noon hasn't passed
    assert watch.rate(conn, at(21, 12)) == (12 / 24, 4)


def test_window_is_30_days_and_keeps_the_total_from_before_it(conn):
    conn.execute("INSERT INTO price_runs VALUES ('2026-08-01', 5, 5)")
    assert watch.rate(conn, at(20, 12)) == (0.0, 30)
    conn.execute("INSERT INTO price_runs VALUES ('2026-10-20', 5, 5)")
    assert watch.rate(conn, at(20, 12)) == (5 / 150, 30)


@pytest.mark.parametrize("row", [None, ("2026-10-19", 0, 0), ("2026-10-20", 1, 1)])
def test_no_data_has_no_rate(conn, row):
    if row:
        conn.execute("INSERT INTO price_runs VALUES (?, ?, ?)", row)
    assert watch.rate(conn, at(20, 11)) is None


def test_daily_records_and_check_sources_prints(conn, monkeypatch, capsys):
    monkeypatch.setattr(jobs, "now", lambda: at(20).isoformat())
    monkeypatch.setattr(sources, "_fetch", lambda *a: (_ for _ in ()).throw(sources.SourceError("down")))
    jobs.daily(conn)
    assert rows(conn) == [("2026-10-20", 0, 0)]
    conn.execute("DELETE FROM price_runs")
    jobs.check_sources(conn)
    assert "30-day price rate: no data yet" in capsys.readouterr().out
    conn.execute("INSERT INTO price_runs VALUES (?, 15, 16)", ((datetime.now(timezone.utc) - timedelta(days=1)).date().isoformat(),))
    jobs.check_sources(conn)
    assert "30-day price rate: " in capsys.readouterr().out
