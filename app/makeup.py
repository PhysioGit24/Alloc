"""What's inside a fund: the countries and sectors of the index it follows, so the
Exposure page can split one fund across many slices.

The weights are typed in from published factsheets and go stale slowly (a point or
two a quarter). To refresh one, replace its numbers and `as_of`. Percentages that
don't reach 100 leave the rest as "Other".

A fund's profile is the one picked on its form (accounts.exposure_index), else
recognised from its name or ticker, else from its market tag. Anything else stays
"Untagged" rather than being guessed."""

NO_COUNTRY = "No country"
NOT_STOCKS = "Not stocks"
OTHER = "Other"
UNTAGGED = "Untagged"

_SSGA = "State Street factsheet"
_US = {"United States": 100}


def _stocks(label, sectors, countries, as_of, source):
    return {"label": label, "asset": "Stocks", "sectors": sectors, "countries": countries, "as_of": as_of, "source": source}


def _plain(label, asset, country):
    """Not shares in companies, so there are no sectors to split into."""
    return {"label": label, "asset": asset, "sectors": {NOT_STOCKS: 100}, "countries": {country: 100} if country else None,
            "as_of": None, "source": None}


PROFILES: dict[str, dict] = {
    "sp500": _stocks("S&P 500", {
        "Technology": 34.95, "Financials": 12.63, "Health care": 10.48, "Consumer discretionary": 9.80,
        "Communication": 9.20, "Industrials": 8.37, "Consumer staples": 5.24, "Energy": 3.55, "Utilities": 2.15,
        "Real estate": 1.87, "Materials": 1.77}, _US, "2026-11-30", _SSGA),
    # Sectors are ChartRow's estimate from QQQ's filings (GICS); countries are ETF Research Center's.
    "nasdaq100": _stocks("Nasdaq-100", {
        "Technology": 53.6, "Communication": 12.3, "Consumer discretionary": 11.9, "Consumer staples": 7.3,
        "Industrials": 6.7, "Health care": 4.8, "Utilities": 1.2, "Materials": 1.1, "Energy": 0.5, "Financials": 0.2},
        {"United States": 94.4, "United Kingdom": 1.7, "Netherlands": 1.1, "Canada": 1.1, "Ireland": 0.7},
        "2026-12-11", "ChartRow and ETF Research Center, from QQQ's holdings"),
    "sp400": _stocks("S&P MidCap 400", {
        "Industrials": 23.80, "Financials": 15.63, "Technology": 11.77, "Health care": 11.07,
        "Consumer discretionary": 10.89, "Real estate": 7.44, "Materials": 6.33, "Energy": 5.18,
        "Consumer staples": 3.46, "Utilities": 3.34, "Communication": 1.08}, _US, "2026-11-30", _SSGA),
    "sp400_value": _stocks("S&P MidCap 400 Value", {
        "Financials": 22.30, "Industrials": 18.67, "Consumer discretionary": 12.18, "Technology": 9.43,
        "Real estate": 8.60, "Energy": 7.51, "Materials": 7.33, "Consumer staples": 5.15, "Utilities": 4.28,
        "Health care": 3.83, "Communication": 0.72}, _US, "2026-09-30", _SSGA),
    "semis": _stocks("PHLX Semiconductor", {"Technology": 100}, {
        "United States": 84.2, "Netherlands": 7.2, "Taiwan": 4.2, "United Kingdom": 1.5, "Israel": 0.9},
        "2026-11-30", "ETF Research Center, from SOXQ's holdings"),
    "world": _stocks("MSCI World", {
        "Technology": 27.92, "Financials": 16.43, "Industrials": 10.87, "Health care": 10.51,
        "Consumer discretionary": 9.33, "Communication": 7.76, "Consumer staples": 5.61, "Energy": 4.19,
        "Materials": 3.18, "Utilities": 2.62, "Real estate": 1.57}, {
        "United States": 72.94, "Japan": 5.64, "United Kingdom": 3.51, "Canada": 3.43, "Switzerland": 2.36,
        "France": 2.28, "Germany": 2.05, "Australia": 1.54, "Netherlands": 1.22, "Spain": 0.93, "Sweden": 0.84,
        "Italy": 0.75, "Hong Kong": 0.45, "Denmark": 0.41, "Singapore": 0.38, "Belgium": 0.29, "Israel": 0.26,
        "Finland": 0.25, "Norway": 0.15, "Ireland": 0.10, "Austria": 0.08, "Portugal": 0.05, "New Zealand": 0.04},
        "2026-11-30", _SSGA),
    "acwi": _stocks("MSCI ACWI (world with emerging markets)", {
        "Technology": 29.22, "Financials": 17.03, "Industrials": 10.31, "Health care": 9.69,
        "Consumer discretionary": 9.21, "Communication": 7.57, "Consumer staples": 5.29, "Energy": 4.13,
        "Materials": 3.47, "Utilities": 2.57, "Real estate": 1.51}, {
        "United States": 64.73, "Japan": 5.00, "United Kingdom": 3.14, "Taiwan": 3.05, "Canada": 3.04, "China": 2.26,
        "Switzerland": 2.09, "South Korea": 2.05, "France": 2.04, "Germany": 1.83, "India": 1.57, "Australia": 1.37,
        "Netherlands": 1.08, "Spain": 0.85, "Sweden": 0.76, "Italy": 0.65, "Brazil": 0.46, "Hong Kong": 0.39,
        "Denmark": 0.37, "Singapore": 0.34, "South Africa": 0.33, "Saudi Arabia": 0.29, "Belgium": 0.24},
        "2026-11-30", _SSGA),
    "acwi_imi": _stocks("MSCI ACWI IMI (world, all company sizes)", {
        "Technology": 27.39, "Financials": 16.95, "Industrials": 11.27, "Health care": 9.83,
        "Consumer discretionary": 9.26, "Communication": 7.10, "Consumer staples": 5.35, "Energy": 4.19,
        "Materials": 4.04, "Utilities": 2.50, "Real estate": 2.12}, {
        "United States": 63.63, "Japan": 5.67, "United Kingdom": 3.34, "Canada": 3.17, "Taiwan": 3.02, "China": 2.16,
        "Switzerland": 2.02, "South Korea": 2.00, "France": 2.00, "Germany": 1.84, "India": 1.75, "Australia": 1.47,
        "Netherlands": 0.99, "Sweden": 0.76, "Spain": 0.74, "Italy": 0.63, "Brazil": 0.47, "Denmark": 0.47,
        "Singapore": 0.44, "Hong Kong": 0.40, "Israel": 0.34, "South Africa": 0.34, "Belgium": 0.31},
        "2026-11-30", _SSGA),
    "europe": _stocks("MSCI Europe", {
        "Financials": 24.50, "Industrials": 17.79, "Health care": 14.58, "Consumer staples": 9.43, "Technology": 7.92,
        "Consumer discretionary": 6.14, "Energy": 5.45, "Materials": 5.38, "Utilities": 5.14, "Communication": 3.15,
        "Real estate": 0.52}, {
        "United Kingdom": 22.86, "Switzerland": 15.38, "France": 14.87, "Germany": 13.36, "Netherlands": 7.95,
        "Spain": 6.07, "Sweden": 5.47, "Italy": 4.92, "Denmark": 2.66, "Belgium": 1.87, "Finland": 1.67,
        "Norway": 1.01, "Ireland": 0.66, "Austria": 0.56, "Portugal": 0.34}, "2026-11-30", _SSGA),
    "emerging": _stocks("MSCI Emerging Markets", {
        "Technology": 39.38, "Financials": 21.76, "Consumer discretionary": 8.05, "Industrials": 6.19,
        "Communication": 6.07, "Materials": 5.70, "Energy": 3.63, "Health care": 3.08, "Consumer staples": 3.04,
        "Utilities": 2.05, "Real estate": 1.05}, {
        "Taiwan": 27.09, "China": 20.06, "South Korea": 18.19, "India": 14.09, "Brazil": 4.07, "South Africa": 2.98,
        "Saudi Arabia": 2.56, "Mexico": 1.79, "United Arab Emirates": 1.61, "Poland": 1.18, "Malaysia": 1.00,
        "Thailand": 0.95, "Qatar": 0.58, "Greece": 0.57, "Kuwait": 0.53, "Indonesia": 0.44, "Peru": 0.39,
        "Chile": 0.38, "Turkey": 0.33, "Hungary": 0.30, "Philippines": 0.25, "Colombia": 0.16, "Czechia": 0.14},
        "2026-11-30", _SSGA),
    "us_tech_stock": _stocks("One US technology company", {"Technology": 100}, _US, None, None),
    "taiwan_tech_stock": _stocks("One Taiwanese technology company", {"Technology": 100}, {"Taiwan": 100}, None, None),
    "israel_stocks": _stocks("Israeli stocks", None, {"Israel": 100}, None, None),
    "stocks": _stocks("Stocks, countries and sectors unknown", None, None, None, None),
    "il_cash": _plain("Israeli money market (Israeli deposits and short bonds)", "Cash", "Israel"),
    "cash": _plain("Cash", "Cash", NO_COUNTRY),
    "il_bonds": _plain("Israeli bonds", "Bonds", "Israel"),
    "bonds": _plain("Bonds, country unknown", "Bonds", None),
    "gold": _plain("Gold", "Gold", NO_COUNTRY),
    "crypto": _plain("Crypto", "Crypto", NO_COUNTRY),
}

