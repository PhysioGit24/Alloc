import pytest

from app import funds_list, sources

real_fetch = sources.fetch_tase_list  # conftest replaces it with a failing one

HE = [
    {"Id": 1183441, "Name": "אינבסקו.חוץS&P500EW.UCITS", "Smb": "INV", "Type": 1, "SubTypeDesc": "קרן חוץ"},
    {"Id": 5100, "Name": "קסם מחקה ת\"א 125", "Smb": "KSM", "Type": 1, "SubTypeDesc": "קרן סל"},
    {"Id": 604611, "Name": "לאומי", "Smb": "LUMI", "Type": 1, "SubTypeDesc": "מניות"},
    {"Id": 5000, "Name": "מגדל כספית", "Smb": None, "Type": 4, "SubTypeDesc": "קרנות נאמנות"},
    {"Id": 7, "Name": "אג\"ח", "Smb": "BND", "Type": 1, "SubTypeDesc": "אג\"ח ממשלתי"},
    {"Id": 8, "Name": "מדד", "Smb": "IDX", "Type": 2, "SubTypeDesc": "מדדים"},
]
EN = [{"Id": 1183441, "Name": "Invesco S&P500 EW UCITS"}, {"Id": 604611, "Name": "Leumi"}]


def test_parse_keeps_and_classifies():
    rows = {r["number"]: r for r in sources.parse_tase_list(HE, EN)}
    assert {n: r["kind"] for n, r in rows.items()} == {
        "1183441": "etf", "5100": "etf", "604611": "stock", "5000": "fund"}
    assert rows["1183441"]["name_en"] == "Invesco S&P500 EW UCITS"
    assert rows["5000"]["name_en"] == "" and rows["5000"]["symbol"] == ""
    assert rows["604611"]["name_he"] == "לאומי" and rows["604611"]["symbol"] == "LUMI"


def test_fetch_asks_both_languages(monkeypatch):
    urls = []
    monkeypatch.setattr(sources, "_get_json", lambda url, headers=None, body=None: urls.append(url) or (HE if "lang=0" in url else EN))
    assert len(real_fetch()) == 4
    assert sorted(u[-6:] for u in urls) == ["lang=0", "lang=1"]


def test_normalise():
    assert funds_list.normalise("S&P 500-EW") == "sp500ew"
    assert funds_list.normalise("אינבסקו.חוץ") == "אינבסקוחוץ"


@pytest.fixture
def loaded(conn):
    funds_list.refresh(conn, sources.parse_tase_list(HE, EN))
    return conn


def test_refresh_replaces_and_empty_keeps(conn):
    assert funds_list.refresh(conn, sources.parse_tase_list(HE, EN)) == 4
    assert funds_list.refresh(conn, []) == 0
    assert conn.execute("SELECT COUNT(*) FROM fund_list").fetchone()[0] == 4
    funds_list.refresh(conn, [{"number": "9", "name_he": "x", "name_en": "", "symbol": "", "kind": "fund"}])
    assert [r[0] for r in conn.execute("SELECT number FROM fund_list")] == ["9"]


def numbers(conn, q, **kw):
    return [r["number"] if "number" in r else None for r in funds_list.search(conn, q, **kw)]


def test_search_hebrew_partial(loaded):
    assert numbers(loaded, "אינבסקו") == ["1183441"]


def test_search_english_space_and_ampersand(loaded):
    assert numbers(loaded, "s&p 500") == ["1183441"]
    assert numbers(loaded, "INVESCO") == ["1183441"]


def test_search_number_prefix_first(loaded):
    assert numbers(loaded, "5000")[0] == "5000"
    assert numbers(loaded, "118") == ["1183441"]


def test_search_one_char_and_wildcards(loaded):
    assert numbers(loaded, "a") == []
    assert numbers(loaded, "%%") == []
    assert numbers(loaded, "_x") == []


def test_search_limit_and_order(loaded):
    assert len(numbers(loaded, "קס", limit=1)) == 1
    assert numbers(loaded, "ל")  == []  # one char
    assert numbers(loaded, "לאומי") == ["604611"]


def test_search_endpoint_needs_sign_in(tmp_path, monkeypatch):
    monkeypatch.setenv("FD_DB_PATH", str(tmp_path / "x.db"))
    from fastapi.testclient import TestClient
    from app import main
    r = TestClient(main.create_app(), follow_redirects=False).get("/funds/search?q=abc")
    assert r.status_code == 303 and r.headers["location"] == "/login"


def test_search_endpoint_returns_matches(client):
    funds_list.refresh(client.db, sources.parse_tase_list(HE, EN))
    r = client.get("/funds/search", params={"q": "s&p 500"})
    assert [m["number"] for m in r.json()] == ["1183441"]


def test_search_endpoint_with_empty_list_and_failing_fetch(client, monkeypatch, capsys):
    def down():
        raise sources.SourceError("down")
    monkeypatch.setattr(sources, "fetch_tase_list", down)
    r = client.get("/funds/search", params={"q": "abc"})
    assert r.status_code == 200 and r.json() == []
    assert "down" in capsys.readouterr().err


