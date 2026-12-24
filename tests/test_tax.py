"""Israeli capital gains tax estimate (not advice): CPI and currency methods, the tax index
per fund, historical CPI and rates, surtax, and the pages that show them."""
from datetime import date

import pytest

from app import db, jobs, logic, sources, tax
from conftest import row_id


def add(conn, name, bucket, **kw):
    cols = {"name": name, "bucket": bucket, **kw}
    conn.execute(f"INSERT INTO accounts ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})", list(cols.values()))
    conn.commit()
    return conn.execute("SELECT id FROM accounts WHERE name = ?", (name,)).fetchone()["id"]


def enter(conn, acc_id, balance, on):
    s = logic.get_or_create_session(conn, on[:7])
    logic.save_balances(conn, s, {acc_id: balance}, "A", on_date=on)


# ---- CBS CPI parser ------------------------------------------------------------

def test_parse_cbs_cpi():
    data = {"month": [{"code": 120010, "name": "x", "date": [
        {"year": 2026, "month": 9, "currBase": {"baseDesc": "2024", "value": 105.3}},
        {"year": 2026, "month": 8, "currBase": {"baseDesc": "2024", "value": 105.8}},
        {"year": 2024, "month": 1, "currBase": {"baseDesc": "2024", "value": 100.0}},
    ]}]}
    rows = sources.parse_cbs_cpi(data)
    assert rows == [("2024-01", 100.0), ("2026-08", 105.8), ("2026-09", 105.3)]
    with pytest.raises(sources.SourceError):
        sources.parse_cbs_cpi({"month": []})


def test_parse_cbs_cpi_links_older_bases():
    row = lambda y, m, base, v: {"year": y, "month": m, "currBase": {"baseDesc": base, "value": v}}
    rows = [row(2024, m, "2022 ממוצע", 110.0) for m in range(1, 13)] + [row(2025, 1, "2024 ממוצע", 101.0)]
    out = dict(sources.parse_cbs_cpi({"month": [{"date": rows}]}))
    assert out["2025-01"] == 101.0 and out["2024-06"] == pytest.approx(100.0)
    with pytest.raises(sources.SourceError):  # a year short of months can't be linked
        sources.parse_cbs_cpi({"month": [{"date": rows[1:]}]})


# ---- ils_cpi_tax (pure) ---------------------------------------------------------

def test_ils_cpi_tax_positive_inflation():
    r = tax.ils_cpi_tax(cost=100_00, nominal_gain=2000, inflation_pct=0.05)
    assert r == {"taxable_gain": 1500, "deductible_loss": 0, "inflationary_amount": 500}


def test_ils_cpi_tax_inflation_larger_than_gain():
    r = tax.ils_cpi_tax(cost=100_00, nominal_gain=300, inflation_pct=0.10)
    assert r == {"taxable_gain": 0, "deductible_loss": 0, "inflationary_amount": 1000}


def test_ils_cpi_tax_negative_inflation_does_not_grow_the_gain():
    r = tax.ils_cpi_tax(cost=100_00, nominal_gain=1000, inflation_pct=-0.05)
    assert r == {"taxable_gain": 1000, "deductible_loss": 0, "inflationary_amount": 0}


def test_ils_cpi_tax_nominal_loss():
    r = tax.ils_cpi_tax(cost=100_00, nominal_gain=-500, inflation_pct=0.08)
    assert r == {"taxable_gain": 0, "deductible_loss": 500, "inflationary_amount": 0}


# ---- foreign_fx_tax (pure): all four A/B combinations --------------------------

def test_foreign_fx_tax_both_gains_takes_the_smaller():
    r = tax.foreign_fx_tax(cost_fx=1000, value_fx=1200, rate_now=4.0, cost_ils=3600, value_ils=4800)
    assert r == {"taxable_gain": 800, "deductible_loss": 0}  # a=800, b=1200


def test_foreign_fx_tax_both_losses_takes_the_smaller_magnitude():
    r = tax.foreign_fx_tax(cost_fx=1000, value_fx=900, rate_now=4.0, cost_ils=4200, value_ils=3800)
    assert r == {"taxable_gain": 0, "deductible_loss": 400}  # a=-400, b=-400


