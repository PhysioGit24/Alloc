"""First-time setup: a draft until it's finished, then goals, settings, accounts and funds."""
import json
import re
from datetime import date

import pytest

from app import alerts, planner, setup
from conftest import plain

FUNDS = {"1111111": ("World Stock Fund", "maya", 12_000), "2222222": ("Emerging Fund", "maya", 5_000), "3333333": ("Bond Fund", "maya", 10_000)}


@pytest.fixture
def fresh(client, monkeypatch):
    client.db.execute("DELETE FROM settings WHERE key = 'setup_done'")
    client.db.commit()

    def lookup(conn, q, bucket=""):
        if q == "999":
            return {"found": True, "price_source": "gemelnet", "symbol": q, "name": "Study fund", "currency": "ILS",
                    "exposure_market": "", "exposure_currency": ""}
        if q not in FUNDS:
            return {"found": False, "message": "no"}
        name, source, price = FUNDS[q]
        conn.execute("INSERT OR REPLACE INTO market_data VALUES (?, ?, date('now'), 'price', ?, 'ILS', 'x')", (source, q, price / 100))
        conn.commit()
        return {"found": True, "price_source": source, "symbol": q, "name": name, "currency": "ILS",
                "exposure_market": "", "exposure_currency": ""}
    monkeypatch.setattr("app.lookup.lookup", lookup)
    return client


def post(client, step, **data):
    if step == "goals":
        data.setdefault("understood", "1")
    r = client.post(f"/setup/{step}", data=data, follow_redirects=False)
    assert r.status_code == 303
    return r.headers["location"]


def add(client, symbol, kind="stocks", units="10", **more):
    return post(client, "funds", symbol=symbol, kind=kind, units=units, **more)


def setting(client, key):
    row = client.db.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else None


def test_an_empty_app_opens_setup_and_a_used_one_never_does(fresh):
    assert fresh.get("/", follow_redirects=False).headers["location"] == "/setup"
    fresh.db.execute("INSERT INTO accounts (name, bucket) VALUES ('Old', 'long_term')")
    fresh.db.commit()
    assert fresh.get("/", follow_redirects=False).status_code == 200
    assert fresh.get("/setup", follow_redirects=False).headers["location"] == "/"
    assert post(fresh, "goals", goal_car="1") == "/"
    assert post(fresh, "finish") == "/"
    assert fresh.db.execute("SELECT COUNT(*) c FROM goals").fetchone()["c"] == 0


def test_the_whole_wizard(fresh):
    assert post(fresh, "goals", emergency="1", monthly_expenses="12,000", goal_car="1", amount_car="80,000", year_car="2099",
                goal_vacation="1", goal_retirement="1", goal_long_other="1", name_long_other="Piano school") == "/setup?step=comfort"
    assert post(fresh, "comfort", drop="15") == "/setup?step=split"
    assert post(fresh, "split", stocks="75", bonds="25", cash="") == "/setup?step=accounts"
    assert post(fresh, "accounts", has_bank="1", balance_bank="30000", bank_bucket="short_term", has_broker="1", has_ira="1",
                has_pension="1") == "/setup?step=funds"
    for args in (("1111111", "stocks"), ("2222222", "stocks"), ("3333333", "bonds")):
        assert add(fresh, *args, place="long_term") == "/setup?step=funds"
    add(fresh, "1111111", "stocks", "2.5", place="ira")
    page = plain(fresh.get("/setup?step=funds").text)
    assert "World Stock Fund" in page and "target 37.5%" in page
    review = plain(fresh.get("/setup?step=review").text)
    assert "Car (₪80,000 by 2099), Vacation" in review and "Piano school" in review and "Stocks 75%, Bonds 25%" in review
    # Nothing is written before the end.
    assert fresh.db.execute("SELECT COUNT(*) c FROM accounts").fetchone()["c"] == 0

    assert post(fresh, "finish") == "/"
    rows = {(r["name"], r["portfolio"]): r for r in fresh.db.execute("SELECT * FROM accounts")}
    assert rows[("World Stock Fund", "")]["target_pct"] == 37.5 and rows[("World Stock Fund", "ira")]["target_pct"] == 75
    assert rows[("Bond Fund", "")]["target_pct"] == 25 and rows[("Bank savings", "")]["bucket"] == "short_term"
    assert len(rows) == 6  # bank, pension and four funds
    balances = {r["name"]: r["balance"] for r in fresh.db.execute("SELECT a.name, s.balance FROM snapshots s JOIN accounts a ON a.id = s.account_id WHERE a.portfolio = ''")}
    assert balances["Bank savings"] == 3_000_000 and balances["World Stock Fund"] == 120_000 and "Pension" not in balances
    goals = {r["name"]: r for r in fresh.db.execute("SELECT * FROM goals")}
    assert goals["Car"]["target_date"] == "2099-12-31" and goals["Piano school"]["bucket"] == "long_term"
    assert setting(fresh, "monthly_expenses") == "1200000" and setting(fresh, "comfort_drop_pct") == "15"
    assert json.loads(setting(fresh, "long_term_split")) == {"stocks": 75, "bonds": 25, "cash": 0}
    assert setting(fresh, "setup_done") == date.today().isoformat() and setting(fresh, "setup_draft") is None
    # A goal without an amount is not "reached", and every page that lists goals copes.
    assert {p.goal["name"]: p.status for p in planner.goal_plans(fresh.db)}["Vacation"] == "no_amount"
    assert "No amount" in plain(fresh.get("/goals").text) and "No amount set yet" in plain(fresh.get("/?view=goals").text)
    assert post(fresh, "finish") == "/"
    assert fresh.db.execute("SELECT COUNT(*) c FROM accounts").fetchone()["c"] == 6