TICKERS = {
    "IMID": "acwi_imi", "IMID.L": "acwi_imi", "SPYI": "acwi_imi", "VOO": "sp500", "SPY": "sp500", "IVV": "sp500",
    "CSPX.L": "sp500", "VUSA.L": "sp500", "VUAA.L": "sp500", "IJH": "sp400", "MDY": "sp400", "ACWI": "acwi", "URTH": "world",
    "EEM": "emerging", "EQQQ.L": "nasdaq100", "FBTC": "crypto", "IAU": "gold", "GLDM": "gold",
    "QQQ": "nasdaq100", "QQQM": "nasdaq100", "TQQQ": "nasdaq100", "IVOV": "sp400_value",
    "SOXQ": "semis", "IWDA": "world", "IWDA.L": "world", "IBIT": "crypto", "SGOL": "gold", "GLD": "gold",
    "5117700": "il_cash",  # a TASE money market fund often saved by its number alone
    "AAPL": "us_tech_stock", "MSFT": "us_tech_stock", "NVDA": "us_tech_stock", "TSM": "taiwan_tech_stock",
}
LEVERAGE = {"TQQQ": 3}  # moves this many times its index each day

# Words in a name, checked in order, so the more specific come first.
WORDS = [
    ("il_cash", ("כספית", "money market")),
    ("il_bonds", ("תלגוב", "תל גוב", "ממשלתי שקלי")),
    ("sp400_value", ("midcap 400 value", "mid-cap 400 value")), ("sp400", ("midcap 400", "mid-cap 400")),
    ("sp500", ("s&p 500", "s&p500", "sp 500", "sp500")),
    ("nasdaq100", ("nasdaq-100", "nasdaq 100")),
    ("semis", ("phlx semiconductor",)),
    ("acwi_imi", ("acwi imi",)), ("acwi", ("acwi",)), ("europe", ("msci europe",)),
    ("emerging", ("msci emerging", "msci em ")), ("world", ("msci world",)),
    ("crypto", ("bitcoin",)), ("gold", ("physical gold",)),
    ("cash", ("free cash",)), ("stocks", ("מניות בודדות",)),
]
# The fund form's older, coarser market tag, for a fund nothing above recognises.
MARKET_PROFILES = {"us_large": "sp500", "us_tech": "nasdaq100", "global": "acwi", "europe": "europe", "emerging": "emerging",
                   "israel": "israel_stocks", "gold": "gold", "crypto": "crypto", "cash": "cash", "bonds": "bonds"}