def test_foreign_fx_tax_gain_in_fx_loss_in_ils_is_neither():
    r = tax.foreign_fx_tax(cost_fx=1000, value_fx=1200, rate_now=3.0, cost_ils=4000, value_ils=3900)
    assert r == {"taxable_gain": 0, "deductible_loss": 0}  # a=600 (gain), b=-100 (loss)


def test_foreign_fx_tax_loss_in_fx_gain_in_ils_is_neither():
    r = tax.foreign_fx_tax(cost_fx=1000, value_fx=950, rate_now=4.0, cost_ils=3000, value_ils=3800)
    assert r == {"taxable_gain": 0, "deductible_loss": 0}  # a=-200 (loss), b=800 (gain)


# ---- fund_tax: missing cost basis, CPI fallback --------------------------------

def test_fund_tax_missing_cost_basis(conn):
    acc_id = add(conn, "No cost", "long_term", currency="ILS")
    acc = conn.execute("SELECT * FROM accounts WHERE id = ?", (acc_id,)).fetchone()
    r = tax.fund_tax(conn, acc, value=100_00)
    assert r["cost_unknown"] is True
    assert r["taxable_gain"] == 0 and r["deductible_loss"] == 0
    assert "Add the purchase date" in r["note"]


def test_fund_tax_cpi_unavailable_falls_back_to_nominal(conn):
    acc_id = add(conn, "ILS fund", "long_term", currency="ILS", invested=100_00, invested_date="2024-01-01")
    acc = conn.execute("SELECT * FROM accounts WHERE id = ?", (acc_id,)).fetchone()
    r = tax.fund_tax(conn, acc, value=150_00, today="2026-01-01")  # no CPI rows seeded at all
    assert r["taxable_gain"] == 5000 and "CPI unavailable" in r["note"] and r["approx_cpi"]


def test_fund_tax_ils_cpi_uses_seeded_cpi(conn):
    conn.executemany("INSERT INTO market_data VALUES ('cbs', '120010', ?, 'cpi', ?, '', 'x')",
                     [("2023-11", 100.0), ("2025-11", 105.0)])
    acc_id = add(conn, "ILS fund", "long_term", currency="ILS", invested=100_00, invested_date="2024-01-01")
    acc = conn.execute("SELECT * FROM accounts WHERE id = ?", (acc_id,)).fetchone()
    r = tax.fund_tax(conn, acc, value=150_00, today="2026-01-01")
    # inflation_pct = 0.05 -> inflationary_amount = round(100_00 * 0.05) = 500
    assert r["inflationary_amount"] == 500 and r["taxable_gain"] == 5000 - 500


def test_fund_tax_foreign_fx_missing_rate(conn):
    acc_id = add(conn, "US fund", "long_term", currency="USD", invested=100_00, invested_date="2024-01-01")
    acc = conn.execute("SELECT * FROM accounts WHERE id = ?", (acc_id,)).fetchone()
    r = tax.fund_tax(conn, acc, value=150_00, today="2026-01-01")  # no fx rows seeded
    assert r["note"] == "rate missing"


# ---- portfolio_tax: loss offset, IRA, pension, Hishtalmut ----------------------

def test_portfolio_tax_offsets_gains_and_losses_and_carries_forward(conn):
    conn.executemany("INSERT INTO market_data VALUES ('cbs', '120010', ?, 'cpi', ?, '', 'x')",
                     [("2023-11", 100.0), ("2025-11", 105.0)])
    gain = add(conn, "Gainer", "long_term", currency="ILS", invested=100_00, invested_date="2024-01-01")
    enter(conn, gain, 150_00, "2026-01-01")  # nominal gain 50_00, inflation-adjusted taxable_gain 4500
    loss = add(conn, "Loser", "short_term", currency="ILS", invested=200_00, invested_date="2024-01-01")
    enter(conn, loss, 150_00, "2026-01-01")  # nominal loss 50_00 -> deductible_loss 5000
    result = tax.portfolio_tax(conn, today="2026-01-01")
    assert result["total_gain"] == 4500 and result["total_loss"] == 5000
    assert result["net_gain"] == 0 and result["carry_forward"] == 500
    assert result["base_tax"] == 0


