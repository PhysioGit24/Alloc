"""Hebrew for the pages. A text with no entry here shows in English, so a page is never blank;
tests/test_i18n.py lists every text in the templates that still needs one."""
from jinja2 import pass_context

LANGUAGES = {"en": "English", "he": "עברית"}

# Speaks to the household in the plural, or with a verbal noun, so it never assumes anyone's gender.
HE = {
    # Menus
    "Monthly": "שוטף", "Overview": "סקירה", "Monthly session": "פגישה חודשית", "Calculator": "מחשבון",
    "Decision log": "יומן החלטות", "Money": "כסף", "Accounts": "חשבונות", "Net worth": "שווי נקי", "Goals": "יעדים",
    "Investments": "השקעות", "Tracks": "מסלולים", "Returns": "תשואות", "Exposure": "חשיפה", "Long view": "לטווח ארוך",
    "Pension": "פנסיה", "Year-end": "סיכום שנה", "Settings": "הגדרות", "Main": "ראשי",
    "Home": "בית", "Session": "פגישה", "More": "עוד",
    "Color theme": "ערכת צבעים", "Auto": "אוטומטי", "Light": "בהיר", "Dark": "כהה",
    # Footer
    "Signed in as {name}": "החשבון של {name}", "Activity log": "יומן פעילות", "Sign out": "יציאה",
    # Language setting
    "Language": "שפה", "Each of you picks your own.": "השפה נשמרת בנפרד לכל חשבון.", "Save language": "שמירת השפה",
}


def lang_of(user) -> str:
    return (user or {}).get("language") or "en"


def t(text: str, lang: str, **values) -> str:
    text = HE.get(text, text) if lang == "he" else text
    return text.format(**values) if values else text


@pass_context
def gettext(ctx, text: str, **values) -> str:
    """`{{ _("Signed in as {name}", name=user.name) }}` in a template: the signed-in person's language."""
    return t(text, lang_of(ctx.get("user")), **values)
