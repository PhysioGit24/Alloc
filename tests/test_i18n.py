"""Hebrew: each person's language, right to left, and a list of what still needs translating."""
import pathlib
import re

from app import i18n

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
    assert '<option value="he" lang="he" selected>' in page
    assert client.post("/settings/language", data={"language": "xx"}).status_code == 400
