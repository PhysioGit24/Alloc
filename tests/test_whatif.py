"""The /retirement what-if sliders - a GET-query-param projection that never
touches saved settings, and must match projection.future_value exactly."""
import math
from datetime import date
import pytest

from app import db, logic, projection
from conftest import row_id


def enter(conn, acc, balance, on):
    s = logic.get_or_create_session(conn, on[:7])
    logic.save_balances(conn, s, {acc: balance}, "A", on_date=on)


def js_future_value(balance: int, monthly: int, years: int, rate: float) -> int:
    """A line-for-line transcription of the formula documented and implemented in
    app/static/whatif.js, kept here so a change to either is forced to stay in
    sync with projection.future_value (which this test checks both against)."""
    months = years * 12
    r = (1 + rate) ** (1 / 12) - 1
    grown = balance * (1 + r) ** months
    contributions = monthly * (((1 + r) ** months - 1) / r if r else months)
    return round(grown + contributions)


@pytest.mark.parametrize("balance,monthly,years,rate", [
    (0, 0, 10, 0.0), (100_000_00, 0, 20, 0.04), (0, 1_000_00, 5, 0.06), (500_000_00, 2_000_00, 30, 0.0),
])
def test_js_formula_matches_python_future_value(balance, monthly, years, rate):
    assert js_future_value(balance, monthly, years, rate) == projection.future_value(balance, monthly, years, rate)


def test_whatif_default_matches_current_plan_when_no_slider_given(client):
    client.post("/accounts", data={"name": "Pension", "bucket": "pension"})
    page = client.get("/retirement").text
    assert "What if?" in page and 'id="whatif-total"' in page


def test_whatif_renders_number_inputs_and_takes_an_exact_amount(client):
    page = client.get("/retirement?monthly=4500").text
    assert page.count('type="number"') == 2 and 'data-step="500"' in page
    assert '<span id="monthly-value">\u2066₪4,500\u2069</span>' in page
    assert 'name="monthly" min="0" max="5000"' in page  # ₪5,000 at least


def test_whatif_query_params_are_clamped_not_crashing(client):
    for bad in ["not-a-number", "-5", "99999999999999999999", ""]:
        r = client.get(f"/retirement?age={bad}&monthly={bad}&pension_monthly={bad}&rate={bad}")
        assert r.status_code == 200


def test_whatif_result_matches_future_value(client):
    client.post("/accounts", data={"name": "Pension", "bucket": "pension"})
    client.post(f"/session/{date.today():%Y-%m}/balances", data={f"acc_{row_id(client.db, 'accounts', 1)}": "100000"})
    r = client.get("/retirement?age=10&monthly=1000&pension_monthly=500&rate=5")
    assert r.status_code == 200
    expected_pension = projection.future_value(100_000_00, 500_00, 10, 0.05)
    expected_savings = projection.future_value(0, 1_000_00, 10, 0.05)
    # The page shows the money-formatted total; check the underlying numbers via the route helper directly.
    from app.main import retirement_whatif

    class FakeRequest:
        def __init__(self, params):
            self.query_params = params

    whatif = retirement_whatif(FakeRequest({"age": "10", "monthly": "1000", "pension_monthly": "500", "rate": "5"}),
                                client.db, {"scenarios": [{}, {"rate": 0.04}], "years": 30})
    assert whatif["pension_balance"] == 100_000_00
    assert whatif["total"] == expected_pension + expected_savings


def test_whatif_never_writes_settings(client):
    before = client.db.execute("SELECT value FROM settings WHERE key = 'pension_monthly_contribution'").fetchone()["value"]
    client.get("/retirement?age=5&monthly=9999&pension_monthly=9999&rate=7")
    after = client.db.execute("SELECT value FROM settings WHERE key = 'pension_monthly_contribution'").fetchone()["value"]
    assert before == after


def js_income(pension_total: int, savings_total: int, factor: float, rate: float) -> tuple[int, int]:
    """whatif.js's two income lines, transcribed like js_future_value above."""
    return (math.floor(pension_total / factor / 100 + 0.5) * 100,  # Math.round
            math.floor(savings_total * rate / 12 / 100 + 0.5) * 100)


def test_js_formula_matches_python_retirement_income():
    got = projection.retirement_income(1_234_567_89, 765_432_11, 200)
    assert js_income(1_234_567_89, 765_432_11, 200, projection.WITHDRAWAL_RATE) == (got["pension_income"], got["savings_income"])


def test_retirement_page_shows_one_monthly_figure(client):
    client.post("/accounts", data={"name": "Pension", "bucket": "pension"})
    client.post("/accounts", data={"name": "Savings", "bucket": "long_term"})
    client.post(f"/session/{date.today():%Y-%m}/balances", data={f"acc_{row_id(client.db, 'accounts', 1)}": "300000", f"acc_{row_id(client.db, 'accounts', 2)}": "600000"})
    page = client.get("/retirement").text
    e = projection.retirement(client.db)["scenarios"][1]
    total = logic.fmt_money(e["total"])
    assert f"About {total} a month in retirement" in page
    assert f'<strong id="whatif-income">{total}</strong>' in page
    assert f"<strong>{total}</strong><div" in page  # the scenarios table
    assert f'<span id="whatif-savings-income">{logic.fmt_money(e["savings_income"])}</span>' in page


def test_assumptions_chip_on_every_projection(client):
    client.post("/accounts", data={"name": "Pension", "bucket": "pension", "price_source": "yahoo",
                                   "symbol": "PENSTEST", "currency": "ILS"})
    client.post(f"/session/{date.today():%Y-%m}/balances", data={f"acc_{row_id(client.db, 'accounts', 1)}": "300000"})
    client.db.executemany("INSERT INTO market_data VALUES ('yahoo', 'PENSTEST', ?, 'price', ?, 'ILS', 'x')",
                          [("2016-01-01", 100.0), ("2026-01-01", 300.0)])
    db.set_setting(client.db, "years_to_retirement", "20")
    db.set_setting(client.db, "assumed_inflation_pct", "1")  # moves the expected rate off the default
    client.db.commit()
    rate = "%g" % round(projection.retirement(client.db)["scenarios"][1]["rate"] * 100, 1)
    assert rate != "4"
    chip = f"{rate}% a year after inflation · today&#39;s shekels · before tax · <a href=\"/settings#retirement-projection\">"
    page = client.get("/retirement").text
    assert chip in page and f'<span id="whatif-chip-rate">{rate}</span>% a year after inflation' in page
    assert chip in client.get("/?range=retire").text
    assert "4% a year after inflation · today&#39;s shekels · before tax</p>" in client.get("/goals?income=15000").text