def test_every_step_can_be_skipped(fresh):
    for step, then in (("goals", "comfort"), ("comfort", "split"), ("split", "accounts"), ("accounts", "funds")):
        assert fresh.get(f"/setup?step={step}").status_code == 200
        assert post(fresh, step) == f"/setup?step={then}"
    assert post(fresh, "finish") == "/"
    assert fresh.get("/", follow_redirects=False).status_code == 200


def test_skip_setup(fresh):
    post(fresh, "skip")
    assert fresh.get("/", follow_redirects=False).status_code == 200
    assert fresh.get("/setup", follow_redirects=False).status_code == 200  # nothing entered: still a way back


@pytest.mark.parametrize("step,data,message", [
    ("split", {"stocks": "60", "bonds": "30"}, "adds up to 90%"), ("split", {"stocks": "-5", "bonds": "105"}, "whole percentages"),
    ("split", {"stocks": "²"}, "whole percentages"),
    ("goals", {"goal_car": "1", "amount_car": "lots"}, "type an amount"), ("goals", {"goal_car": "1", "amount_car": "inf"}, "type an amount"),
    ("goals", {"goal_car": "1", "year_car": "1999"}, "or later"), ("accounts", {"has_bank": "1", "balance_bank": "-4"}, "type an amount"),
    ("funds", {"symbol": "1111111", "kind": "stocks", "units": "nan"}, "how many units"),
    ("funds", {"symbol": "999", "kind": "stocks", "units": "3"}, "no daily price"),
    ("funds", {"symbol": "1111111", "kind": "gold", "units": "3"}, "what kind"),
])
def test_mistakes_are_explained_and_not_saved(fresh, step, data, message):
    location = post(fresh, step, **data)
    assert location.startswith(f"/setup?step={step}&error=")
    assert message in fresh.get(location).text
    assert setting(fresh, "setup_draft") is None


def test_funds_can_be_removed_and_not_added_twice(fresh):
    add(fresh, "1111111")
    assert "already" in add(fresh, "1111111")
    post(fresh, "funds", remove="long_term:1111111")
    assert json.loads(setting(fresh, "setup_draft"))["funds"] == []


def test_unknown_fund_is_kept_under_its_number(fresh):
    post(fresh, "goals")  # the disclaimer tick
    assert "We+couldn%27t+find+7654321" in add(fresh, "7654321")  # a typo, until it's typed twice
    assert "We+couldn%27t+find+7654322" in add(fresh, "7654322")
    assert "couldn%27t" in add(fresh, "7654321") and "error" not in add(fresh, "7654321")
    assert "not found yet" in fresh.get("/setup?step=funds").text
    post(fresh, "finish")
    row = fresh.db.execute("SELECT * FROM accounts").fetchone()
    assert (row["name"], row["price_source"], row["shares"]) == ("7654321", "maya", 10)


def test_finishing_again_after_a_problem_adds_nothing_twice(fresh):
    post(fresh, "goals")  # the disclaimer tick
    add(fresh, "1111111")
    add(fresh, "3333333", "bonds")
    draft = json.loads(setting(fresh, "setup_draft"))
    draft["funds"][1]["source"] = "nonsense"
    fresh.db.execute("UPDATE settings SET value = ? WHERE key = 'setup_draft'", (json.dumps(draft),))
    fresh.db.commit()
    assert "step=review&error=Bond+Fund" in post(fresh, "finish")
    post(fresh, "funds", remove="long_term:3333333")
    assert post(fresh, "finish") == "/"
    assert [r["name"] for r in fresh.db.execute("SELECT name FROM accounts")] == ["World Stock Fund"]