def test_search_endpoint_fills_an_empty_list_once(client, monkeypatch):
    monkeypatch.setattr(sources, "fetch_tase_list", lambda: sources.parse_tase_list(HE, EN))
    assert [m["number"] for m in client.get("/funds/search", params={"q": "קסם"}).json()] == ["5100"]


def test_daily_survives_a_failing_tase_list(conn, monkeypatch):
    from app import jobs
    def down():
        raise sources.SourceError("down")
    monkeypatch.setattr(sources, "fetch_tase_list", down)
    monkeypatch.setattr(sources, "fetch_fx", lambda: [])
    jobs.daily(conn)
    err = conn.execute("SELECT last_error FROM source_status WHERE source = 'TASE fund list'").fetchone()
    assert err["last_error"] == "down"


def test_parse_is_forgiving_about_shapes():
    rows = sources.parse_tase_list(
        [{"Id": 1, "Name": "a", "Type": "4"}, {"Name": "no id", "Type": 4}, {"Id": 2, "Type": 4},
         {"Id": 3, "Name": "b", "Type": "x"}], [{"Name": "no id"}])
    assert [r["number"] for r in rows] == ["1"]
    with pytest.raises(sources.SourceError):
        sources.parse_tase_list({"error": 1}, [])


def test_search_does_not_refetch_every_keystroke(client, monkeypatch):
    calls = []
    def odd():
        calls.append(1)
        raise TypeError("unexpected shape")
    monkeypatch.setattr(sources, "fetch_tase_list", odd)
    for q in ("ab", "abc", "abcd"):
        r = client.get("/funds/search", params={"q": q})
        assert r.status_code == 200 and r.json() == []
    assert len(calls) == 1


def test_daily_survives_any_error_and_flags_an_empty_list(conn, monkeypatch):
    from app import jobs
    monkeypatch.setattr(sources, "fetch_fx", lambda: [])
    for fetch, text in ((lambda: 1 / 0, "division"), (lambda: [], "empty")):
        monkeypatch.setattr(sources, "fetch_tase_list", fetch)
        jobs.daily(conn)
        assert text in conn.execute("SELECT last_error FROM source_status WHERE source = 'TASE fund list'").fetchone()[0]


def test_old_manager_names_find_current_funds(conn):
    rows = sources.parse_tase_list(HE + [{"Id": 6000, "Name": "אי.בי.אי מחקה נאסד\"ק", "Smb": None, "Type": 4}], EN)
    funds_list.refresh(conn, rows)
    assert sorted(numbers(conn, "פסגות")) == ["5100", "6000"]
    assert sorted(numbers(conn, "psagot")) == ["5100", "6000"]
    assert numbers(conn, "אקסלנס") == ["5100"]
    assert numbers(conn, "excellence") == ["5100"]


def test_short_named_plain_fund_comes_before_long_leveraged_ones(conn):
    rows = [{"number": str(100 + i), "name_he": f"מאגר מינוף S&P500 מונפית כפולה סדרה {i}", "name_en": "", "symbol": "", "kind": "etf"}
            for i in range(30)]
    rows.append({"number": "5124482", "name_he": "קסם SP500 KTF", "name_en": "KSM S&P 500", "symbol": "", "kind": "etf"})
    funds_list.refresh(conn, rows)
    found = numbers(conn, "s&p500")
    assert found[0] == "5124482" and len(found) == 31


def test_short_words_match_word_starts_not_across_words(conn):
    def row(n, he, en=""):
        return {"number": n, "name_he": he, "name_en": en, "symbol": "", "kind": "fund"}
    funds_list.refresh(conn, [row("1", "MORE BONDS PLUS"), row("2", "Gse Spot"), row("3", "S&P 500 index"),
                              row("4", "קסם SP500 KTF"), row("5", "אינבסקו.חוץS&P500EW")])
    funds_list.refresh(conn, [row("1", "MORE BONDS PLUS"), row("2", "Gse Spot"), row("3", "S&P 500 index"),
                              row("4", "קסם SP500 KTF"), row("5", "אינבסקו.חוץS&P500EW"), row("6", "אינבסקו", "INV.FRFS&P 500")])
    assert sorted(numbers(conn, "S&P")) == ["2", "3", "4", "5", "6"]  # 2: "Spot" starts with sp; 5 and 6 hold "s&p" as typed
    assert sorted(numbers(conn, "s&p 500")) == ["3", "4", "5", "6"]
    assert "1" not in numbers(conn, "S&P")  # "bondsplus" is a cross-word match
    assert sorted(numbers(conn, "s&p500")) == ["3", "4", "5", "6"]


def test_default_limit_is_fifty(conn):
    funds_list.refresh(conn, [{"number": str(1000 + i), "name_he": f"קרן {i}", "name_en": "", "symbol": "", "kind": "fund"} for i in range(60)])
    assert len(numbers(conn, "קרן")) == 50
