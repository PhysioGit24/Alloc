"""Ticking a purchase on the monthly checklist updates that fund everywhere it shows,
with funds set up the way `cli load-holdings` leaves them (plain accounts with units
worked out from today's price and a target)."""
import re
from datetime import date
from conftest import plain

FUNDS = [  # name, maya number, amount ₪, target %, price ₪ (made up)
    ("Nasdaq-100 fund", "1000001", 10000, 10, 120.0),
    ("S&P 500 fund", "1000002", 50000, 50, 31.2),
    ("Europe fund", "1000003", 30000, 30, 80.0),
    ("קרן אג״ח", "1000004", 10000, 10, 10.0),
]


def _load(db):
    today = date.today().isoformat()
    ids = {}
    for name, number, amount, target, price in FUNDS:
        cur = db.execute("INSERT INTO accounts (name, bucket, price_source, symbol, target_pct) VALUES (?, 'long_term', 'maya', ?, ?)",
                         (name, number, target))
        db.execute("INSERT INTO market_data VALUES ('maya', ?, ?, 'price', ?, 'ILS', 'x')", (number, today, price))
        db.execute("INSERT INTO snapshots (account_id, date, balance, kind, created_at) VALUES (?, ?, ?, 'entered', 'x')",
                   (cur.lastrowid, today, amount * 100))
        db.execute("UPDATE accounts SET shares = ? WHERE id = ?", (round(amount / price, 4), cur.lastrowid))
        ids[name] = cur.lastrowid
    db.commit()
    return ids


def _approve(client, month):
    client.post(f"/session/{month}/plan", data={"savings_amount": "5000", "alloc_long_term": "5000"})
    client.post(f"/session/{month}/approve")
    client.switch("Partner")
    client.post(f"/session/{month}/approve")
    client.switch("Alex")


def test_ticked_buy_shows_on_every_page(client):
    _load(client.db)
    _approve(client, "2026-10")
    t = client.db.execute("SELECT * FROM transfers ORDER BY id LIMIT 1").fetchone()
    assert t["account_id"] and t["units"] and t["description"].startswith(f"Buy {t['units']:g} units of")
    acc = client.db.execute("SELECT * FROM accounts WHERE id = ?", (t["account_id"],)).fetchone()
    client.post(f"/transfers/{t['id']}", data={"done": "1", "units": "4"})
    after = client.db.execute("SELECT * FROM accounts WHERE id = ?", (acc["id"],)).fetchone()
    assert round(after["shares"] - acc["shares"], 4) == 4
    price = next(p for name, *_, p in FUNDS if name == acc["name"])
    from app import estimates, logic
    assert estimates.current_values(client.db)[acc["id"]][0] == round(after["shares"] * price * 100)
    assert f"₪{round(after['shares'] * price):,}" in client.get("/accounts?g=long_term").text   # the bucket's wallet
    assert f'value="{logic.fmt_units(after["shares"], grouped=False)}"' in client.get("/accounts/goal/long_term").text  # Edit funds units
    lt = estimates.bucket_totals(client.db)["long_term"][0]
    assert f"₪{round(lt / 100):,}" in client.get("/?view=buckets").text                        # the overview row


def test_checklist_made_before_the_upgrade_still_finds_the_fund(client):
    ids = _load(client.db)
    sp = ids["S&P 500 fund"]
    s = client.db.execute("INSERT INTO sessions (month, savings_amount, status, approved_at, created_at) "
                          "VALUES ('2026-09', 0, 'draft', NULL, 'x')").lastrowid
    # An old line: wording only, no fund on it.
    t = client.db.execute("INSERT INTO transfers (session_id, description, amount) VALUES (?, 'Buy 4 units of S&P 500 fund', 12480)",
                          (s,)).lastrowid
    client.db.execute("UPDATE sessions SET status = 'approved', approved_at = '2026-10-01' WHERE id = ?", (s,))
    client.db.commit()
    page = client.get("/session/2026-09").text
    assert re.search(r'name="units"[^>]*value="4"', page)
    before = client.db.execute("SELECT shares FROM accounts WHERE id = ?", (sp,)).fetchone()["shares"]
    client.post(f"/transfers/{t}", data={"done": "1"})
    assert round(client.db.execute("SELECT shares FROM accounts WHERE id = ?", (sp,)).fetchone()["shares"] - before, 4) == 4
    client.post(f"/transfers/{t}", data={"done": "0"})
    assert client.db.execute("SELECT shares FROM accounts WHERE id = ?", (sp,)).fetchone()["shares"] == before