def test_portfolio_tax_ira_is_never_taxed(conn):
    acc = add(conn, "IRA fund", "long_term", portfolio="ira", currency="ILS", invested=100_00)
    enter(conn, acc, 500_00, "2026-01-01")  # a huge "gain" that must still not be taxed
    result = tax.portfolio_tax(conn, today="2026-01-01")
    row = next(r for r in result["rows"] if r["account"]["id"] == acc)
    assert row["tax"] == 0 and row["after_tax"] == 500_00 and "never taxed" in row["note"]
    assert result["total_gain"] == 0  # doesn't enter the taxable pool at all


def test_portfolio_tax_pension_is_excluded_entirely(conn):
    acc = add(conn, "Pension fund", "pension", currency="ILS", invested=100_00)
    enter(conn, acc, 300_00, "2026-01-01")
    result = tax.portfolio_tax(conn, today="2026-01-01")
    assert result["pension_value"] == 300_00
    assert all(r["account"]["id"] != acc for r in result["rows"])  # not listed among taxable/IRA rows


def test_portfolio_tax_hishtalmut_before_and_after_six_years(conn):
    old = add(conn, "Old Hishtalmut", "hishtalmut", currency="ILS", invested=100_00, opened_on="2018-01-01")
    enter(conn, old, 150_00, "2026-01-01")
    new = add(conn, "New Hishtalmut", "hishtalmut", currency="ILS", invested=100_00, opened_on="2024-01-01")
    enter(conn, new, 150_00, "2026-01-01")
    result = tax.portfolio_tax(conn, today="2026-01-01")
    old_row = next(r for r in result["rows"] if r["account"]["id"] == old)
    new_row = next(r for r in result["rows"] if r["account"]["id"] == new)
    # Both count as tax-free in the total either way...
    assert old_row["after_tax"] == 150_00 and new_row["after_tax"] == 150_00
    # ...but only the unlocked one says so; the locked one shows what it would owe.
    assert "Tax-free" in old_row["note"]
    assert "Would owe" in new_row["note"] or "Would owe nothing" in new_row["note"]
    assert result["total_gain"] == 0  # Hishtalmut never joins the loss-offset pool


# ---- surtax ---------------------------------------------------------------------

def test_surtax_off_by_default(conn):
    conn.execute("INSERT INTO users (name, created_at) VALUES ('Alex', 'x'), ('Partner', 'x')")
    acc = add(conn, "Joint fund", "long_term", currency="ILS", owner="joint", invested=100_00)
    enter(conn, acc, 3100_00, "2026-01-01")  # nominal gain 3000_00, no CPI seeded -> taxable_gain 3000_00
    result = tax.portfolio_tax(conn, today="2026-01-01")
    assert result["surtax"] == 0
    assert result["total_tax"] == result["base_tax"]


def test_surtax_on_splits_joint_ownership_in_half(conn):
    conn.execute("INSERT INTO users (name, created_at) VALUES ('Alex', 'x'), ('Partner', 'x')")
    db.set_setting(conn, "include_surtax", "1")
    for user_id in (1, 2):
        db.set_setting(conn, tax.other_income_key(2026, user_id), "0")
    db.set_setting(conn, "surtax_threshold", str(1000_00))  # a small threshold so the test stays simple
    acc = add(conn, "Joint fund", "long_term", currency="ILS", owner="joint", invested=100_00)
    enter(conn, acc, 3100_00, "2026-01-01")  # taxable_gain 3000_00 (no CPI) -> 1500_00 per person
    result = tax.portfolio_tax(conn, today="2026-01-01")
    # Each person's gain above the 1000_00 threshold is 500_00; 5% of that, twice.
    assert result["surtax"] == round(500_00 * 0.05) * 2
    assert result["total_tax"] == result["base_tax"] + result["surtax"]
    assert result["surtax_hint"] is True


# ---- routes ---------------------------------------------------------------------

