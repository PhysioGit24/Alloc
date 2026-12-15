"""A fund's own screen: one line per detail, each saved on its own (POST /accounts/{id}/set)."""
from datetime import date

from app import tax


def add(client, **kw):
    cols = {"name": "Fund", "bucket": "long_term", "price_source": "maya", "symbol": "111", "shares": 10.5,
            "institution": "Bank", "track": "T", "tax_method": "ils_cpi", "invested": 12345, "target_pct": 30, **kw}
    acc = client.db.execute(f"INSERT INTO accounts ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})", list(cols.values())).lastrowid
    client.db.execute("INSERT OR REPLACE INTO market_data VALUES ('maya', '111', ?, 'price', 10.0, 'ILS', 'x')", (date.today().isoformat(),))
    client.db.commit()
    return acc


def row(client, acc):
    return dict(client.db.execute("SELECT * FROM accounts WHERE id = ?", (acc,)).fetchone())


def put(client, acc, field, value, **kw):
    return client.post(f"/accounts/{acc}/set", data={"field": field, "value": value, **kw}, follow_redirects=False).headers["location"]


def test_each_line_changes_only_itself(client, monkeypatch):
    from app import sources
    monkeypatch.setattr(sources, "fetch_price_on", lambda *a: ("ILS", 8.0))
    acc = add(client)
    tracked = {"tracked_since", "tracked_units", "tracked_basis", "tracked_fx"}
    for field, value, column, stored in [
        ("name", "קרן", "name", "קרן"), ("units", "1,020.25", "shares", 1020.25), ("bought", "2024-03-03", "invested_date", "2024-03-03"),
        ("target", "45", "target_pct", 45), ("target", "", "target_pct", 0), ("held_at", "Psagot", "institution", "Psagot"),
        ("holds", "europe", "exposure_index", "europe"), ("bucket", "emergency", "bucket", "emergency"),
    ]:
        before = row(client, acc)
        assert "error" not in put(client, acc, field, value), field
        after = row(client, acc)
        assert after[column] == stored, field
        changed = {k for k in after if after[k] != before[k]} - tracked
        assert changed == {column}, field
    assert row(client, acc)["invested"] == 12345  # not asked for any more, and not thrown away
    assert (row(client, acc)["tracked_since"], row(client, acc)["tracked_basis"]) == ("2024-03-03", 8162_00)


def test_mistakes_reopen_the_line_with_a_reason(client):
    acc = add(client)
    for field, value in (("units", "abc"), ("units", ""), ("target", "150"), ("bought", "2999-01-01"), ("name", " ")):
        where = put(client, acc, field, value)
        assert "error=" in where and f"field={field}" in where
    page = client.get(put(client, acc, "target", "150")).text
    assert 'role="alert"' in page and page.count(" open>") == 1
    assert client.post(f"/accounts/{acc}/set", data={"field": "shares; drop", "value": "1"}).status_code == 400
    assert client.post("/accounts/999/set", data={"field": "name", "value": "x"}).status_code == 404


def test_moving_to_the_ira_and_removing(client):
    acc = add(client)
    put(client, acc, "bucket", "ira")
    assert (row(client, acc)["bucket"], row(client, acc)["portfolio"]) == ("long_term", "ira")
    assert put(client, acc, "active", "0") == "/accounts?g=ira"
    assert "Fund" not in client.get("/accounts?g=ira").text.split("Funds in IRA")[1].split("</main>")[0]
    assert "Bring this fund back" in client.get(f"/accounts/{acc}/edit").text
    put(client, acc, "active", "1")
    assert row(client, acc)["active"] == 1


def test_the_screen_has_no_money_put_in_and_moved_parts_are_where_they_belong(client):
    acc = add(client)
    page = client.get(f"/accounts/{acc}/edit").text
    for gone in ("nvested", "More details", "Tax method", "Price comes from", "Owner", "Held at", "What it holds"):
        assert gone not in page, gone
    assert "Held at" in client.get("/accounts/broker/Bank").text
    put(client, acc, "units", "11")
    assert "What it holds" in client.get("/exposure").text
    for path in ("/accounts/add?g=long_term", "/accounts/add-several?g=long_term", "/accounts/goal/long_term"):
        assert "Invested" not in client.get(path).text, path


def test_tax_uses_the_cost_on_the_purchase_date(client, monkeypatch):
    from app import sources
    monkeypatch.setattr(sources, "fetch_price_on", lambda *a: ("ILS", 8.0))
    acc = add(client, shares=100, invested=1_00)
    put(client, acc, "bought", "2024-03-03")
    a = client.db.execute("SELECT * FROM accounts WHERE id = ?", (acc,)).fetchone()
    out = tax.fund_tax(client.db, a, 1_000_00)
    assert (out["cost"], out["nominal_gain"]) == (800_00, 200_00)  # not the old ₪1


def test_no_session_button_on_any_bucket(client):
    for bucket in ("emergency", "short_term", "long_term", "ira"):
        assert "Top up" not in client.get(f"/accounts?g={bucket}").text