def test_edit_from_the_review_returns_to_it(fresh):
    assert 'name="then" value="review"' in fresh.get("/setup?step=split&from=review").text
    assert post(fresh, "split", then="review", stocks="100") == "/setup?step=review"


def test_targets_always_add_up_to_the_split():
    draft = {"split": {"stocks": 100, "bonds": 0, "cash": 0}, "funds": [{"place": "long_term", "kind": "stocks"}] * 3}
    assert setup.targets(draft) == [33.34, 33.33, 33.33]


def test_names_are_escaped(fresh):
    post(fresh, "goals", goal_short_other="1", name_short_other="<script>x</script>")
    assert "<script>x" not in fresh.get("/setup?step=review").text


def test_a_fund_in_dollars_has_a_value_right_after_setup(fresh, monkeypatch):
    post(fresh, "goals")  # the disclaimer tick
    monkeypatch.setattr("app.sources.fetch_fx", lambda: [("2026-12-01", "USD", 3.5)])
    add(fresh, "1111111")
    draft = json.loads(setting(fresh, "setup_draft"))
    draft["funds"][0]["currency"] = "USD"
    fresh.db.execute("UPDATE settings SET value = ? WHERE key = 'setup_draft'", (json.dumps(draft),))
    fresh.db.execute("UPDATE market_data SET currency = 'USD'")
    fresh.db.commit()
    post(fresh, "finish")
    assert fresh.db.execute("SELECT balance FROM snapshots").fetchone()["balance"] == 420_000  # 10 x $120 x 3.5


def test_a_new_household_is_not_told_about_last_month(fresh):
    post(fresh, "skip")
    today = date.today().replace(day=20)
    assert not any(k.startswith("session:") for k in alerts.evaluate(fresh.db, today))
    fresh.db.execute("UPDATE settings SET value = '2020-01-01' WHERE key = 'setup_done'")
    assert any(k.startswith("session:") for k in alerts.evaluate(fresh.db, today))


def test_early_retirement_fills_in_financial_independence_not_retirement(fresh):
    post(fresh, "goals", goal_retirement="1", goal_independence="1")
    post(fresh, "finish")
    page = fresh.get("/goals?income=10,000").text
    assert "Your Financial independence goal has no amount yet" in page
    fresh.post("/goals/fire", data={"income": "10,000"})
    goals = {r["name"]: r["target_amount"] for r in fresh.db.execute("SELECT * FROM goals")}
    assert goals == {"Retirement": 0, "Financial independence": 300_000_000}


EN = "This app follows the rules and targets you set. It is not investment, tax or pension advice."
HE = "האפליקציה פועלת לפי הכללים והיעדים שאתם קובעים. אין בה ייעוץ השקעות, מס או פנסיה."


@pytest.mark.parametrize("lang, line, tick", [("en", EN, "I understand"), ("he", HE, "הבנתי")])
def test_the_disclaimer_is_on_every_page_that_needs_it(fresh, lang, line, tick):
    fresh.users["Alex"]["language"] = lang
    page = fresh.get("/setup?step=goals").text
    assert line in page and tick in page
    month = date.today().strftime("%Y-%m")
    fresh.post(f"/session/{month}/plan", data={"savings_amount": "1000", "next": "split"})
    for url in (f"/session/{month}?step=split", f"/session/{month}?step=buy", "/accounts/add", "/settings"):
        assert line in fresh.get(url).text, url


def test_setup_does_not_advance_without_the_tick(fresh):
    assert post(fresh, "goals", understood="", goal_car="1").startswith("/setup?step=goals&error=")
    assert setting(fresh, "setup_draft") is None
    assert post(fresh, "finish").startswith("/setup?step=goals&error=")
    assert setting(fresh, "setup_done") is None
    post(fresh, "goals")
    assert 'name="understood"' not in fresh.get("/setup?step=goals").text


def test_a_refused_split_stays_in_its_boxes(fresh):
    where = post(fresh, "split", stocks="70", bonds="20", cash="5")
    page = fresh.get(where).text
    assert "adds up to 95%" in page
    for key, value in (("stocks", 70), ("bonds", 20), ("cash", 5)):
        assert re.search(rf'name="{key}"[^>]*value="{value}"', page)
    assert '"split"' not in (setting(fresh, "setup_draft") or "")


