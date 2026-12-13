import pytest

from app import estimates
from scripts import seed_demo


def test_demo_data_fills_every_page(client):
    client.db.execute("DELETE FROM users")
    client.db.commit()
    seed_demo.seed(client.db)
    for path in ("/", "/?view=goals", "/accounts", "/goals", "/calculator", "/exposure", "/networth",
                 "/returns", "/retirement", "/session", "/log", "/audit"):
        page = client.get(path)
        assert page.status_code == 200, path
    assert "Demo World Stocks" in client.get("/accounts/goal/long_term").text
    total = sum(v for v, _ in estimates.current_values(client.db).values())
    assert total == sum(row[-1] for row in seed_demo.TYPED) * 100 + sum(row[6] * row[7] for row in seed_demo.PRICED) * 100


def test_every_demo_name_is_marked_as_demo():
    assert all(row[0].startswith("Demo ") for row in seed_demo.TYPED + seed_demo.PRICED + seed_demo.GOALS)
    assert all(row[1].startswith("DEMO-") for row in seed_demo.PRICED)


def test_demo_data_refuses_a_database_in_use(conn):
    conn.execute("INSERT INTO goals (bucket, name, target_amount) VALUES ('short_term', 'Car', 1)")
    conn.commit()
    with pytest.raises(ValueError):
        seed_demo.seed(conn)
    assert conn.execute("SELECT COUNT(*) c FROM accounts").fetchone()["c"] == 0
