import pytest

from app import funds_list, sources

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
    assert len(sources.fetch_tase_list()) == 4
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