def test_a_line_with_no_fund_can_be_pointed_at_one(client):
    ids = _load(client.db)
    s = client.db.execute("INSERT INTO sessions (month, savings_amount, status, approved_at, created_at) "
                          "VALUES ('2026-09', 0, 'draft', NULL, 'x')").lastrowid
    t = client.db.execute("INSERT INTO transfers (session_id, description, amount) VALUES (?, 'Invest in Long-term savings', 100000)", (s,)).lastrowid
    client.db.execute("UPDATE sessions SET status = 'approved', approved_at = '2026-10-01' WHERE id = ?", (s,))
    client.db.commit()
    assert "Which fund?" in client.get("/session/2026-09").text
    acc = ids["קרן אג״ח"]
    client.db.execute("UPDATE accounts SET invested = 1000000 WHERE id = ?", (acc,))
    client.db.commit()
    client.post(f"/transfers/{t}", data={"done": "1", "fund_id": str(acc)})
    assert client.db.execute("SELECT invested FROM accounts WHERE id = ?", (acc,)).fetchone()["invested"] == 1100000


def test_fund_inside_a_multi_fund_account(client):
    from app import logic
    a = client.db.execute("INSERT INTO accounts (name, bucket) VALUES ('Broker', 'long_term')").lastrowid
    h = client.db.execute("INSERT INTO holdings (account_id, name, target_pct) VALUES (?, 'Inner fund', 100)", (a,)).lastrowid
    client.db.execute("INSERT INTO snapshots (account_id, holding_id, date, balance, kind, created_at) VALUES (?, ?, date('now'), 50000, 'entered', 'x')", (a, h))
    s = client.db.execute("INSERT INTO sessions (month, savings_amount, status, approved_at, created_at) "
                          "VALUES ('2026-09', 0, 'draft', NULL, 'x')").lastrowid
    t = client.db.execute("INSERT INTO transfers (session_id, description, amount) VALUES (?, 'Buy Inner fund', 10000)", (s,)).lastrowid
    client.db.execute("UPDATE sessions SET status = 'approved', approved_at = '2026-10-01' WHERE id = ?", (s,))
    client.db.commit()
    client.post(f"/transfers/{t}", data={"done": "1"})
    assert logic.latest_holding_balances(client.db)[h]["balance"] == 60000


def test_changing_only_the_units_scales_the_money(client):
    _load(client.db)
    _approve(client, "2026-10")
    t = client.db.execute("SELECT * FROM transfers ORDER BY id LIMIT 1").fetchone()
    inv = 9_000_000
    client.db.execute("UPDATE accounts SET invested = ? WHERE id = ?", (inv, t["account_id"]))
    client.db.commit()
    client.post(f"/transfers/{t['id']}", data={"done": "1", "units": "4", "amount": f"{t['amount'] / 100:.2f}"})
    got = client.db.execute("SELECT invested FROM accounts WHERE id = ?", (t["account_id"],)).fetchone()["invested"]
    assert got - inv == round(t["amount"] * 4 / t["units"])


