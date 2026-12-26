from app import jobs, lookup, sources, track_list

real_fetch = sources.fetch_tracks  # conftest replaces it with a failing one


def record(number, period, name, manager="הראל פנסיה וגמל", cls="קרנות חדשות", yield_=1.0, **more):
    return {"FUND_ID": number, "REPORT_PERIOD": period, "FUND_NAME": name, "MANAGING_CORPORATION": manager,
            "FUND_CLASSIFICATION": cls, "MONTHLY_YIELD": yield_, "YIELD_TRAILING_3_YRS": 30.0,
            "YIELD_TRAILING_5_YRS": None, **more}


MONTHS = [202512, *range(202601, 202612)]
RECORDS = ([record(1, p, "הראל פנסיה מניות") for p in MONTHS]
           + [record(2, p, "closed") for p in MONTHS[:-1]]
           + [record(3, MONTHS[-1], "young")])


def rows(*funds):
    return sources.parse_tracks([record(n, 202611, name, **kw) for n, name, kw in funds])


def test_parse_keeps_open_funds_and_compounds_a_year():
    funds = {r["number"]: r for r in sources.parse_tracks(RECORDS)}
    assert set(funds) == {"1", "3"}
    assert funds["1"]["r12"] == round((1.01 ** 12 - 1) * 100, 2)
    assert funds["1"]["r36"] == 30.0 and funds["1"]["r60"] is None and funds["1"]["period"] == "2026-11"
    assert funds["3"]["r12"] is None


def test_fetch_reads_older_resources_until_a_year(monkeypatch):
    monkeypatch.setattr(sources, "resource_ids", lambda source: ["new", "old", "older"])
    asked = []

    def get(url, headers=None, body=None):
        asked.append(url)
        return {"result": {"records": RECORDS if "resource_id=old&" in url else RECORDS[11:12]}}
    monkeypatch.setattr(sources, "_get_json", get)
    assert {r["number"] for r in real_fetch("pensianet")} == {"1", "3"}
    assert len(asked) == 2


def test_refresh_is_idempotent_drops_closed_and_keeps_on_empty(conn):
    two = rows((1, "a", {}), (2, "b", {}))
    track_list.refresh(conn, "pensianet", two)
    track_list.refresh(conn, "pensianet", two)
    assert conn.execute("SELECT COUNT(*) FROM fund_tracks").fetchone()[0] == 2
    track_list.refresh(conn, "pensianet", two[:1])
    track_list.refresh(conn, "pensianet", [])
    assert [r[0] for r in conn.execute("SELECT number FROM fund_tracks")] == ["1"]


def test_daily_job_fetches_once_a_month(conn, monkeypatch):
    asked = []
    monkeypatch.setattr(sources, "fetch_tracks", lambda s: asked.append(s) or rows((len(asked), "a", {})))
    jobs.update_tracks(conn)
    jobs.update_tracks(conn)
    assert asked == ["pensianet", "gemelnet"]
    conn.execute("UPDATE fund_tracks SET updated = '2000-01-01T00:00:00'")
    jobs.update_tracks(conn)
    assert len(asked) == 4


def load(conn):
    track_list.refresh(conn, "pensianet", rows((1, "הראל פנסיה מניות", {})))
    track_list.refresh(conn, "gemelnet", rows(
        (10, "הראל השתלמות כללי", {"cls": "קרנות השתלמות"}),
        (11, "מגדל גמל מניות", {"cls": "תגמולים ואישית לפיצויים", "manager": "מגדל"}),
        (12, "הראל להשקעה", {"cls": "קופת גמל להשקעה"})))


def numbers(found):
    return [r["number"] for r in found]


def test_search_by_company_and_track_in_both_languages(conn):
    load(conn)
    assert numbers(track_list.search(conn, "הראל מניות", "pension")) == ["1"]
    assert numbers(track_list.search(conn, "harel stocks", "pension")) == ["1"]
    assert numbers(track_list.search(conn, "migdal", "pension")) == ["11"]
    assert numbers(track_list.search(conn, "harel", "hishtalmut")) == ["10"]
    assert track_list.search(conn, "h", "pension") == []


def test_search_endpoint_uses_tracks_for_pension_buckets(client):
    load(client.db)
    found = client.get("/funds/search", params={"q": "harel", "bucket": "hishtalmut"}).json()
    assert found[0]["number"] == "10" and found[0]["source"] == "gemelnet"


def test_a_gemel_fund_is_found_under_pension(conn, monkeypatch):
    def info(source, number):
        if source != "gemelnet":
            raise sources.SourceError("none")
        return {"name": "x", "manager": "y", "rows": [("2026-11", 1.0)]}
    monkeypatch.setattr(sources, "fetch_fund_info", info)
    assert lookup.lookup(conn, "11", "pension")["price_source"] == "gemelnet"


