"""What all the money is invested in, across every bucket including pension,
regardless of which account/bucket/broker it's held or managed through. Tags (`accounts.exposure_market`/`exposure_currency`) are set on the fund
form; db.py prefills sensible defaults once for well-known funds, but anything
unmatched stays untagged on purpose rather than guessed."""
from . import estimates, makeup

EXPOSURE_MARKETS = {
    "us_large": "US large-cap", "us_tech": "US tech", "global": "Global", "israel": "Israel",
    "emerging": "Emerging markets", "gold": "Gold", "crypto": "Crypto", "bonds": "Bonds", "cash": "Cash",
    "other": "Other",
}


# The ways to slice the same money, in the order the page offers them.
BREAKDOWNS = {"country": "Country", "region": "Region", "sector": "Sector", "asset": "Asset type",
              "market": "Market", "currency": "Currency"}
DEFAULT_BREAKDOWNS = ["country", "sector"]


def breakdown(conn, kind: str, include_pension: bool = True, values: dict | None = None) -> dict[str, int]:
    """Agorot by label for one of BREAKDOWNS, looking inside each fund (app/makeup.py). A
    market tag picked on the form wins over the recognised one."""
    out: dict[str, int] = {}
    for acc, value in _funds(conn, include_pension, values):
        split = makeup.weights(acc, kind)
        if kind == "market" and acc["exposure_market"]:
            split = {EXPOSURE_MARKETS.get(acc["exposure_market"], makeup.UNTAGGED): 100}
        for label, amount in makeup.split_amount(value, split).items():
            out[label] = out.get(label, 0) + amount
    return out


def _funds(conn, include_pension: bool, values: dict | None = None) -> list[tuple]:
    """(account, agorot) for every active account holding money."""
    values = values if values is not None else estimates.current_values(conn)
    return [(acc, values[acc["id"]][0]) for acc in conn.execute("SELECT * FROM accounts WHERE active = 1 ORDER BY name")
            if values.get(acc["id"], (0, False))[0] > 0
            and (include_pension or acc["bucket"] not in ("pension", "hishtalmut"))]


def has_pension(conn, values: dict) -> bool:
    """Whether leaving pension and Hishtalmut out would change anything."""
    return len(_funds(conn, True, values)) != len(_funds(conn, False, values))


def counted_as(conn, include_pension: bool = True, values: dict | None = None) -> list[dict]:
    """What each fund is treated as, largest first, so a wrong guess is easy to spot."""
    return [{"acc": acc, "value": value, "profile": makeup.PROFILES.get(makeup.profile_key(acc) or ""),
             "leverage": makeup.leverage(acc)}
            for acc, value in sorted(_funds(conn, include_pension, values), key=lambda f: -f[1])]


def max_market_share(conn, include_pension: bool = True) -> tuple[str, float] | None:
    """The single largest tagged market's share of the total (0-100), for the
    concentration alert. None when there's nothing tagged yet or no money at all."""
    totals: dict[str, int] = {}
    for acc, value in _funds(conn, include_pension):
        if acc["exposure_market"]:
            totals[acc["exposure_market"]] = totals.get(acc["exposure_market"], 0) + value
    if not totals:
        return None
    market, value = max(totals.items(), key=lambda kv: kv[1])
    return market, value / sum(totals.values()) * 100
