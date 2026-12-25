"""When every source fails, people see what is old, never who failed or why."""
from datetime import date, timedelta

import pytest

from app import alerts, db, funds_list, i18n, jobs, logic, sources, track_list

ERROR = "ZZBOOM-502"
TODAY = date.today()
OLD = (TODAY - timedelta(days=30)).isoformat()
LABELS = ["yahoo ", "maya ", "gemelnet ", "pensianet ", "Bank of Israel", "CBS ", "TASE fund list", "track list", "failing"]
PAGES = ["/", "/tracks", "/accounts", "/networth", "/retirement", "/goals", "/exposure", "/calculator",
         "/settings", f"/year/{TODAY.year}"]
FUNDS = [("Alpha", "yahoo", "AAA"), ("Beta", "maya", "111"), ("Gamma", "gemelnet", "222"), ("Delta", "pensianet", "333")]


def break_everything(conn, monkeypatch):
    def fail(*args, **kwargs):
        raise sources.SourceError(ERROR)
    for name in ("fetch_fx", "fetch_cbs_cpi", "fetch_price", "fetch_price_info", "fetch_maya", "fetch_fund_returns",
                 "fetch_fund_info", "fetch_price_on", "fetch_fx_on", "fetch_tase_list", "fetch_tracks"):
        monkeypatch.setattr(sources, name, fail)
    monkeypatch.setattr(sources, "_fetch", fail)
    monkeypatch.setattr(funds_list, "refresh_fees", fail)
    monkeypatch.setattr(track_list, "due", lambda c, s: True)
    for name, source, symbol in FUNDS:
        conn.execute("INSERT INTO accounts (name, bucket, price_source, symbol) VALUES (?, 'long_term', ?, ?)",
                     (name, source, symbol))
    conn.execute("INSERT INTO market_data VALUES ('yahoo', 'AAA', ?, 'price', 10, 'ILS', 'x')", (OLD,))
    conn.commit()
    jobs.daily(conn)
    conn.execute("UPDATE source_status SET last_ok = ?", (OLD,))
    conn.commit()


def clean(text):
    return [w for w in [ERROR, *LABELS] if w in text]


def test_pages_and_alerts_name_funds_not_sources(client, monkeypatch):
    break_everything(client.db, monkeypatch)
    messages = [m for _, m in alerts.evaluate(client.db).values()]
    assert not clean(" ".join(messages))
    for name, _, _ in FUNDS:
        assert sum(name in m for m in messages if "balance" not in m) == 1, (name, messages)
    assert f"Alpha's price is from {logic.fmt_date_label(OLD)}." in messages
    assert "Exchange rates haven't arrived yet." in messages
    assert "The S&P 500 comparison has no prices yet." in messages
    for lang in ("en", "he"):
        client.users["Alex"]["language"] = lang
        assert ("המחיר של" in client.get("/").text) == (lang == "he")
        for path in PAGES:
            r = client.get(path)
            assert r.status_code == 200 and not clean(r.text), (path, clean(r.text))


@pytest.mark.parametrize("english", [
    "Alpha's price is from 3 Dec 2026.", "Gamma's returns are from Oct 2026.", "No returns found for Gamma. Check its number.",
    "Exchange rates are from 3 Dec 2026.", "Exchange rates haven't arrived yet.",
    "The consumer price index is from Oct 2026.", "The consumer price index hasn't arrived yet.",
    "The S&P 500 comparison is from 3 Dec 2026.", "The S&P 500 comparison has no prices yet.",
    "The fund search list is from 3 Dec 2026.", "The fund search list hasn't arrived yet.",
])
def test_every_new_sentence_is_in_hebrew(english):
    hebrew = i18n.tr(english, "he")
    for name in ("Alpha", "Gamma", "S&P"):
        hebrew = hebrew.replace(name, "")
    assert not any("a" <= c.lower() <= "z" for c in hebrew), hebrew


def test_dated_data_and_one_alert_when_the_benchmark_is_also_a_fund(conn):
    conn.execute("INSERT INTO fx VALUES (?, 'USD', 3.6)", (OLD,))
    conn.execute("INSERT INTO accounts (name, bucket, price_source, symbol) VALUES ('Index', 'long_term', 'yahoo', 'SPY')")
    conn.execute("INSERT INTO market_data VALUES ('yahoo', 'SPY', ?, 'price', 500, 'USD', 'x')", (OLD,))
    for label in ("yahoo SPY", "Bank of Israel rates"):
        conn.execute("INSERT INTO source_status (source, last_ok) VALUES (?, ?)", (label, OLD))
    found = alerts.evaluate(conn)
    assert found["data:fx"][1] == f"Exchange rates are from {logic.fmt_date_label(OLD)}."
    assert "data:benchmark" not in found and "price:1" in found


def test_old_wording_is_resolved_after_an_upgrade(client):
    client.db.execute("INSERT INTO alerts (key, kind, message, created_at) VALUES "
                      "('source:yahoo X', 'stale', 'yahoo X hasn''t updated since 1 Oct 2026', 'x')")
    client.db.commit()
    assert "yahoo X" not in client.get("/").text  # before the next run has refreshed anything
    alerts.refresh(client.db)
    assert client.db.execute("SELECT resolved_at FROM alerts WHERE key = 'source:yahoo X'").fetchone()[0]