def test_skipped_setup_can_be_reopened_while_nothing_is_entered(fresh):
    fresh.post("/setup/skip", follow_redirects=False)
    assert 'href="/setup">Continue setup' in fresh.get("/").text
    assert fresh.get("/setup", follow_redirects=False).status_code == 200
    assert post(fresh, "goals", goal_car="1") == "/setup?step=comfort"
    # Leaving again doesn't send anyone back to setup.
    assert fresh.get("/", follow_redirects=False).status_code == 200
    fresh.db.execute("INSERT INTO accounts (name, bucket) VALUES ('Old', 'long_term')")
    fresh.db.commit()
    assert fresh.get("/setup?step=funds", follow_redirects=False).status_code == 200


def import_one(client, bucket="long_term"):
    from test_web import _import_upload
    _import_upload(client)
    return client.post("/accounts/import/confirm", data={"take_1159094": "on", "bucket_1159094": bucket},
                       follow_redirects=False).headers["location"]


def test_a_fund_in_the_ira_and_at_the_broker_is_kept_twice(fresh):
    post(fresh, "accounts", has_broker="1", has_ira="1")
    add(fresh, "1159094", place="ira")
    add(fresh, "1159094", place="ira")  # not found by the stub: taken the second time
    import_one(fresh)
    page = fresh.get("/setup?step=funds").text
    assert 'value="ira:1159094"' in page
    assert 'href="/accounts/goal/long_term"' in page and "start without a target" in page
    assert "start without a target" in fresh.get("/setup?step=review").text
    post(fresh, "goals")
    assert post(fresh, "finish") == "/"
    rows = fresh.db.execute("SELECT portfolio FROM accounts WHERE symbol = '1159094' ORDER BY portfolio").fetchall()
    assert [r["portfolio"] for r in rows] == ["", "ira"]


def test_import_before_any_saved_step_stays_in_setup(fresh):
    assert import_one(fresh) == "/setup?step=funds"
    assert fresh.get("/setup?step=funds", follow_redirects=False).status_code == 200


def test_a_picked_track_is_saved_with_its_number_and_source(fresh):
    from app import track_list
    track_list.refresh(fresh.db, "gemelnet", [{
        "number": "11", "name": "מגדל גמל מניות", "manager": "מגדל", "classification": "תגמולים ואישית לפיצויים", "specialization": "",
        "sub_specialization": "", "period": "2026-11", "r12": None, "r36": None, "r60": None}])
    fresh.post("/setup/goals", data={"understood": "1"})
    bad = fresh.post("/setup/accounts", data={"has_pension": "1", "symbol_pension": "harel"})
    assert "pick+a+track" in str(bad.url)
    fresh.post("/setup/accounts", data={"has_pension": "1", "symbol_pension": "11", "balance_pension": "1000"})
    fresh.post("/setup/finish")
    row = fresh.db.execute("SELECT name, symbol, price_source FROM accounts").fetchone()
    assert tuple(row) == ("מגדל גמל מניות", "11", "gemelnet")


def test_setup_reads_a_monthly_deposit():
    from app import setup
    got = setup.read_accounts({"has_pension": "1", "deposit_pension": "1,500"})["accounts"]["pension"]
    assert got["deposit"] == 150000


def test_a_number_missing_from_the_track_list_is_looked_up_in_both_datasets(client, monkeypatch):
    from app import sources  # not `fresh`: the real lookup is what's tested
    client.db.execute("DELETE FROM settings WHERE key = 'setup_done'")
    client.db.commit()
    def info(source, number):
        if source != "gemelnet":
            raise sources.SourceError("none")
        return {"name": "x", "manager": "y", "rows": [("2026-11", 1.0)]}
    monkeypatch.setattr(sources, "fetch_fund_info", info)
    client.post("/setup/goals", data={"understood": "1"})
    client.post("/setup/accounts", data={"has_pension": "1", "symbol_pension": "11"})
    client.post("/setup/finish")
    assert client.db.execute("SELECT price_source FROM accounts").fetchone()[0] == "gemelnet"


def test_a_negative_deposit_is_refused(fresh):
    from app import setup
    with pytest.raises(ValueError):
        setup.read_accounts({"has_pension": "1", "deposit_pension": "-5"})
    assert fresh.post("/accounts", data={"name": "p", "bucket": "pension", "monthly_deposit": "-5"}).status_code == 400
    assert not fresh.db.execute("SELECT 1 FROM accounts").fetchone()
