"""Hebrew: each person's language, right to left, and a list of what still needs translating."""
import json
import pathlib
import re

import pytest

from app import i18n
from conftest import row_id

TEMPLATES = pathlib.Path(__file__).parent.parent / "app" / "templates"


def test_every_text_marked_for_translation_has_hebrew():
    marked = {a or b for f in TEMPLATES.glob("*.html") for a, b in re.findall(r"""_\(\s*(?:"([^"]+)"|'([^']+)')""", f.read_text())}
    missing = sorted(marked - set(i18n.HE))
    assert not missing, "No Hebrew yet for:\n" + "\n".join(missing)


def test_hebrew_keeps_every_placeholder():
    for english, hebrew in i18n.HE.items():
        assert set(re.findall(r"\{\w+\}", english)) == set(re.findall(r"\{\w+\}", hebrew)), english


def test_a_missing_word_shows_in_english():
    assert i18n.t("Not translated yet", "he") == "Not translated yet"
    assert i18n.t("Signed in as {name}", "he", name="Alex") == "החשבון של Alex"
    assert i18n.t("Braces {stay}", "en") == "Braces {stay}"


def test_each_person_picks_a_language_and_the_page_turns_right_to_left(client):
    assert 'dir="ltr"' in client.get("/settings").text
    assert client.post("/settings/language", data={"language": "he"}, follow_redirects=False).status_code == 303
    assert client.db.execute("SELECT language FROM users WHERE name = 'Alex'").fetchone()[0] == "he"
    assert client.db.execute("SELECT language FROM users WHERE name = 'Partner'").fetchone()[0] == "en"
    client.users["Alex"]["language"] = "he"  # the test sign-in skips the database
    page = client.get("/settings").text
    assert '<html lang="he" dir="rtl">' in page and ">הגדרות</h1>" in page and "סקירה" in page
    assert 'value="he" lang="he" aria-pressed="true">עברית</button>' in page
    assert client.post("/settings/language", data={"language": "xx"}).status_code == 400


# Index names are proper names, like the S&P 500: they stay as they are.
INDEX_NAMES = {"S&amp;P 500", "S&P 500", "S&amp;P", "MSCI", "Nasdaq-100", "PHLX Semiconductor", "MidCap", "World", "Europe",
               "Emerging Markets", "ACWI", "IMI", "Value", "Trinity"}


def _english_left(html: str, allowed: set[str]) -> list[str]:
    """Latin words a Hebrew reader would still see: page text, button labels and placeholders,
    without fund names, tickers and the people's names."""
    html = re.sub(r"<(script|style|svg)\b.*?</\1>", " ", html, flags=re.S | re.I)
    html = re.sub(r"<code>.*?</code>|<bdi dir=\"ltr\">.*?</bdi>", " ", html, flags=re.S)  # the activity log's raw records
    seen = " ".join(re.findall(r'(?:placeholder|aria-label|title)="([^"]*)"', html))
    text = re.sub(r"<[^>]+>", " ", html) + " " + seen + " " + re.search(r"<title>(.*?)</title>", html, re.S)[1]
    for name in sorted(allowed, key=len, reverse=True):
        text = text.replace(name, " ")
    return sorted(set(re.findall(r"[A-Za-z][A-Za-z'’-]+", text)))