def test_ticking_a_fund_with_unknown_cost_does_not_invent_a_gain(client):
    """Regression: buying 4 units of a ₪50,000 fund with no cost on file recorded ₪250 as
    everything ever invested, so the rest showed as a huge gain."""
    _load(client.db)
    _approve(client, "2026-10")
    t = client.db.execute("SELECT * FROM transfers ORDER BY id LIMIT 1").fetchone()
    before = client.db.execute("SELECT * FROM accounts WHERE id = ?", (t["account_id"],)).fetchone()
    client.post(f"/transfers/{t['id']}", data={"done": "1"})
    after = client.db.execute("SELECT * FROM accounts WHERE id = ?", (t["account_id"],)).fetchone()
    assert after["invested"] is None and after["shares"] > before["shares"]
    client.post(f"/transfers/{t['id']}", data={"done": ""})
    assert client.db.execute("SELECT invested FROM accounts WHERE id = ?", (t["account_id"],)).fetchone()["invested"] is None


def test_goal_progress_ignores_a_split_accounts_old_total(client):
    from app import planner
    db = client.db
    ira = db.execute("INSERT INTO accounts (name, bucket, portfolio) VALUES ('IRA', 'long_term', 'ira')").lastrowid
    db.execute("INSERT INTO holdings (account_id, name) VALUES (?, 'Inner')", (ira,))
    fund = db.execute("INSERT INTO accounts (name, bucket, portfolio) VALUES ('Fund', 'long_term', 'ira')").lastrowid
    for acc, balance in ((ira, 60_000_00), (fund, 70_000_00)):
        db.execute("INSERT INTO snapshots (account_id, date, balance, kind, created_at) VALUES (?, date('now'), ?, 'entered', 'x')", (acc, balance))
    db.execute("INSERT INTO goals (name, bucket, target_amount) VALUES ('FIRE', 'long_term', 600000000)")
    db.commit()
    assert planner.goal_plans(db)[0].funded == 70_000_00


def test_units_and_invested_in_value_and_gain_out(client):
    """The user types units and money invested; the price does the rest, and a purchase adds to both."""
    ids = _load(client.db)
    acc = ids["S&P 500 fund"]  # ₪31.20 a unit
    client.post("/accounts/goal/long_term/funds", data={f"units_{acc}": "1000", f"invested_{acc}": "20000", f"target_{acc}": "50"})
    page = plain(client.get("/accounts?g=long_term").text)
    assert "units ×" not in page and "₪31,200" in page
    client.db.execute("UPDATE market_data SET value = 40 WHERE symbol = '1000002'")
    client.db.commit()
    assert "= <strong>₪40,000</strong>" in plain(client.get("/accounts/goal/long_term").text)
    s = client.db.execute("INSERT INTO sessions (month, savings_amount, status, approved_at, created_at) "
                          "VALUES ('2026-09', 0, 'draft', NULL, 'x')").lastrowid
    t = client.db.execute("INSERT INTO transfers (session_id, description, amount, account_id, units) "
                          "VALUES (?, 'Buy 10 units', 40000, ?, 10)", (s, acc)).lastrowid
    client.db.execute("UPDATE sessions SET status = 'approved', approved_at = '2026-10-01' WHERE id = ?", (s,))
    client.db.commit()
    client.post(f"/transfers/{t}", data={"done": "1"})
    row = client.db.execute("SELECT shares, invested FROM accounts WHERE id = ?", (acc,)).fetchone()
    assert (row["shares"], row["invested"]) == (1010, 20_400_00)


def test_saving_edit_funds_unchanged_keeps_every_digit(client):
    import re
    ids = _load(client.db)
    acc = ids["S&P 500 fund"]
    client.db.execute("UPDATE accounts SET shares = 1250.0625, invested = 125075 WHERE id = ?", (acc,))
    client.db.commit()
    page = client.get("/accounts/goal/long_term").text
    fields = dict(re.findall(r'<input name="(\w+_\d+)"[^>]*? value="([^"]*)"', page))
    client.post("/accounts/goal/long_term/funds", data=fields)
    row = client.db.execute("SELECT shares, invested FROM accounts WHERE id = ?", (acc,)).fetchone()
    assert (row["shares"], row["invested"]) == (1250.0625, 125075)