# The market a profile belongs to (exposure.EXPOSURE_MARKETS labels), when the fund has no market tag.
MARKET_LABELS = {
    "sp500": "US large-cap", "nasdaq100": "US tech", "semis": "US tech", "us_tech_stock": "US tech",
    "sp400": "US mid-cap", "sp400_value": "US mid-cap", "world": "Global", "acwi": "Global", "acwi_imi": "Global",
    "europe": "Europe", "emerging": "Emerging markets", "taiwan_tech_stock": "Emerging markets", "israel_stocks": "Israel",
    "il_cash": "Cash", "cash": "Cash", "il_bonds": "Bonds", "bonds": "Bonds", "gold": "Gold", "crypto": "Crypto",
}
CURRENCY_OF = {
    "United States": "US dollar", "Israel": "Shekel", "United Kingdom": "Pound", "Japan": "Yen",
    "Switzerland": "Swiss franc", "Canada": "Canadian dollar", "Taiwan": "Taiwan dollar", "China": "Yuan",
    "South Korea": "Won", "India": "Rupee", "Australia": "Australian dollar",
    **dict.fromkeys(("France", "Germany", "Netherlands", "Spain", "Italy", "Belgium", "Finland", "Ireland", "Austria",
                     "Portugal", "Greece"), "Euro"),
}
CURRENCY_NAMES = {"USD": "US dollar", "ILS": "Shekel", "EUR": "Euro", "GBP": "Pound"}
NO_CURRENCY = "Gold and crypto"

REGIONS = {
    "North America": ("United States", "Canada"),
    "Israel": ("Israel",),
    "Europe": ("United Kingdom", "Switzerland", "France", "Germany", "Netherlands", "Spain", "Sweden", "Italy", "Denmark",
               "Belgium", "Finland", "Norway", "Ireland", "Austria", "Portugal", "Poland", "Greece", "Hungary", "Czechia"),
    "Asia-Pacific": ("Japan", "Taiwan", "China", "South Korea", "India", "Australia", "Hong Kong", "Singapore",
                     "New Zealand", "Malaysia", "Thailand", "Indonesia", "Philippines"),
    "Latin America": ("Brazil", "Mexico", "Peru", "Chile", "Colombia"),
    "Middle East and Africa": ("Saudi Arabia", "United Arab Emirates", "Qatar", "Kuwait", "Turkey", "South Africa"),
}
REGION_OF = {c: region for region, countries in REGIONS.items() for c in countries}