def test_the_translated_pages_have_no_english_left_in_hebrew(client):
    from scripts import seed_demo
    from app import logic
    client.db.execute("DELETE FROM users")
    client.db.commit()
    seed_demo.seed(client.db)
    for n, user in enumerate(client.users.values(), start=1):  # the seeded people replace the fixture's
        user["id"] = row_id(client.db, "users", n)
    month = logic.current_month()
    client.post(f"/session/{month}/plan", data={"savings_amount": "10,000", "alloc_long_term": "", "next": "buy"})
    client.users["Alex"]["language"] = client.users["Partner"]["language"] = "he"
    allowed = {r[0] for r in client.db.execute("SELECT name FROM accounts UNION SELECT symbol FROM accounts "
                                                 "UNION SELECT name FROM goals UNION SELECT name FROM users "
                                                 "UNION SELECT institution FROM accounts") if r[0]} | {"Alex", "Partner", "IRA", "K", "Alloc", "English", "VOO", "USD", "ILS", "EUR", "GBP", "UTC", "Face ID", "State Street", "ChartRow", "ETF Research Center", "QQQ", "SOXQ", "RiseUp", "balances:read", "budget:read", "CSV"} | INDEX_NAMES  # currency codes and the example ticker stay
    pages = ["/", "/?range=1m", "/funds", "/funds?g=hishtalmut_ira", "/?range=all", "/?range=retire", "/accounts?view=broker", "/more",
             "/settings?only=language"] + [f"/accounts?g={g}" for g in ("emergency", "short_term", "long_term", "ira")] + \
            [f"/session/{month}?step={s}" for s in ("balances", "amount", "split", "buy", "approve")] + \
            [f"/accounts/goal/{g}" for g in ("emergency", "long_term", "ira")] + \
            ["/accounts/add?g=long_term", "/accounts/add", "/accounts/add-several?g=long_term", "/accounts/goal/long_term?saved=1"] + \
            [f"/accounts/{a}/edit" for (a,) in client.db.execute("SELECT id FROM accounts")] + \
            [f"/accounts/broker/{i}" for (i,) in client.db.execute("SELECT DISTINCT institution FROM accounts WHERE institution != ''")] + \
            ["/calculator", "/calculator?portfolio=long_term&amount=10,000", "/goals", "/goals?income=15,000", "/returns", "/networth",
             "/tracks", "/exposure", "/exposure?by=country&by=region&by=sector&by=asset&by=market&by=currency", "/retirement",
             f"/year/{month[:4]}", "/log", "/audit", "/settings", "/settings/riseup", "/passkeys"]
    client.approve(month)
    client.switch("Partner")
    client.approve(month)
    pages.append(f"/session/{month}")
    left = {}
    for path in pages:
        page = client.get(path)
        assert page.status_code == 200, path
        body = page.text
        if words := _english_left(body, allowed):
            left[path] = words
    assert not left, "\n".join(f"{p}: {' '.join(w)}" for p, w in left.items())


@pytest.mark.parametrize("english", [
    "Exchange rates are from 3 Dec 2026.",
    "No price found for X. Check its number or ticker.",
    "X's price is from 1 Nov 2026.",
    "X has no balance yet.", "X was last updated on 1 Oct 2026.", "November's session isn't approved yet.",
    "X moved ⁦+5.2%⁩ since 14 Dec 2026 (estimate).", "US tech is 80% of your money, above your 70% setting.",
    "The RiseUp connection expires on 9 Jan 2027.", "The RiseUp connection has expired.",
    "3 balances need updating: X, Y and Z.", "Buy 4 units of X", "Sell 2.5 units of X", "Buy X", "Invest in Long-term savings",
    "Move to Emergency fund", "Left as cash from Long-term portfolio",
    "The emergency fund covers 1.5 months, below your 3-month minimum. ⁦₪22,500⁩ would bring it to 3 months.",
    "Brings the emergency fund toward 3 months of living expenses.", "Keeps on schedule: X, Y.",
    "20.0% → 19.7% (target 20%)", "The targets add up to 90%, not 100%. Shares are compared against them as they are.",
    "No unit price yet for X, so those show an amount instead of units.",
    "Left out, because no price was ever found for X. Check the number or ticker.",
    "At this rate, reached in 2 years, 3 months", "100% of ⁦₪60,000⁩ target · updated 14 Dec 2026",
    "2 funds are outside the ±10% band.", "Not taxed; rebalancing by selling is allowed. 3 funds.",
    "the split adds up to ⁦₪5⁩, but this month's savings are ⁦₪6⁩",
])
def test_sentences_the_app_builds_come_out_in_hebrew(english):
    hebrew = i18n.tr(english, "he")
    assert not re.search(r"[A-Za-z]{2,}", hebrew.replace("VOO", "").replace("Yahoo", "").replace("US", "").replace("RiseUp", "")), hebrew


def test_dates_and_durations_in_hebrew():
    assert i18n.tr("In 20 years", "he") == "בעוד 20 שנים" and i18n.tr("In 1 year", "he") == "בעוד שנה"
    assert i18n.tr("14 Dec 2026", "he") == "14 בדצמבר 2026" and i18n.tr("October 2026", "he") == "אוקטובר 2026"
    assert i18n.tr("1 month", "he") == "חודש" and i18n.tr("2 years, 3 months", "he") == "שנתיים ו־3 חודשים"


