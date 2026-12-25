"""Yahoo as Maya's backup, and refusing prices in the wrong unit."""
from datetime import date, datetime, timedelta, timezone

import pytest

from app import db, funds_list, jobs, lookup, sources

TODAY = date.today()
DAY = TODAY.isoformat()


def ago(days):
    return (TODAY - timedelta(days=days)).isoformat()


def fail(*a):
    raise sources.SourceError("down")


def chart(currency, close):
    stamp = int(datetime(TODAY.year, TODAY.month, TODAY.day, 7, tzinfo=timezone.utc).timestamp())
    return {"chart": {"result": [{"meta": {"currency": currency}, "timestamp": [stamp],
                                  "indicators": {"quote": [{"close": [close]}]}}]}}


def store(conn, day, value, currency="ILS"):
    lookup.cache_rows(conn, "maya", "111", "price", currency, [(day, value)])


def prices(conn):
    return [tuple(r) for r in conn.execute("SELECT date, value, currency FROM market_data WHERE symbol = '111' ORDER BY date")]


def error(conn):
    return conn.execute("SELECT last_error FROM source_status WHERE source = 'maya 111'").fetchone()[0]


@pytest.fixture
def maya_down(conn, monkeypatch):
    conn.execute("INSERT INTO accounts (name, bucket, price_source, symbol) "
                 "VALUES ('F', 'long', 'maya', '111')")
    monkeypatch.setattr(sources, "fetch_maya", fail)
    monkeypatch.setattr(sources, "fetch_price", fail)  # the S&P 500 benchmark
    monkeypatch.setenv("FD_TWELVEDATA_KEY", "k")
    monkeypatch.setattr(sources, "fetch_price_twelvedata", lambda s: pytest.fail("Yahoo only"))
    return conn


def listed(conn, symbol="IN.FF1"):
    funds_list.refresh(conn, sources.parse_tase_list([{"Id": 111, "Name": "a", "Smb": "אנ.סז1", "Type": 1, "SubTypeDesc": "קרן סל"}],
                                                     [{"Id": 111, "Name": "a", "Smb": symbol}]))


def yahoo(monkeypatch, currency, close):
    asked = []
    monkeypatch.setattr(sources, "_get_json", lambda url, *a: asked.append(url) or chart(currency, close))
    return asked


@pytest.mark.parametrize("currency, close", [("ILA", 1234.0), ("ILS", 12.34)])
def test_maya_down_gives_yahoo_price_in_ils(maya_down, monkeypatch, currency, close):
    listed(maya_down)
    asked = yahoo(monkeypatch, currency, close)
    jobs.update_accounts(maya_down)
    assert prices(maya_down) == [(DAY, 12.34, "ILS")]
    assert error(maya_down) is None
    assert len(asked) == 1 and "/IN-FF1.TA?" in asked[0] and "interval=1d" in asked[0]


def test_other_currency_is_refused(maya_down, monkeypatch):
    listed(maya_down)
    store(maya_down, ago(1), 12.0)
    yahoo(monkeypatch, "USD", 12.0)
    jobs.update_accounts(maya_down)
    assert prices(maya_down) == [(ago(1), 12.0, "ILS")]
    assert "not ILA or ILS" in error(maya_down)


@pytest.mark.parametrize("symbol", ["", "IN.FF1"])
def test_no_ticker_or_yahoo_down_keeps_last_price(maya_down, monkeypatch, symbol):
    listed(maya_down, symbol)
    store(maya_down, ago(1), 12.0)
    asked = []
    monkeypatch.setattr(sources, "_get_json", lambda url, *a: asked.append(url) or fail())
    jobs.update_accounts(maya_down)
    assert prices(maya_down) == [(ago(1), 12.0, "ILS")]
    assert error(maya_down).startswith("down")
    assert bool(asked) == bool(symbol)


@pytest.mark.parametrize("stored_day", [0, 10])
@pytest.mark.parametrize("factor", [100, 0.01])
def test_100x_series_is_refused(conn, stored_day, factor):
    store(conn, ago(stored_day), 12.0)
    with pytest.raises(sources.SourceError):
        store(conn, DAY, 12.1 * factor)
    assert prices(conn) == [(ago(stored_day), 12.0, "ILS")]


def test_100x_new_day_beside_matching_overlap_is_refused(conn):
    store(conn, ago(1), 12.0)
    with pytest.raises(sources.SourceError):
        lookup.cache_rows(conn, "maya", "111", "price", "ILS", [(ago(1), 12.0), (DAY, 1200.0)])
    assert prices(conn) == [(ago(1), 12.0, "ILS")]


@pytest.mark.parametrize("day, value, currency", [(DAY, 1.2, "ILS"), (DAY, 120.0, "ILS"), (DAY, 1200.0, "ILA")])
def test_split_and_relabelled_unit_are_accepted(conn, day, value, currency):
    store(conn, DAY, 12.0)
    store(conn, day, value, currency)
    assert prices(conn) == [(DAY, value, currency)]


def test_older_than_the_window_is_not_compared(conn):
    store(conn, DAY, 1200.0)
    store(conn, ago(11), 12.0)
    assert len(prices(conn)) == 2


def test_job_records_the_refusal_and_keeps_old_prices(maya_down, monkeypatch):
    store(maya_down, ago(1), 12.0)
    monkeypatch.setattr(sources, "fetch_maya", lambda s: ("ILS", [(DAY, 1200.0)]))
    jobs.update_accounts(maya_down)
    assert prices(maya_down) == [(ago(1), 12.0, "ILS")]
    assert "units mixed up" in error(maya_down)


def test_start_price_refusal_does_not_stop_the_job(conn, monkeypatch):
    conn.execute("INSERT INTO accounts (name, bucket, price_source, symbol) "
                 "VALUES ('F', 'long', 'maya', '111')")
    store(conn, DAY, 12.0)
    monkeypatch.setattr(jobs.logic, "latest_balances",
                        lambda c: {r["id"]: {"id": 1, "balance": 5, "date": ago(1)} for r in c.execute("SELECT id FROM accounts")})
    monkeypatch.setattr(sources, "fetch_price_on", lambda *a: ("ILS", 1200.0))
    jobs.fill_start_prices(conn)
    assert prices(conn) == [(DAY, 12.0, "ILS")]


def test_fund_prices_stored_in_agorot_are_divided_once(conn):
    conn.execute("DELETE FROM settings WHERE key = 'maya_funds_rescaled'")  # as on an install from before
    conn.executemany("INSERT INTO fund_list VALUES (?, '', '', '', ?, '', '', '')",
                     [("5100001", "fund"), ("5200002", "stock")])
    old = {"5100001": 226.0, "5300003": 150.0, "5200002": 40.0, "1183441": 2.5}
    for symbol, value in old.items():
        lookup.cache_rows(conn, "maya", symbol, "price", "ILS", [(ago(1), value)])
    db.init(conn)
    db.init(conn)
    stored = dict(conn.execute("SELECT symbol, value FROM market_data").fetchall())
    assert stored == {"5100001": 2.26, "5300003": 1.5, "5200002": 40.0, "1183441": 2.5}
    lookup.cache_rows(conn, "maya", "5100001", "price", "ILS", [(DAY, 2.28)])