def test_networth_page_shows_after_tax_breakdown(client):
    client.post("/accounts", data={"name": "ILS fund", "bucket": "long_term", "currency": "ILS",
                                    "invested": "10000", "invested_date": "2024-01-01"})
    client.post(f"/session/{date.today():%Y-%m}/balances", data={f"acc_{row_id(client.db, 'accounts', 1)}": "15000"})
    # Also an IRA account - its row is built by hand in portfolio_tax() rather than
    # via fund_tax(), which once had a different (and incomplete) set of keys; this
    # specifically guards that it renders through the real template, not just the
    # dict shape in isolation.
    client.post("/accounts", data={"name": "IRA fund", "bucket": "ira"})
    client.post(f"/session/{date.today():%Y-%m}/balances", data={f"acc_{row_id(client.db, 'accounts', 2)}": "5000"})
    page = client.get("/networth").text
    assert "After-tax net worth (estimate)" in page
    assert "ILS fund" in page and "IRA fund" in page and "How this is calculated" in page
    for caption in ("Value", "Gain/loss", "After tax (alone)"):  # the captions phones show
        assert f'data-label="{caption}"' in page


def test_settings_page_has_tax_fields_and_saves_them(client):
    page = client.get("/settings").text
    assert "capital_gains_rate" in page and "surtax_threshold" in page
    r = client.post("/settings", data={
        "monthly_expenses": "10000", "capital_gains_rate": "30", "include_surtax": "1",
        "surtax_threshold": "500000",
    })
    assert r.status_code == 200  # the client follows the redirect to the 200 it lands on
    assert client.db.execute("SELECT value FROM settings WHERE key='capital_gains_rate'").fetchone()["value"] == "30"
    assert client.db.execute("SELECT value FROM settings WHERE key='include_surtax'").fetchone()["value"] == "1"


def test_account_save_accepts_tax_fields(client):
    r = client.post("/accounts", data={
        "name": "US fund", "bucket": "long_term", "currency": "USD", "tax_method": "foreign_fx",
        "invested": "10000", "invested_date": "2024-06-15", "invested_fx": "2700.50",
    })
    assert r.status_code == 200
    acc = client.db.execute("SELECT * FROM accounts WHERE name = 'US fund'").fetchone()
    assert acc["tax_method"] == "foreign_fx" and acc["invested_date"] == "2024-06-15" and acc["invested_fx"] == 270050


def test_account_save_rejects_bad_tax_method(client):
    r = client.post("/accounts", data={"name": "X", "bucket": "long_term", "tax_method": "bogus"})
    assert r.status_code == 400


def test_gains_by_owner_splits_joint_and_keeps_others_separate(conn):
    conn.execute("INSERT INTO users (name, created_at) VALUES ('Alex', 'x'), ('Partner', 'x')")
    rows = [
        {"account": {"owner": "joint"}, "taxable_gain": 1000_00},
        {"account": {"owner": "Alex"}, "taxable_gain": 200_00},
        {"account": {"owner": ""}, "taxable_gain": 0},  # no gain, should not appear
    ]
    out = tax.gains_by_owner(conn, rows)
    assert out == {"Alex": 700_00, "Partner": 500_00}


# ---- sell-calculator PR 1: findings 1-3, xfail until the named step fixes them --

def test_foreign_fx_on_ils_quoted_fund_uses_tax_currency(conn):
    conn.executemany("INSERT INTO fx (date, currency, rate) VALUES (?, 'USD', ?)",
                     [("2024-01-01", 3.00), ("2026-01-01", 3.60)])
    acc_id = add(conn, "TASE 1159250", "long_term", currency="ILS", symbol="1159250",
                 tax_method="foreign_fx", invested=10_000_00, invested_date="2024-01-01", tax_currency="USD")
    acc = conn.execute("SELECT * FROM accounts WHERE id = ?", (acc_id,)).fetchone()
    r = tax.fund_tax(conn, acc, value=15_000_00, today="2026-01-01")
    assert r["taxable_gain"] == 3_000_00


@pytest.mark.parametrize("day, index", [("2024-01-10", 101.0), ("2024-01-15", 101.0),
                                        ("2024-01-16", 102.0), ("2024-01-20", 102.0)])
def test_cpi_at_is_last_published_before_the_day(conn, day, index):
    conn.executemany("INSERT INTO market_data VALUES ('cbs', '120010', ?, 'cpi', ?, '', 'x')",
                     [("2023-10", 100.0), ("2023-11", 101.0), ("2023-12", 102.0), ("2024-01", 103.0)])
    assert tax.cpi_at(conn, day) == index


