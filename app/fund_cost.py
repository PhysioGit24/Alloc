"""Estimated yearly cost of a fund, in percent, so search results can be ranked cheapest first."""

# Irish ETFs on TASE: ISIN -> (TER %, invests in equities). TASE does not publish their fees.
# TER typed in from justetf.com ETF profiles (issuer figures), 2026-12-21. Bond funds pay no dividend drag here.
IE_ETFS = {
    "IE000716YHJ7": (0.15, True),
    "IE000AWRDWI7": (0.49, True),
    "IE000BRM9046": (0.35, True),
    "IE000I8KRLL9": (0.35, True),
    "IE00B1FZSC47": (0.1, False),
    "IE00B3DWVS88": (0.09, True),
    "IE00B3VSSL01": (0.14, True),
    "IE00B3VWN393": (0.07, False),
    "IE00B3VWN518": (0.07, False),
    "IE00B3WJKG14": (0.15, True),
    "IE00B3WMTH43": (0.14, True),
    "IE00B3YCGJ38": (0.05, True),
    "IE00B42NKQ00": (0.15, True),
    "IE00B42Q4896": (0.14, True),
    "IE00B43HR379": (0.15, True),
    "IE00B4JNQZ49": (0.15, True),
    "IE00B4K48X80": (0.12, True),
    "IE00B53SZB19": (0.3, True),
    "IE00B5BMR087": (0.07, True),
    "IE00B60SWW18": (0.19, True),
    "IE00B60SWX25": (0.05, True),
    "IE00B60SX394": (0.05, True),
    "IE00B60SX402": (0.25, True),
    "IE00B6R52259": (0.2, True),
    "IE00BDFGJ627": (0.1, False),
    "IE00BF2GFJ42": (0.06, False),
    "IE00BFZPF322": (0.39, False),
    "IE00BGBN6P67": (0.65, True),
    "IE00BK80XL30": (0.35, True),
    "IE00BKM4GZ66": (0.18, True),
    "IE00BKS7L097": (0.09, True),
    "IE00BNGJJT35": (0.2, True),
    "IE00BNRQM384": (0.2, True),
    "IE00BQT3WG13": (0.4, True),
    "IE00BYMS5W68": (0.49, True),
    "IE00BYXPSP02": (0.07, False),
    "IE00BYXYYJ35": (0.2, False),
    "IE00BYXYYK40": (0.45, False),
    "IE00BYXYYL56": (0.5, False),
    "IE00BYXYYP94": (0.2, False),
    "IE00BYZK4552": (0.4, True),
    "IE00BZ043R46": (0.1, False),
    "IE00BZCQB185": (0.65, True),
}


def cost(isin: str, fee: float | None = None, abroad: float = 0) -> float | None:
    """TER/fee plus dividend drag, or None if unknown.

    Assumes a 1.2% dividend yield, taxed 15% at source for Irish funds (treaty) and 25% for Israeli funds, scaled by their share abroad.
    """
    if isin in IE_ETFS:
        ter, equity = IE_ETFS[isin]
        return ter + (1.2 * 0.15 if equity else 0)
    if isin.startswith("IL") and fee is not None:
        return fee + 1.2 * 0.25 * abroad
    return None