def test_names_people_typed_are_never_translated():
    assert i18n.tr("Bonds has no balance yet.", "he") == "עדיין אין יתרה עבור Bonds."
    assert i18n.tr("Buy 3 units of Buy Apple", "he") == "קנייה של 3 יחידות של Buy Apple"
    assert i18n.tr("May holiday", "he") == "May holiday" and i18n.tr("May 2027", "he") == "מאי 2027"
    assert i18n.tr("0 months", "he") == "0 months"  # never shown, but never blank either


def test_every_word_the_page_scripts_show_has_hebrew():
    static = TEMPLATES.parent / "static"
    used = {a or b for f in ("fund-lookup.js", "add-several.js", "webauthn.js", "setup.js")
            for a, b in re.findall(r"""\bt\(\s*(?:"([^"]+)"|'([^']+)')""", (static / f).read_text())}
    assert used and not used - set(i18n.JS), used - set(i18n.JS)


def test_the_script_words_come_before_any_script_that_reads_them(client):
    client.users["Alex"]["language"] = "he"
    page = client.get("/accounts/add-several?g=long_term").text
    assert page.index('id="words"') < page.index("add-several.js") and page.index('id="words"') < page.index("fund-lookup.js")


def test_signed_out_pages_are_hebrew_until_english_is_picked(client):
    client.cookies.clear()
    for path in ("/login", "/register?code=x"):
        page = client.get(path, headers={"Accept-Language": "en-US"}).text
        assert '<html lang="he" dir="rtl">' in page and not _english_left(page, {"Alloc", "Face ID", "English"}), path
        client.cookies.set("lang", "en", domain="testserver.local")
        assert '<html lang="en" dir="ltr">' in client.get(path, headers={"Accept-Language": "he-IL"}).text
        client.cookies.clear()


def test_setup_has_no_english_left_in_hebrew(client):
    client.db.execute("DELETE FROM settings WHERE key = 'setup_done'")
    client.db.commit()
    client.users["Alex"]["language"] = "he"
    for step in ("welcome", "goals", "comfort", "split", "accounts", "funds", "review"):
        page = client.get(f"/setup?step={step}")
        assert page.status_code == 200 and not _english_left(page.text, {"Alex", "Partner", "Alloc", "IRA", "English"}), (step, _english_left(page.text, set()))


def test_typed_goal_names_and_lists_in_setup():
    assert i18n.tr("Buy a car (\u2066₪50,000\u2069 by 2030)", "he") == "Buy a car (\u2066₪50,000\u2069 עד 2030)"
    assert i18n.tr("Car (by 2030)", "he") == "רכב (עד 2030)"
    assert i18n.tr("Buy a car: the year should be 2026 or later.", "he") == "Buy a car: השנה צריכה להיות 2026 או מאוחר יותר."
    assert i18n.tr("Stocks 60%", "he") == "מניות 60%" and i18n.tr("Cash 10%", "he") == "מזומן 10%"


def test_every_text_on_the_phone_screens_has_hebrew():
    web = TEMPLATES.parent.parent / "web"
    words = json.loads(re.search(r"var HE = (\{.*?\n  \});", (web / "words.js").read_text(), re.S)[1])
    shown = set()
    for name in ("index.html", "unlock.html", "update.html"):
        html = re.sub(r"<(script|style)\b.*?</\1>|<!.*?>|<p lang=\"he\".*?</p>|<p class=\"muted legal\">.*?</p>", "", (web / name).read_text(), flags=re.S)
        shown |= set(re.findall(r'(?:title|aria-label|placeholder)="([^"]+)"', html))
        shown |= {text.strip() for text in re.split(r"<[^>]+>", html)}
    for name in ("router.js", "unlock.js", "store.js", "keys.js"):
        code = re.sub(r"^\s*//.*$| // .*$", "", (web / name).read_text(), flags=re.M)
        # Messages: a literal that starts with a capital and has a space, or is given to Error, a label or fail().
        for pattern in (r"""(['"`])([A-Z](?:(?!\1).)* (?:(?!\1).)*)\1""",
                        r"""(?:Error\(|textContent: |textContent = |fail\(|alertWith\([^,]*, )(['"`])((?:(?!\1).)+)\1"""):
            shown |= {re.sub(r"\$\{[^}]*\}", "{x}", m[1]).strip() for m in re.findall(pattern, code)}
    shown -= {"", "Alloc", "English", "עברית", "Failed:"}  # "Failed:" gets its reason added
    missing = sorted(shown - set(words))
    assert not missing, "No Hebrew yet for:\n" + "\n".join(missing)
