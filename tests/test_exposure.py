"""Where the money sits, by market and by currency, across every bucket."""
from app import alerts, db, exposure, logic, makeup
from conftest import plain


def add(conn, name, bucket, **kw):
    cols = {"name": name, "bucket": bucket, **kw}
    conn.execute(f"INSERT INTO accounts ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})", list(cols.values()))
    conn.commit()
    return conn.execute("SELECT id FROM accounts WHERE name = ?", (name,)).fetchone()["id"]


def enter(conn, acc_id, balance, on):
    s = logic.get_or_create_session(conn, on[:7])
    logic.save_balances(conn, s, {acc_id: balance}, "A", on_date=on)


# ---- backfill (app/db.py's init()) ------------------------------------------------

def test_exposure_backfill_matches_well_known_funds(conn):
    sp500 = add(conn, "Invesco S&P 500 UCITS ETF", "long_term")
    ibit = add(conn, "IBIT", "long_term", currency="USD")
    unmatched = add(conn, "Some Weird Fund", "long_term")
    db.init(conn)  # the backfill runs every init(), only ever touching empty values
    rows = {r["id"]: r for r in conn.execute("SELECT * FROM accounts")}
    assert rows[sp500]["exposure_market"] == "us_large" and rows[sp500]["exposure_currency"] == "USD"
    assert rows[ibit]["exposure_market"] == "crypto"
    assert rows[unmatched]["exposure_market"] == ""  # never guessed


def test_exposure_backfill_never_overwrites_an_explicit_choice(conn):
    acc = add(conn, "Invesco S&P 500 UCITS ETF", "long_term", exposure_market="bonds")  # a deliberately odd tag
    db.init(conn)
    assert conn.execute("SELECT exposure_market FROM accounts WHERE id = ?", (acc,)).fetchone()["exposure_market"] == "bonds"


# ---- grouping ---------------------------------------------------------------------

def test_breakdown_by_market_keeps_untagged_apart_and_can_leave_out_pension(conn):
    for name, bucket, market, agorot in (("A", "long_term", "us_large", 100_00), ("B", "long_term", "us_large", 50_00),
                                         ("C", "long_term", "", 30_00), ("P", "pension", "bonds", 500_00)):
        enter(conn, add(conn, name, bucket, exposure_market=market), agorot, "2026-01-01")
    assert exposure.breakdown(conn, "market") == {"US large-cap": 150_00, "Untagged": 30_00, "Bonds": 500_00}
    assert exposure.breakdown(conn, "market", include_pension=False) == {"US large-cap": 150_00, "Untagged": 30_00}


def test_max_market_share_and_alert_threshold(conn):
    a = add(conn, "Big", "long_term", exposure_market="us_tech")
    enter(conn, a, 800_00, "2026-01-01")
    b = add(conn, "Small", "long_term", exposure_market="bonds")
    enter(conn, b, 200_00, "2026-01-01")
    market, pct = exposure.max_market_share(conn)
    assert market == "US tech" and pct == 80.0

    found = alerts.evaluate(conn)
    assert "exposure:concentration" in found  # 80% > the default 70% threshold

    db.set_setting(conn, "exposure_max_pct", "90")
    found = alerts.evaluate(conn)
    assert "exposure:concentration" not in found  # 80% is under a 90% threshold


def test_the_alert_counts_all_the_money_like_the_exposure_page(conn):
    enter(conn, add(conn, "Tech", "long_term", exposure_market="us_tech"), 200_00, "2026-01-01")
    enter(conn, add(conn, "Who knows", "pension"), 800_00, "2026-01-01")
    assert exposure.max_market_share(conn) == ("US tech", 20.0)
    assert "exposure:concentration" not in alerts.evaluate(conn)


def test_max_market_share_none_when_nothing_tagged(conn):
    a = add(conn, "Untagged", "long_term")
    enter(conn, a, 100_00, "2026-01-01")
    assert exposure.max_market_share(conn) is None
    assert "exposure:concentration" not in alerts.evaluate(conn)


# ---- route --------------------------------------------------------------------------

def test_pension_toggle_only_shows_when_it_changes_something(client):
    fund(client.db, "Who knows", 100_00)
    page = plain(client.get("/exposure?by=market").text)
    assert "Who knows" in page and "Not known yet" in page
    assert "include_pension=0" not in page.split("breakdowns")[0].split("</nav>")[-1] and "No pension or Keren Hishtalmut" in page
    study = add(client.db, "Example Hishtalmut S&P 500", "hishtalmut")
    enter(client.db, study, 500_00, "2026-01-01")
    page = plain(client.get("/exposure").text)
    assert "United States: ₪500" in page
    page = plain(client.get("/exposure?include_pension=0").text)
    assert 'href="/exposure?include_pension=0" aria-current="true"' in page and "United States" not in page


