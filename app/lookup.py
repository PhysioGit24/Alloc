"""Add a fund by its number or ticker: work out where its daily estimate comes from,
its name, currency and exposure, so the add-fund form only asks for what can't be
looked up (bucket, units, target).

A TASE number (digits) is looked up on Maya, or on Gemel-Net / Pensia-Net for a
Keren Hishtalmut or pension fund; anything else is a ticker on Yahoo. The prices
fetched along the way are cached in market_data exactly as the daily job stores
them, so a fund saved with its units gets a balance right away.
"""
import re
import sys
from datetime import date

from . import estimates, portfolio, sources
from .db import prices_on, now, transaction

# Words in a fund's name that tell its market, checked in order. Hebrew names on
# TASE often mix Hebrew and the index's English name, so both are listed.
MARKET_WORDS = [
    ("us_tech", ("nasdaq", "נאסד", "tech", "טכנולוג")),
    ("us_large", ("msci usa", "s&p", "s & p", "sp500", "sp 500", "אס אנד פי")),
    ("emerging", ("emerging", "msci china", "msci india", "מתעוררים")),
    ("gold", ("gold", "זהב")),
    ("crypto", ("bitcoin", "crypto", "ביטקוין", "קריפטו")),
    ("cash", ("money market", "כספית", "כספי")),
    ("bonds", ("bond", "treasury", "אג\"ח", "אג״ח", "אגח", "שקלית")),
    ("israel", ("ta-35", "ta-125", "ta 125", "ta 35", "ת\"א", "ת״א", "תל אביב", "israel")),
    ("global", ("world", "acwi", "all-world", "all world", "global", "עולם", "גלובל")),
    ("europe", ("europe", "stoxx", "אירופה")),
]
USD_MARKETS = {"us_large", "us_tech"}
# What reads as a fund number or a ticker; anything else is a name or a note. static/fund-lookup.js has the same.
LOOKUP_LIKE = re.compile(r"[0-9]{3,10}|[A-Za-z][A-Za-z0-9.\-]{0,11}")


def looks_like_symbol(text: str) -> bool:
    """Whether typed text may be sent to a price source: a number or a ticker, never words."""
    # ^GSPC, ILS=X, M&M.NS and 0700.HK are tickers too.
    return bool(LOOKUP_LIKE.fullmatch(text)) or (text.isascii() and " " not in text and any(c in "^=&." or c.isdigit() for c in text))


SOURCE_LABELS = {
    "": "Nothing (I type the balance)", "maya": "TASE (Maya), daily price", "yahoo": "Ticker, daily price",
    "gemelnet": "Gemel-Net, monthly return", "pensianet": "Pensia-Net, monthly return",
}


def guess_market(name: str) -> str:
    text = (name or "").lower()
    for market, words in MARKET_WORDS:
        if any(w in text for w in words):
            return market
    return ""


UNIT_WINDOW_DAYS = 10


def _refuse_unit_mixup(conn, source: str, symbol: str, currency: str, rows) -> None:
    """A price about 100 times the stored one of that day (or the nearest day) is agorot read
    as shekels, or the reverse. A 10:1 split stays well outside that. A newer price with no
    stored one near it is compared with the latest; an old start price may really be far lower."""
    # shortcut: a real split of 50:1 or more is refused; add a manual override if a fund ever does one
    stored = {date.fromisoformat(r["date"]): estimates.in_major_units(r["currency"], r["value"])[1] for r in conn.execute(
        "SELECT date, value, currency FROM market_data WHERE source = ? AND symbol = ? AND kind = 'price'", (source, symbol))}
    for d, v in rows:
        day = date.fromisoformat(d)
        near = day if day in stored else min(stored, key=lambda s: abs(s - day), default=None)
        if near is None or (abs((near - day).days) > UNIT_WINDOW_DAYS and day < max(stored)) or not stored[near]:
            continue
        ratio = estimates.in_major_units(currency, v)[1] / stored[near]
        if 50 < ratio < 200 or 1 / 200 < ratio < 1 / 50:
            raise sources.SourceError(f"{source} {symbol}: price on {d} is {ratio:.3g} times the stored one, units mixed up?")


