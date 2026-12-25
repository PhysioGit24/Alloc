"""What the preview and review of the price work found."""
from datetime import date, datetime, timedelta, timezone

import pytest

from app import alerts, db, history, jobs, lookup, sources, watch

HE = [{"Id": 1159250, "Name": "אינ.סל S&P500", "Smb": "אנ.סז1", "Type": 1, "SubTypeDesc": "קרן סל", "ISIN": "IE00B3YCGJ38"}]
EN = [{"Id": 1159250, "Name": "INVESCO S&P500 UCITS", "Smb": "IN.FF1"}]
TODAY = date.today()
DAY = TODAY.isoformat()


def ago(days):
    return (TODAY - timedelta(days=days)).isoformat()


def down(*args):
    raise sources.SourceError("down")


@pytest.fixture
def net(conn, monkeypatch):
    """No network: fetches succeed and are noted in `calls`. `time` is the job's clock."""
    class Net:
        calls, time = [], "2026-10-20T06:00:00+00:00"

    def fake(name, value):
        return lambda *a: Net.calls.append(a[0] if a else name) or value
    monkeypatch.setattr(jobs, "now", lambda: Net.time)
    monkeypatch.setattr(sources, "fetch_fx", fake("fx", []))
    monkeypatch.setattr(sources, "fetch_cbs_cpi", fake("cpi", []))
    monkeypatch.setattr(sources, "fetch_price", fake("price", ("ILS", [("2026-10-19", 10.0)])))
    monkeypatch.setattr(sources, "fetch_tase_list", lambda: sources.parse_tase_list(HE, EN))
    monkeypatch.setattr(sources, "_fetch", down)
    return Net


def account(conn, source="yahoo", symbol="AAA"):
    conn.execute("INSERT INTO accounts (name, bucket, price_source, symbol) VALUES ('Fund', 'long_term', ?, ?)", (source, symbol))
    conn.commit()


# 1. the TASE backup needs the English ticker

def test_backup_uses_the_english_ticker_from_a_list_fetched_the_same_run(conn, net, monkeypatch):
    account(conn, "maya", "1159250")
    monkeypatch.setattr(sources, "fetch_maya", down)
    asked = []
    stamp = int(datetime(2026, 10, 19, 7, tzinfo=timezone.utc).timestamp())
    monkeypatch.setattr(sources, "_get_json", lambda url, *a: asked.append(url) or {"chart": {"result": [
        {"meta": {"currency": "ILA"}, "timestamp": [stamp], "indicators": {"quote": [{"close": [1234.0]}]}}]}})
    jobs.daily(conn)
    assert asked and "/IN-FF1.TA?" in asked[0]
    assert conn.execute("SELECT value FROM market_data WHERE source = 'maya'").fetchone()[0] == 12.34
    assert tuple(conn.execute("SELECT symbol, symbol_en FROM fund_list").fetchone()) == ("אנ.סז1", "IN.FF1")


def test_english_ticker_column_is_added_to_an_old_table(conn):
    conn.execute("DROP TABLE fund_list")
    conn.execute("CREATE TABLE fund_list (number TEXT PRIMARY KEY, name_he TEXT, name_en TEXT, symbol TEXT, kind TEXT, search TEXT, "
                 "isin TEXT NOT NULL DEFAULT '')")
    db.init(conn)
    assert "symbol_en" in {r[1] for r in conn.execute("PRAGMA table_info(fund_list)")}


# 2. a first run after noon records what it got

def test_first_run_after_noon_records_the_real_count_and_keeps_it(conn):
    for symbol in ("A", "B"):
        account(conn, symbol=symbol)
    conn.execute("INSERT INTO price_runs VALUES ('2026-10-19', 2, 2)")
    conn.execute("INSERT INTO source_status (source, last_ok) VALUES ('yahoo A', '2026-10-20T13:00:00')")
    watch.record_run(conn, datetime(2026, 10, 20, 13, tzinfo=timezone.utc))
    conn.execute("INSERT INTO source_status (source, last_ok) VALUES ('yahoo B', '2026-10-20T14:00:00')")
    watch.record_run(conn, datetime(2026, 10, 20, 14, tzinfo=timezone.utc))
    assert tuple(conn.execute("SELECT * FROM price_runs WHERE day = '2026-10-20'").fetchone()) == ("2026-10-20", 1, 2)


# 3. a retry corrects the day's estimate

def test_a_changed_estimate_is_appended_and_the_newest_one_counts(conn):
    account(conn)
    conn.execute("INSERT INTO snapshots (id, account_id, date, balance, kind, created_at) VALUES (new_id(), 1, ?, 1000, 'entered', 'x')", (ago(5),))
    conn.commit()
    price = lambda day, value: lookup.cache_rows(conn, "yahoo", "AAA", "price", "ILS", [(day, value)])
    estimated = lambda: [r[0] for r in conn.execute("SELECT balance FROM snapshots WHERE kind = 'estimated' ORDER BY id")]
    price(ago(5), 10.0)
    price(ago(1), 11.0)
    jobs.record_estimates(conn)
    jobs.record_estimates(conn)
    assert estimated() == [1100]
    for value in (12.0, 10.0):  # the last one is back at the entered balance
        price(DAY, value)
        jobs.record_estimates(conn)
    assert estimated() == [1100, 1200, 1000]
    assert history.timeline(conn)[-1] == (DAY, 1000)
    price((TODAY + timedelta(days=1)).isoformat(), 20.0)
    move = alerts.evaluate(conn, TODAY + timedelta(days=1))[f"move:1:{(TODAY + timedelta(days=1)).isoformat()}"][1]
    assert "100" in move  # 2000 against the newest estimate, 1000


# 4. a new price with nothing near it is compared with the latest

def test_newer_price_with_nothing_in_the_window_is_compared_with_the_latest(conn):
    lookup.cache_rows(conn, "maya", "111", "price", "ILS", [(ago(40), 12.0)])
    with pytest.raises(sources.SourceError):
        lookup.cache_rows(conn, "maya", "111", "price", "ILS", [(DAY, 1200.0)])
    lookup.cache_rows(conn, "maya", "111", "price", "ILS", [(ago(7300), 0.12)])  # an old start price may be far lower


# 5. a new day's full run waits for 05:00 UTC

def ran(net, conn, time, full=False):
    net.calls.clear()
    net.time = time
    jobs.daily(conn, full)
    return sorted(net.calls)


def test_full_run_waits_for_five_but_missing_prices_are_retried(conn, net, monkeypatch):
    account(conn, symbol="AAA")
    account(conn, symbol="BBB")
    ok = sources.fetch_price
    monkeypatch.setattr(sources, "fetch_price", lambda s: down() if s == "BBB" else ok(s))
    assert "AAA" in ran(net, conn, "2026-10-20T01:00:00+00:00")  # a new install fetches at once
    monkeypatch.setattr(sources, "fetch_price", ok)
    pushed = []
    monkeypatch.setattr(alerts, "notify", lambda c: pushed.append(1))
    assert ran(net, conn, "2026-10-21T04:59:00+00:00") == ["BBB"]
    assert pushed == []  # nobody is woken at night
    assert db.get_setting(conn, "last_run_at").startswith("2026-10-21T04:59")  # so the 26-hour watch stays quiet
    assert ran(net, conn, "2026-10-21T04:59:30+00:00") == []
    assert {"AAA", "BBB", "fx"} <= set(ran(net, conn, "2026-10-21T05:00:00+00:00"))
    assert pushed == [1]
    assert {"AAA", "fx"} <= set(ran(net, conn, "2026-10-22T01:00:00+00:00", full=True))