def test_counts_what_a_fund_invests_in_not_who_manages_or_lists_it(conn):
    """An S&P 500 fund run in Israel and quoted in shekels is US dollars; Europe isn't ILS."""
    add_sp = add(conn, "אקסלנס השתלמות S&P 500", "hishtalmut", currency="ILS", exposure_currency="ILS")
    enter(conn, add_sp, 100_00, "2026-01-01")
    assert exposure.breakdown(conn, "country") == {"United States": 100_00}
    assert exposure.breakdown(conn, "currency") == {"US dollar": 100_00}
    assert exposure.breakdown(conn, "market") == {"US large-cap": 100_00}
    fund(conn, "iShares Core MSCI Europe UCITS ETF EUR", 100_00, currency="ILS")
    assert "Shekel" not in exposure.breakdown(conn, "currency")
    fund(conn, "קסם אקטיב כספית שקלית", 70_00, currency="ILS")
    assert exposure.breakdown(conn, "currency")["Shekel"] == 70_00


# ---- looking inside funds (app/makeup.py) ---------------------------------------------

def fund(conn, name, amount, **kw):
    acc = add(conn, name, "long_term", **kw)
    enter(conn, acc, amount, "2026-01-01")
    return conn.execute("SELECT * FROM accounts WHERE id = ?", (acc,)).fetchone()


def test_profiles_add_up_to_about_100():
    for key, p in makeup.PROFILES.items():
        for split in (p["sectors"], p["countries"]):
            assert split is None or 97.5 < sum(split.values()) < 100.1, key
        assert set(p["countries"] or {}) <= set(makeup.REGION_OF) | {makeup.NO_COUNTRY}, key


def test_recognises_funds_by_ticker_name_and_tag(conn):
    for name, kw, expected in [
        ("IMID", {"symbol": "IMID.L"}, "acwi_imi"), ("iShares MSCI ACWI UCITS ETF", {}, "acwi"),
        ("iShares Core MSCI Europe UCITS ETF EUR", {}, "europe"), ("קסם אקטיב כספית שקלית", {}, "il_cash"),
        ("קסם ETF תלגוב-שקלי 2", {}, "il_bonds"), ("Mystery", {"exposure_market": "gold"}, "gold"),
        ("TASE 5117700", {"symbol": "5117700"}, "il_cash"),
        ("Who knows", {}, None), ("S&P 500 but not", {"exposure_index": "europe"}, "europe"),
    ]:
        acc = add(conn, name, "long_term", **kw)
        assert makeup.profile_key(conn.execute("SELECT * FROM accounts WHERE id = ?", (acc,)).fetchone()) == expected, name


def test_every_breakdown_adds_up_to_the_same_total(conn):
    fund(conn, "IMID", 333_33)
    fund(conn, "QQQ", 1_000_01)
    fund(conn, "SGOL", 77_77)
    fund(conn, "Who knows", 55_55)
    for kind in exposure.BREAKDOWNS:
        assert sum(exposure.breakdown(conn, kind).values()) == 1_466_66, kind


def test_breakdown_splits_one_fund_and_never_guesses(conn):
    fund(conn, "Invesco S&P 500 UCITS ETF", 1_000_00)
    fund(conn, "Who knows", 100_00)
    assert exposure.breakdown(conn, "country") == {"United States": 1_000_00, "Untagged": 100_00}
    assert exposure.breakdown(conn, "region") == {"North America": 1_000_00, "Untagged": 100_00}
    sectors = exposure.breakdown(conn, "sector")
    assert abs(sectors["Technology"] - 349_50) <= 10 and sectors["Untagged"] == 100_00


def test_exposure_page_shows_several_breakdowns_at_once(client):
    fund(client.db, "IMID", 1_000_00)
    enter(client.db, add(client.db, "Pension", "pension"), 500_00, "2026-01-01")
    page = client.get("/exposure").text
    assert "<h2>By country</h2>" in page and "<h2>By sector</h2>" in page and "<h2>By currency</h2>" not in page
    page = client.get("/exposure?by=region&by=currency&by=asset&by=nonsense").text
    assert [k for k in ("country", "region", "sector", "asset type", "market", "currency") if f"<h2>By {k}</h2>" in page] \
        == ["region", "asset type", "currency"]
    # Switching pension off keeps the choice, and the last breakdown can't be switched off.
    assert 'href="/exposure?include_pension=0&amp;by=region&amp;by=asset&amp;by=currency"' in page
    page = client.get("/exposure?by=region").text
    assert 'href="/exposure?include_pension=1&amp;by=region" aria-current="true">Region' in page


def test_what_a_fund_holds_can_be_set_and_survives_other_forms(client):
    client.post("/accounts", data={"name": "Odd fund", "bucket": "long_term", "exposure_index": "europe"})
    acc = client.db.execute("SELECT * FROM accounts").fetchone()
    assert acc["exposure_index"] == "europe"
    client.post("/accounts", data={"id": acc["id"], "name": "Odd fund", "bucket": "long_term"})
    assert client.db.execute("SELECT exposure_index FROM accounts").fetchone()[0] == "europe"
    assert client.post("/accounts", data={"name": "X", "bucket": "long_term", "exposure_index": "zzz"}).status_code == 400
