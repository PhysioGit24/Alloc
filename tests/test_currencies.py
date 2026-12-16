"""GBP and EUR funds: pence and cents become full currency before anything converts them to shekels."""
import pytest

from app import estimates, lookup, portfolio, sources
from test_fund_groups import add_account, enter


@pytest.mark.parametrize("cur,out", [("GBp", ("GBP", 1.5)), ("GBX", ("GBP", 1.5)), ("ILA", ("ILS", 1.5)), ("ILa", ("ILS", 1.5)),
                                     ("USc", ("USD", 1.5)), ("EUc", ("EUR", 1.5)), ("GBP", ("GBP", 150)), ("eur", ("EUR", 150)),
                                     ("USD", ("USD", 150)), ("ils", ("ILS", 150))])
def test_in_major_units(cur, out):
    assert estimates.in_major_units(cur, 150) == out


def test_parse_boi_gbp_and_eur():
    rows = sources.parse_boi({"exchangeRates": [
        {"key": "GBP", "currentExchangeRate": 4.6, "unit": 1, "lastUpdate": "2026-10-16T12:00:00"},
        {"key": "EUR", "currentExchangeRate": 4.0, "unit": 1, "lastUpdate": "2026-10-16T12:00:00"}]})
    assert rows == [("2026-10-16", "GBP", 4.6), ("2026-10-16", "EUR", 4.0)]


def _fx(conn):
    conn.executemany("INSERT INTO fx (date, currency, rate) VALUES ('2026-10-17', ?, ?)", [("GBP", 4.0), ("EUR", 3.0)])


def test_lookup_of_a_pence_fund_is_in_pounds(conn, monkeypatch):
    monkeypatch.setattr(sources, "fetch_price_info", lambda s: {"name": "iShares MSCI World", "currency": "GBp", "rows": [("2026-10-17", 550.0)]})
    out = lookup.lookup(conn, "IMID.L")
    assert (out["currency"], out["price"], out["exposure_currency"]) == ("GBP", 5.5, "GBP")


def test_pence_fund_converts_to_shekels(conn):
    _fx(conn)
    conn.execute("INSERT INTO market_data VALUES ('yahoo', 'P', '2026-10-17', 'price', 550.0, 'GBp', 'x')")
    acc = {"price_source": "yahoo", "symbol": "P", "currency": "GBP"}
    assert portfolio.market_price(conn, acc) == round(5.5 * 4.0 * 100)
    assert portfolio.price_line(conn, acc) == [("2026-10-17", 2200)]
    a = add_account(conn, "UK", "long_term", price_source="yahoo", symbol="P", currency="GBp", shares=10.0)
    enter(conn, a, 1, "2026-10-01")
    assert estimates.all_estimates(conn)[a].value == 10 * 2200


def test_eur_fund_converts_to_shekels(conn):
    _fx(conn)
    conn.execute("INSERT INTO market_data VALUES ('yahoo', 'E', '2026-10-17', 'price', 20.0, 'EUR', 'x')")
    acc = {"price_source": "yahoo", "symbol": "E", "currency": "EUR"}
    assert portfolio.market_price(conn, acc) == 6000
    assert portfolio.price_line(conn, acc) == [("2026-10-17", 6000)]
    a = add_account(conn, "EU", "long_term", price_source="yahoo", symbol="E", currency="EUR", shares=10.0)
    enter(conn, a, 1, "2026-10-01")
    assert estimates.all_estimates(conn)[a].value == 60000