def cache_rows(conn, source: str, symbol: str, kind: str, currency: str, rows) -> None:
    """Raises SourceError, storing nothing, for prices in the wrong unit."""
    if kind == "price":
        _refuse_unit_mixup(conn, source, symbol, currency, rows)
    data = [(source, symbol, d, kind, v, currency, now()) for d, v in rows]
    with transaction(conn):
        conn.executemany("INSERT OR REPLACE INTO market_data VALUES (?, ?, ?, ?, ?, ?, ?)", data)


def _fund(conn, source: str, number: str) -> dict:
    info = sources.fetch_fund_info(source, number)
    cache_rows(conn, source, number, "monthly_return", "", info["rows"])
    last_month, last_return = info["rows"][-1]
    return {"price_source": source, "symbol": number, "name": info["name"], "institution": info["manager"],
            "currency": "ILS", "last_return": last_return, "last_date": last_month}


def lookup(conn, query: str, bucket: str = "") -> dict:
    """-> {"found": True, price_source, symbol, name, currency, exposure_market,
    exposure_currency, ...} or {"found": False, "message"}. Never raises on a
    source problem: the form still works by hand."""
    q = (query or "").strip()
    if not q:
        return {"found": False, "message": "Type a TASE fund number or a ticker."}
    if not prices_on():
        return {"found": False, "message": "Prices aren't looked up on the phone. Type the name and today's balance."}
    try:
        if q.isdigit():
            if bucket in ("hishtalmut", "pension"):
                # A pension can also be a gemel fund; the two datasets don't share numbers.
                first, other = ("gemelnet", "pensianet") if bucket == "hishtalmut" else ("pensianet", "gemelnet")
                try:
                    out = _fund(conn, first, q)
                except (sources.SourceError, ValueError):
                    out = _fund(conn, other, q)
            else:
                try:
                    currency, rows = sources.fetch_maya(q)
                except sources.SourceError as maya_err:
                    # A Hishtalmut or pension number typed under another bucket.
                    for source in ("gemelnet", "pensianet"):
                        try:
                            out = _fund(conn, source, q)
                            break
                        except (sources.SourceError, ValueError):
                            continue
                    else:
                        raise maya_err
                else:
                    cache_rows(conn, "maya", q, "price", currency, rows)
                    out = {"price_source": "maya", "symbol": q, "name": sources.fetch_maya_name(q) or "", "currency": "ILS",
                           "price": rows[-1][1], "last_date": rows[-1][0]}
        elif not looks_like_symbol(q):
            return {"found": False, "message": "Type a TASE fund number or a ticker."}
        else:
            symbol = q.upper()
            info = sources.fetch_price_info(symbol)
            currency = info["currency"] or "USD"
            cache_rows(conn, "yahoo", symbol, "price", currency, info["rows"])
            major, price = estimates.in_major_units(currency, info["rows"][-1][1])
            out = {"price_source": "yahoo", "symbol": symbol, "name": info["name"],
                   "currency": major, "price": price,
                   "last_date": info["rows"][-1][0]}
    except (sources.SourceError, ValueError) as exc:
        # The detail can hold parser or network internals, so it goes to the server's log, not the browser.
        print(f"lookup of {q!r} failed: {exc}", file=sys.stderr)
        return {"found": False, "message": f"Couldn't find {q} right now. You can still fill it in by hand."}

    if out["price_source"] in sources.PRICE_FETCHERS:
        out["unit_ils"] = portfolio.market_price(conn, out)  # agorot, for "≈ ₪ today" on the form
    market = guess_market(out["name"])
    out["exposure_market"] = market
    out["exposure_currency"] = "USD" if market in USD_MARKETS else ("ILS" if market in ("israel", "cash") else
                                                                    out["currency"] if out["currency"] in ("USD", "ILS", "EUR", "GBP") else "")
    out["found"] = True
    return out


def infer_source(symbol: str, bucket: str) -> str:
    """The price source a symbol implies when nothing could be looked up."""
    s = (symbol or "").strip()
    if not prices_on() or not looks_like_symbol(s):
        return ""
    if s.isdigit():
        return {"hishtalmut": "gemelnet", "pension": "pensianet"}.get(bucket, "maya")
    return "yahoo"
