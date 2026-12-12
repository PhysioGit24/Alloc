"""cli load-holdings: matches existing accounts, creates missing ones, sets units from price."""
import json

from app import cli, db, estimates


def write(tmp_path, funds):
    p = tmp_path / "holdings.json"
    p.write_text(json.dumps({"date": "2026-10-19", "funds": funds}, ensure_ascii=False), encoding="utf-8")
    return str(p)


def test_load_holdings_matches_creates_and_sets_units(conn, tmp_path, capsys):
    conn.execute("INSERT INTO accounts (name, bucket, portfolio, price_source, symbol, currency) "
                 "VALUES ('iShares IMI', 'long_term', 'ira', 'yahoo', 'IMID.L', 'ILS')")
    conn.execute("INSERT INTO market_data VALUES ('yahoo', 'IMID.L', '2026-10-17', 'price', 50.0, 'ILS', 'x')")
    conn.commit()
    path = write(tmp_path, [
        {"group": "ira", "name": "IMID", "source": "yahoo", "symbol": "IMID", "amount": 1000, "target_pct": 40},
        {"group": "short_term", "name": "Money fund", "source": "maya", "symbol": "5137740", "amount": "123,456"},
        {"group": "ira", "name": "Free cash", "amount": 500, "target_pct": 0},
    ])
    cli.main(["load-holdings", path])
    accs = {a["name"]: a for a in conn.execute("SELECT * FROM accounts")}
    assert len(accs) == 3
    imid = accs["iShares IMI"]
    assert imid["target_pct"] == 40 and imid["shares"] == 20  # 1,000 / 50
    assert accs["Money fund"]["bucket"] == "short_term" and accs["Money fund"]["shares"] is None
    assert estimates.current_values(conn)[accs["Money fund"]["id"]][0] == 12345600
    assert "Loaded 3 funds; created 2 accounts." in capsys.readouterr().out


def test_load_holdings_dry_run_changes_nothing(conn, tmp_path, capsys):
    path = write(tmp_path, [{"group": "emergency", "name": "Cash", "amount": 100}])
    cli.main(["load-holdings", path, "--dry-run"])
    fresh = db.connect()
    assert fresh.execute("SELECT COUNT(*) FROM accounts").fetchone()[0] == 0
    assert "Would load 1 funds" in capsys.readouterr().out