def test_per_fund_deposits_replace_the_settings_total_for_their_kind(client):
    from app import db, projection
    db.set_setting(client.db, "pension_monthly_contribution", "300000")
    db.set_setting(client.db, "hishtalmut_monthly", "100000")
    client.db.commit()
    for bucket in ("pension", "hishtalmut"):
        client.post("/accounts", data={"name": bucket, "bucket": bucket})
    assert projection.monthly_deposits(client.db) == 400000
    fund = client.db.execute("SELECT id FROM accounts WHERE bucket = 'pension'").fetchone()[0]

    def deposit(value):
        client.post(f"/accounts/{fund}/set", data={"field": "deposit", "value": value})
        return projection.monthly_deposits(client.db)
    assert deposit("2,000") == 300000 and projection.retirement(client.db)["monthly"] == 300000
    client.post(f"/accounts/{fund}/set", data={"field": "name", "value": "renamed"})
    assert projection.monthly_deposits(client.db) == 300000  # another line keeps it
    assert deposit("0") == 100000
    assert deposit("") == 400000
    client.post("/accounts", data={"name": "new", "bucket": "hishtalmut", "monthly_deposit": "500"})
    assert projection.monthly_deposits(client.db) == 350000
    assert "Monthly deposit" in client.get(f"/accounts/{fund}/edit").text


def test_pension_page_and_search_show_track_returns(client):
    load(client.db)
    for name, symbol, source in (("tracked", "1", "pensianet"), ("unknown", "999", "gemelnet")):
        client.post("/accounts", data={"name": name, "bucket": "pension", "symbol": symbol, "price_source": source})
    page = client.get("/retirement").text
    assert "3 years total \u2066+30.0%" in page and "5 years total —" in page and "November 2026" in page
    assert page.count("not a forecast") == 1 and page.count("No track data") == 1
    found = client.get("/funds/search", params={"q": "harel", "bucket": "hishtalmut"}).json()
    assert "+30.0%" in found[0]["returns"] and "November 2026" in found[0]["returns"]


def test_first_fetch_lets_other_requests_in_and_an_empty_one_waits(client, monkeypatch):
    locked = []
    monkeypatch.setattr(sources, "fetch_tracks", lambda s: locked.append(client.app.state.lock.locked()) or [])
    for _ in range(2):
        assert client.get("/funds/search", params={"q": "harel", "bucket": "pension"}).json() == []
    assert locked == [False, False]  # one call per dataset, then the cooldown


def test_first_fetch_fills_the_search(client, monkeypatch):
    monkeypatch.setattr(sources, "fetch_tracks",
                        lambda s: rows((1, "הראל פנסיה", {})) if s == "pensianet" else [])
    assert numbers(client.get("/funds/search", params={"q": "harel", "bucket": "pension"}).json()) == ["1"]


def test_refresh_keeps_the_old_list_when_under_half_arrives(conn):
    five = rows(*[(n, "a", {}) for n in range(5)])
    track_list.refresh(conn, "pensianet", five)
    assert track_list.refresh(conn, "pensianet", five[:2]) == 0
    assert conn.execute("SELECT COUNT(*) FROM fund_tracks").fetchone()[0] == 5
    assert track_list.refresh(conn, "pensianet", five[:3]) == 3


def test_a_year_needs_twelve_months_in_a_row():
    gap = [record(1, p, "a") for p in [202511, *MONTHS[1:]]]
    assert sources.parse_tracks(gap)[0]["r12"] is None


def test_find_keeps_to_what_the_bucket_can_hold(conn):
    load(conn)
    assert track_list.find(conn, "10", "hishtalmut") and not track_list.find(conn, "10", "pension")
    assert track_list.find(conn, "1", "pension") and not track_list.find(conn, "1", "hishtalmut")


def test_saving_a_deposit_leaves_no_amount_in_the_audit_log(client):
    client.post("/accounts", data={"name": "p", "bucket": "pension", "monthly_deposit": "4321"})
    fund = client.db.execute("SELECT id FROM accounts").fetchone()[0]
    client.post(f"/accounts/{fund}/set", data={"field": "deposit", "value": "8765"})
    assert client.db.execute("SELECT monthly_deposit FROM accounts").fetchone()[0] == 876500
    details = [r[0] for r in client.db.execute("SELECT detail FROM audit_log WHERE action = 'account_saved'")]
    assert len(details) == 2 and not any(n in d for d in details for n in ("monthly_deposit", "4321", "8765"))