def test_surtax_counts_other_income():
    # 700,000 salary + 100,000 gain, threshold 721,560: 3% of 78,440. No 2% part.
    due = tax.surtax_amount({"Alex": 100_000_00}, 721_560_00, other_income={"Alex": 700_000_00})
    assert abs(due - 2_353_20) <= 1


def test_surtax_capital_part_salary_share_and_unknown_income():
    t = 721_560_00
    # Gain alone over the threshold: 3% and 2% of the 100,000 above it.
    assert tax.surtax_amount({"A": t + 100_000_00}, t, {"A": 0}) == 5_000_00
    # Surtax already due on salary isn't caused by selling: only 3% of the gain is added.
    assert tax.surtax_amount({"A": 100_000_00}, t, {"A": 900_000_00}) == 3_000_00
    assert tax.surtax_amount({"A": 100_000_00}, t, {}) is None
    assert tax.surtax_amount({}, t, {}) == 0


def test_surtax_settings_blank_is_unknown_and_stale_rules_warn(client):
    client.db.execute("INSERT INTO accounts (name, bucket, owner, currency, invested) "
                      "VALUES ('Fund', 'long_term', 'Alex', 'ILS', 10000)")
    client.db.commit()
    client.post(f"/session/{date.today():%Y-%m}/balances", data={"acc_1": "1000000"})
    form = {"monthly_expenses": "10000", "include_surtax": "1", "other_income_user": ["1", "2"],
            "other_income": ["", "0"]}
    assert client.post("/settings", data=form).status_code == 200
    assert "add other taxable income" in client.get("/networth").text
    assert client.post("/settings", data={**form, "other_income": ["700,000", ""]}).status_code == 200
    result = tax.portfolio_tax(client.db)
    assert result["surtax"] > 0 and result["total_tax"] == result["base_tax"] + result["surtax"]
    assert 'value="700000"' in client.get("/settings").text
    assert not tax.portfolio_tax(client.db, today="2026-12-31")["rules_stale"]
    assert tax.portfolio_tax(client.db, today="2027-01-01")["rules_stale"]


def test_ils_quoted_fund_ignores_quoted_currency_rate_and_needs_a_tax_currency(conn):
    conn.executemany("INSERT INTO fx (date, currency, rate) VALUES (?, 'USD', ?)",
                     [("2024-01-01", 3.00), ("2026-01-01", 3.60)])
    # Units bought on a known day: tracked_fx is the shekel's 1.0 and must not be used as the dollar rate.
    acc_id = add(conn, "Tracked", "long_term", currency="ILS", tax_method="foreign_fx", tax_currency="USD",
                 shares=1, invested_date="2024-01-01", tracked_since="2024-01-01",
                 tracked_basis=10_000_00, tracked_fx=1.0)
    get = lambda: conn.execute("SELECT * FROM accounts WHERE id = ?", (acc_id,)).fetchone()
    assert tax.fund_tax(conn, get(), value=15_000_00, today="2026-01-01")["taxable_gain"] == 3_000_00
    conn.execute("UPDATE accounts SET tax_currency = ''")
    r = tax.fund_tax(conn, get(), value=15_000_00, today="2026-01-01")
    assert r["note"] == "tax currency missing" and r["taxable_gain"] == 0


def test_fund_screen_suggests_tax_index_and_saves_only_the_choice(client):
    client.db.execute("INSERT INTO accounts (name, bucket, currency, price_source, symbol, tax_method) "
                      "VALUES ('iShares', 'long_term', 'ILS', 'maya', '1159250', 'ils_cpi'), "
                      "('Other', 'long_term', 'ILS', 'maya', '1111111', 'foreign_fx')")
    client.db.commit()
    saved = lambda: tuple(client.db.execute("SELECT tax_method, tax_currency FROM accounts WHERE id = 1").fetchone())
    page = client.get("/accounts/1/edit").text
    assert "Suggested from the fund&#39;s tax annex: USD" in page and 'value="CPI" selected' in page
    assert saved() == ("ils_cpi", "")  # looking never changes a saved choice
    assert "Is the tax index CPI" in client.get("/accounts/2/edit").text
    client.post("/accounts/1/set", data={"field": "tax_index", "value": "USD"})
    assert saved() == ("foreign_fx", "USD")
    client.post("/accounts/1/set", data={"field": "name", "value": "Renamed"})
    assert saved() == ("foreign_fx", "USD")
    assert client.post("/accounts/1/set", data={"field": "tax_index", "value": "ILS"}).status_code == 400
    client.db.execute("UPDATE accounts SET tax_method = '' WHERE id = 1")
    client.db.commit()
    assert 'value="CPI" selected' in client.get("/accounts/1/edit").text  # nothing saved: what is used