def profile_key(acc) -> str | None:
    """The PROFILES key this account is counted as, None when nothing is known."""
    if acc["exposure_index"] in PROFILES:
        return acc["exposure_index"]
    for text in (acc["symbol"], acc["name"]):
        if (text or "").strip().upper() in TICKERS:
            return TICKERS[text.strip().upper()]
    name = f"{acc['name']} {acc['track']} ".lower()
    for key, words in WORDS:
        if any(w in name for w in words):
            return key
    return MARKET_PROFILES.get(acc["exposure_market"])


# What a fund invests in, in a word or two, for today's map on the overview.
SHORT = {
    "sp500": "S&P 500", "nasdaq100": "Nasdaq 100", "sp400": "S&P 400", "sp400_value": "S&P 400 Value",
    "semis": "Semiconductors", "world": "MSCI World", "acwi": "ACWI", "acwi_imi": "ACWI IMI", "europe": "Europe",
    "emerging": "Emerging markets", "israel_stocks": "Israeli stocks", "il_cash": "Money market", "cash": "Cash",
    "il_bonds": "Israeli bonds", "bonds": "Bonds", "gold": "Gold", "crypto": "Crypto",
}


def short_label(acc) -> tuple[str, str]:
    """(label, manager) for today's map: ("S&P 500", ""), ("Nasdaq 100 ×3", ""), or a money market
    fund with the first word of its name, its manager: ("Money market", "קסם"). Single
    companies and unknown funds show their ticker, or their name when the symbol is a number."""
    key = profile_key(acc)
    name, symbol = (acc["name"] or "").strip(), (acc["symbol"] or "").strip()
    if key not in SHORT:
        return (symbol if symbol and not symbol.isdigit() else name), ""
    label = "Bitcoin" if key == "crypto" and "bitcoin" in name.lower() else SHORT[key]
    if n := leverage(acc):
        label += f" ×{n}"
    first = name.split()[0] if name.split() else ""
    manager = first if key == "il_cash" and first.lower() not in ("money", "כספית", "קרן") else ""
    return label, manager


def leverage(acc) -> int | None:
    return next((LEVERAGE[t] for t in ((acc["symbol"] or "").upper(), (acc["name"] or "").upper()) if t in LEVERAGE), None)


def weights(acc, kind: str) -> dict[str, float]:
    """Percentages by 'country', 'region', 'sector', 'asset', 'market' or 'currency' for one
    account - always of what the fund invests in. Who manages it, where it's listed and the
    currency it's quoted in don't count: an Israeli S&P 500 fund is US, in dollars."""
    key = profile_key(acc)
    profile = PROFILES.get(key or "")
    if kind == "currency":
        return _currencies(acc, profile)
    if kind == "market":
        return {MARKET_LABELS.get(key, UNTAGGED): 100}
    if not profile:
        return {UNTAGGED: 100}
    if kind == "asset":
        return {profile["asset"]: 100}
    split = profile["sectors"] if kind == "sector" else profile["countries"]
    if not split:
        return {UNTAGGED: 100}
    if kind != "region":
        return split
    out: dict[str, float] = {}
    for country, pct in split.items():
        region = REGION_OF.get(country, country)  # "No country" stays itself
        out[region] = out.get(region, 0) + pct
    return out


def _currencies(acc, profile) -> dict[str, float]:
    if profile and profile["asset"] in ("Gold", "Crypto"):
        return {NO_CURRENCY: 100}
    countries = profile["countries"] if profile else None
    if countries and NO_COUNTRY not in countries:
        out: dict[str, float] = {}
        for country, pct in countries.items():
            currency = CURRENCY_OF.get(country, OTHER)
            out[currency] = out.get(currency, 0) + pct
        return out
    # Only the form can tell for an unknown fund; cash is simply in its own currency.
    code = acc["exposure_currency"] or (acc["currency"] if profile and profile["asset"] == "Cash" else "")
    return {CURRENCY_NAMES.get(code.upper(), OTHER) if code else UNTAGGED: 100}


def split_amount(amount: int, split: dict[str, float]) -> dict[str, int]:
    """Whole agorot per slice, adding up to exactly `amount`; what the percentages
    don't cover is "Other", and rounding lands on the largest slice."""
    total = max(sum(split.values()), 100)
    out = {k: round(amount * pct / total) for k, pct in split.items()}
    rest = amount - sum(out.values())
    if sum(split.values()) < 99.9:
        out[OTHER] = out.get(OTHER, 0) + rest
    else:
        out[max(out, key=out.get)] += rest
    return out
