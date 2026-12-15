"""Early retirement by the rule of 300, on the Goals page."""
from app import planner
from conftest import plain


def money_in(client, bucket, agorot, portfolio=""):
    acc = client.db.execute("INSERT INTO accounts (name, bucket, portfolio) VALUES ('F', ?, ?)", (bucket, portfolio)).lastrowid
    client.db.execute("INSERT INTO snapshots (account_id, date, balance, kind, created_at) VALUES (?, date('now'), ?, 'entered', 'x')", (acc, agorot))
    client.db.commit()


def test_income_times_300_against_long_term_and_ira(client):
    money_in(client, "long_term", 200_000_00)
    money_in(client, "long_term", 100_000_00, "ira")
    money_in(client, "short_term", 999_000_00)  # not for retirement
    p = planner.fire_plan(client.db, 10_000_00)
    assert (p["needed"], p["saved"], p["remaining"], p["income_now"]) == (3_000_000_00, 300_000_00, 2_700_000_00, 1_000_00)
    assert p["percent"] == 10 and p["months"] > 12 * 50  # growth alone, with no saving pace yet
    page = plain(client.get("/goals?income=10,000").text)
    assert "₪3,000,000" in page and "₪300,000 (10%)" in page and "₪1,000 a month" in page


def test_enough_already(client):
    money_in(client, "long_term", 3_000_000_00)
    assert planner.fire_plan(client.db, 5_000_00)["months"] == 0
    assert "You're there" in client.get("/goals?income=5000").text.replace("&#39;", "'")


def test_saving_it_updates_the_fire_goal_and_keeps_its_date(client):
    client.post("/goals", data={"name": "Car", "bucket": "long_term", "target_amount": "90000"})
    client.post("/goals", data={"name": "FIRE", "bucket": "long_term", "target_amount": "6000000", "target_date": "2050-06-30"})
    page = plain(client.get("/goals").text)
    assert 'value="20,000"' in page  # what ₪6,000,000 would pay
    assert "Your FIRE goal is still ₪6,000,000" in plain(client.get("/goals?income=15,000").text)
    assert "Saved as your FIRE goal" in plain(client.post("/goals/fire", data={"income": "15,000"}).text)
    rows = {r["name"]: r for r in client.db.execute("SELECT * FROM goals")}
    assert (rows["FIRE"]["target_amount"], rows["FIRE"]["target_date"]) == (4_500_000_00, "2050-06-30")
    assert rows["Car"]["target_amount"] == 90_000_00 and len(rows) == 2


def test_first_fire_goal_and_bad_numbers(client):
    client.post("/goals/fire", data={"income": "12000"})
    g = client.db.execute("SELECT * FROM goals").fetchone()
    assert (g["name"], g["bucket"], g["target_amount"]) == ("FIRE", "long_term", 3_600_000_00)
    for bad in ("abc", "0", "-5", "99999999"):
        assert 'role="alert"' in client.get("/goals", params={"income": bad}).text, bad
        client.post("/goals/fire", data={"income": bad})
    assert client.db.execute("SELECT COUNT(*), MAX(target_amount) FROM goals").fetchone()[:] == (1, 3_600_000_00)