def test_only_a_current_rate_means_rate_missing_until_fetched(conn, monkeypatch):
    conn.execute("INSERT INTO fx (date, currency, rate) VALUES ('2026-01-01', 'USD', 3.60)")
    acc_id = add(conn, "Dollar linked", "long_term", currency="ILS", tax_method="foreign_fx", tax_currency="USD",
                 invested=10_000_00, invested_date="2024-01-01")
    get = lambda: conn.execute("SELECT * FROM accounts WHERE id = ?", (acc_id,)).fetchone()
    r = tax.fund_tax(conn, get(), value=15_000_00, today="2026-01-01")
    assert r["note"] == "rate missing" and r["taxable_gain"] == 0
    result = tax.portfolio_tax(conn, today="2026-01-01")
    assert [x["account"]["id"] for x in result["unknown_cost"]] == [acc_id]
    monkeypatch.setattr(sources, "fetch_fx_on", lambda currency, day: 3.00)
    jobs.update_purchase_rates(conn)
    assert tax.fund_tax(conn, get(), value=15_000_00, today="2026-01-01")["taxable_gain"] == 3_000_00


def test_saving_the_index_or_date_fetches_the_rate_and_networth_notes_it(client, monkeypatch):
    client.db.execute("INSERT INTO accounts (name, bucket, currency, symbol, invested, invested_date) "
                      "VALUES ('iShares', 'long_term', 'ILS', '1159250', 1000000, '2024-01-01')")
    client.db.commit()
    assert "Suggested from the fund&#39;s tax annex: USD" in client.get("/networth").text
    asked = []
    monkeypatch.setattr(sources, "fetch_fx_on", lambda currency, day: asked.append((currency, day)) or 3.00)
    client.post("/accounts/1/set", data={"field": "tax_index", "value": "USD"})
    client.post("/accounts/1/set", data={"field": "bought", "value": "2023-05-01"})
    assert asked == [("USD", "2024-01-01"), ("USD", "2023-05-01")]
    assert "Suggested from" not in client.get("/networth").text
    client.db.execute("DELETE FROM fx")
    client.db.commit()
    page = client.get("/networth").text
    assert "Not counted in the tax total above: iShares" in page


def test_surtax_nets_each_owners_losses(conn):
    conn.execute("INSERT INTO users (name, created_at) VALUES ('Alex', 'x'), ('Partner', 'x')")
    rows = [{"account": {"owner": "Alex"}, "taxable_gain": 1000_00, "deductible_loss": 0},
            {"account": {"owner": "Alex"}, "taxable_gain": 0, "deductible_loss": 600_00},
            {"account": {"owner": "Partner"}, "taxable_gain": 0, "deductible_loss": 900_00},
            {"account": {"owner": "joint"}, "taxable_gain": 200_00, "deductible_loss": 0}]
    assert tax.gains_by_owner(conn, rows) == {"Alex": 500_00}


def test_fund_screen_tax_tile_shows_why_there_is_no_estimate(client):
    client.db.execute("INSERT INTO accounts (name, bucket, currency, tax_method, invested, invested_date) "
                      "VALUES ('Dollar', 'long_term', 'USD', 'foreign_fx', 1000000, '2024-01-01')")
    client.db.commit()
    client.post(f"/session/{date.today():%Y-%m}/balances", data={"acc_1": "15000"})
    page = client.get("/accounts/1/edit").text
    assert "Tax estimate" in page and '<div class="row-note">rate missing</div>' in page
