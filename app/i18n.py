"""Hebrew for the pages. A text with no entry here shows in English, so a page is never blank;
tests/test_i18n.py lists every text in the templates that still needs one.

Text written in a template is marked `_("...")`. Text the app builds in Python (alerts, notes,
plans) goes through the `tr` filter, which matches it against PATTERNS below; dates and
durations inside it are translated on the way."""
import re

from jinja2 import pass_context
from markupsafe import Markup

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
    # Buckets, portfolios and markets
    "Emergency fund": "קרן חירום", "Short-term savings": "חיסכון לטווח קצר", "Long-term savings": "חיסכון לטווח ארוך",
    "Keren Hishtalmut": "קרן השתלמות", "IRA": "IRA", "Long-term portfolio": "תיק לטווח ארוך",
    "Short-term portfolio": "תיק לטווח קצר", "Pension + Hishtalmut": "פנסיה והשתלמות",
    "US large-cap": "ארה״ב, חברות גדולות", "US mid-cap": "ארה״ב, חברות בינוניות", "US tech": "ארה״ב, טכנולוגיה",
    "Global": "עולמי", "Europe": "אירופה", "Israel": "ישראל", "Emerging markets": "שווקים מתעוררים", "Gold": "זהב",
    "Crypto": "קריפטו", "Bonds": "אג״ח", "Cash": "מזומן", "Other": "אחר", "Untagged": "לא מסווג",
    "Savings": "חיסכון",
    # Overview
    "Start the {month} session": "להתחיל את פגישת {month}", "Continue the {month} session": "להמשיך את פגישת {month}",
    "Year-end summary": "סיכום שנה", "Your {year} in review is ready.": "הסיכום של {year} מוכן.",
    "What you saved, what it earned and what's taxed.": "כמה חסכתם, כמה זה הרוויח ומה חייב במס.",
    "See {year}": "לסיכום {year}",
    "Pension at retirement, expected": "הפנסיה בפרישה, בתרחיש הצפוי", "in {duration}": "בעוד {duration}",
    "Range {low} to {high}": "טווח: {low} עד {high}", "about {amount} a month": "בערך {amount} בחודש",
    "What if?": "מה אם?", "Savings, without pension": "חיסכון, בלי פנסיה",
    "today": "היום", "this month": "החודש", "since {date}": "מאז {date}", "estimate": "הערכה",
    "With pension": "כולל פנסיה", "After tax, without pension (estimate)": "אחרי מס, בלי פנסיה (הערכה)",
    "Pension projection": "תחזית הפנסיה", "Savings over time": "החיסכון לאורך זמן",
    "The line grows from here: the daily estimate adds a point each day.":
        "הקו יגדל מכאן: ההערכה היומית מוסיפה נקודה בכל יום.",
    "Add your {fund} or set its monthly deposits in {settings} to see a projection.":
        "כדי לראות תחזית, הוסיפו את {fund} או הגדירו את ההפקדות החודשיות ב{settings}.",
    "pension fund": "קרן הפנסיה",
    "Set the years to retirement on the {settings} page to see a projection.":
        "כדי לראות תחזית, הגדירו את מספר השנים עד הפרישה בעמוד {settings}.",
    "Enter your balances on the {accounts} page and the chart starts today.":
        "הזינו יתרות בעמוד {accounts}, והגרף יתחיל מהיום.",
    "Chart range": "טווח הגרף", "1 year": "שנה", "All time": "מההתחלה", "Retirement": "פרישה",
    "Needs attention": "דורש טיפול", "Nothing right now.": "אין כרגע כלום.", "Breakdown": "חלוקה",
    "Buckets": "לפי ייעוד", "No goals yet. {add} to see your progress here.": "עדיין אין יעדים. {add} כדי לראות כאן את ההתקדמות.",
    "Add a goal": "הוספת יעד", "Nothing to show yet.": "אין עדיין מה להציג.",
    "No amount set yet": "עוד לא נקבע סכום", "Reached": "הושג",
    "No recent saving toward it, so no pace yet": "לא נחסך לטובתו לאחרונה, אז אין עדיין קצב",
    "it was added": "שנוסף",
    # Chart
    "Line: expected. Shaded: cautious to strong.": "הקו: התרחיש הצפוי. האזור המוצלל: מזהיר עד חזק.",
    "Dashed: no balances or prices were recorded then.": "קו מקווקו: לא נרשמו אז יתרות או מחירים.",
    "Today": "היום",
    # Monthly session
    "Steps": "שלבים", "Balances": "יתרות", "Amount": "סכום", "Split": "חלוקה", "Buy": "קנייה", "Approve": "אישור",
    "{month} is done": "{month} הסתיים", "Approved by {names} on {date}. This month is locked.":
        "אושר על ידי {names} ב־{date}. החודש נעול.",
    "Invested this month": "הושקע החודש", "Transfers and purchases to make": "העברות וקניות לביצוע",
    "Tick each one once it's done. A purchase adds its units and the money to that fund, so its balance and profit or loss stay right.":
        "סמנו כל שורה אחרי הביצוע. קנייה מוסיפה את היחידות ואת הכסף לקרן, כך שהיתרה והרווח או ההפסד נשארים נכונים.",
    "Mark as not done": "סימון כלא בוצע", "Mark as done": "סימון כבוצע", "Added to the fund.": "נוסף לקרן.",
    "Which fund?": "לאיזו קרן?", "Nowhere yet (won't count in your totals)": "עדיין לא לשום קרן (לא ייכלל בסכומים)",
    "Units": "יחידות", "Got ₪": "התקבל ₪", "Paid ₪": "שולם ₪", "See the decision log": "ליומן ההחלטות",
    "First, today's balances": "קודם, היתרות של היום",
    "These funds have no units to price them, so their balance only changes when you type it. Leave one empty to keep it as it is.":
        "לקרנות האלה אין יחידות לתמחור, אז היתרה משתנה רק כשמקלידים אותה. שדה ריק משאיר את היתרה כמו שהיא.",
    "{amount} on {date}": "{amount} ב־{date}", "no balance yet": "אין עדיין יתרה", "Save and continue": "שמירה והמשך",
    "Skip": "דילוג", "How much is left to invest this month?": "כמה נשאר להשקיע החודש?", "Back": "חזרה",
    "Continue": "המשך", "Where should {amount} go?": "לאן ילכו {amount}?",
    "Suggested by your priority rules": "הצעה לפי כללי העדיפות שלכם", "Use this split": "לבחור בחלוקה הזו",
    "All to long-term savings": "הכול לחיסכון לטווח ארוך", "Default": "ברירת מחדל", "default": "ברירת מחדל",
    "Keeps everything in the buy-only portfolio.": "הכול נשאר בתיק של קנייה בלבד.",
    "Set your own split": "חלוקה משלכם",
    "Hishtalmut and pension are funded automatically. Leave long-term blank and it gets whatever is not placed elsewhere.":
        "ההשתלמות והפנסיה מופקדות אוטומטית. טווח ארוך שנשאר ריק מקבל את כל מה שלא חולק למקום אחר.",
    "Notes for the decision log": "הערות ליומן ההחלטות", "Save this split": "שמירת החלוקה", "Right now:": "כרגע:",
    "Buy these this month": "מה לקנות החודש",
    "Targets are set on each bucket's Edit funds page. Once you both approve, this becomes your checklist, and ticking a purchase adds it to the fund.":
        "את היעדים קובעים בעמוד עריכת הקרנות של כל ייעוד. אחרי ששניכם מאשרים, זו הופכת לרשימת המשימות, וסימון קנייה מוסיף אותה לקרן.",
    "Approve {month} together": "אישור משותף של {month}",
    "Approved so far by {names}. Waiting for the other partner.": "אישורים עד עכשיו: {names}. מחכים לאישור השני.",
    "Each of you approves on your own device. The month locks once you both have; any later change resets the approvals.":
        "האישור נעשה מכל מכשיר בנפרד. החודש ננעל אחרי ששניכם אישרתם, וכל שינוי אחר כך מאפס את האישורים.",
    "Approve as {name}": "אישור בתור {name}",
    # A calculator plan
    "no tax event": "בלי אירוע מס", "Fund": "קרן", "Share now → after": "חלק עכשיו ← אחרי", "Sell": "מכירה",
    "Buy only": "קנייה בלבד", "Buy & sell": "קנייה ומכירה",
    "No trades: the amount is too small for the minimum trade size and fees.":
        "אין עסקאות: הסכום קטן מדי לגודל העסקה המינימלי ולעמלות.",
    "Nothing to invest, so nothing to buy.": "אין מה להשקיע, אז אין מה לקנות.",
    "Sold {amount}": "נמכר: {amount}", "Bought {amount}": "נקנה: {amount}", "fees {amount}": "עמלות: {amount}",
    "cash left {amount}.": "נשאר במזומן: {amount}.",
    "Still outside the ±{band}% band: {names}.": "עדיין מחוץ לטווח של ±{band}%: {names}.",
    "About 1 more deposit of this size would bring it back, without selling.":
        "בערך עוד הפקדה אחת בגודל הזה תחזיר לטווח, בלי למכור.",
    "About {n} more deposits of this size would bring it back, without selling.":
        "בערך עוד {n} הפקדות בגודל הזה יחזירו לטווח, בלי למכור.",
    "Deposits of this size alone won't bring it back within 10 years.":
        "הפקדות בגודל הזה לבדן לא יחזירו לטווח בתוך 10 שנים.",
    "Everything is within its band afterwards.": "אחרי זה הכול בתוך הטווח.",
    # Accounts
    "View accounts": "תצוגת חשבונות", "By goal": "לפי ייעוד", "By broker": "לפי גוף",
    "Saved. There's no price for that purchase date, so the gain counts from the day you entered the fund.":
        "נשמר. אין מחיר לתאריך הקנייה הזה, אז הרווח נספר מהיום שבו הקרן נוספה.",
    "No short-term, long-term, IRA or emergency accounts yet.": "עדיין אין חשבונות לטווח קצר, לטווח ארוך, IRA או חירום.",
    "Keren Hishtalmut and pension accounts are on the {page} page instead.": "קרנות השתלמות ופנסיה נמצאות בעמוד {page}.",
    "Recorded 1 purchase. Units and balances are updated.": "נרשמה קנייה אחת. היחידות והיתרות עודכנו.",
    "Recorded {n} purchases. Units and balances are updated.": "נרשמו {n} קניות. היחידות והיתרות עודכנו.",
    ", counting the funds held in units": ", לפי הקרנות שמוחזקות ביחידות",
    "Add a fund": "הוספת קרן", "Edit funds": "עריכת קרנות", "Funds in {group}": "הקרנות ב{group}",
    "on {amount} invested": "על {amount} שהושקעו", "On target": "ביעד", "Below": "מתחת ליעד", "Above": "מעל היעד",
    "Updated daily. Latest prices: {date}": "מתעדכן כל יום. המחירים האחרונים: {date}", "No daily price:": "אין מחיר יומי:",
    "No funds here yet. {add}.": "עדיין אין כאן קרנות. {add}.", "Add one": "להוספת קרן",
    "against what you put in": "ביחס למה שהופקד", "since you bought or entered each fund": "מאז שכל קרן נקנתה או נוספה",
    "Buy only, so selling never triggers tax.": "קנייה בלבד, כך שאין מכירה שמחייבת במס.",
    "Not taxed; rebalancing by selling is allowed.": "פטור ממס, ומותר לאזן גם במכירה.",
    "Set your monthly living costs in Settings to see how many months this covers.":
        "הגדירו את הוצאות המחיה החודשיות בהגדרות כדי לראות לכמה חודשים זה מספיק.",
    "1 fund.": "קרן אחת.", "1 fund is outside the ±{band}% band.": "קרן אחת מחוץ לטווח של ±{band}%.",
    # Errors that reach these pages
    "That can't be changed": "אי אפשר לשנות את זה", "Back to the overview": "חזרה לסקירה",
    "save the split before approving": "צריך לשמור את החלוקה לפני האישור.",
    "Check the units and amount": "כדאי לבדוק את היחידות ואת הסכום.",
    "Type an amount such as 1,250 or 12.50.": "הקלידו סכום כמו 1,250 או 12.50.",
    "Type a number such as 1,250 or 12.50.": "הקלידו מספר כמו 1,250 או 12.50.",
    "That number is too large.": "המספר גדול מדי.",
    "An amount such as 1,250 or 12.50": "סכום כמו 1,250 או 12.50", "A number such as 12 or 12.5": "מספר כמו 12 או 12.5", "amounts cannot be negative": "סכום לא יכול להיות שלילי.",
}

# Sentences the app builds in Python, with {name} for each part that changes. Each part is
# translated in turn, so a bucket name or a date inside a sentence comes out in Hebrew too.
PATTERNS = [
    ("{pct}% of {target} target", "{pct}% מהיעד של {target}"),
    ("{pct}% of {target} target.", "{pct}% מהיעד של {target}."),
    ("{pct}% of savings", "{pct}% מהחיסכון"),
    ("updated {date}", "עודכן ב־{date}"),
    ("{funded} of {target}", "{funded} מתוך {target}"),
    ("At this rate, reached in {months}", "בקצב הזה, יושג בעוד {months}"),
    ("since {date}", "מאז {date}"),
    ("{source} hasn't updated since {since}, so estimates use the last good data.",
     "{source} לא התעדכן מאז {since}, אז ההערכות מבוססות על הנתונים התקינים האחרונים."),
    ("No price found for {name}.", "לא נמצא מחיר עבור {name}."),
    ("Check its number or ticker.", "כדאי לבדוק את המספר או הטיקר."),
    ("{name}'s latest price is from {date}, so its value may be out of date.",
     "המחיר האחרון של {name} הוא מ־{date}, אז ייתכן שהשווי לא מעודכן."),
    ("{name} has no balance yet.", "עדיין אין יתרה עבור {name}."),
    ("{name} was last updated on {date}.", "{name} עודכן לאחרונה ב־{date}."),
    ("{month}'s session isn't approved yet.", "הפגישה של {month} עוד לא אושרה."),
    ("{name} moved {pct} since {date} (estimate).", "{name}: שינוי של {pct} מאז {date} (הערכה)."),
    ("{market} is {pct}% of your money, above your {limit}% setting.",
     "{market}: {pct}% מהכסף שלכם, מעל ההגדרה של {limit}%."),
    ("{n} balances need updating: {names}.", "צריך לעדכן {n} יתרות: {names}."),
    ("Buy {units} units of {fund}", "קנייה של {units} יחידות של {fund}"),
    ("Sell {units} units of {fund}", "מכירה של {units} יחידות של {fund}"),
    ("Buy {fund}", "קנייה: {fund}"), ("Sell {fund}", "מכירה: {fund}"),
    ("Invest in {bucket}", "השקעה ב{bucket}"), ("Move to {bucket}", "העברה ל{bucket}"),
    ("Left as cash from {portfolio}", "נשאר במזומן מ{portfolio}"),
    ("The emergency fund covers {months} months, below your {min}-month minimum.",
     "קרן החירום מספיקה ל־{months} חודשים, פחות מהמינימום שלכם, {min} חודשים."),
    ("{amount} would bring it to {min} months.", "{amount} יביאו אותה ל־{min} חודשים."),
    ("Set your monthly living expenses in Settings to track emergency fund coverage.",
     "הגדירו את הוצאות המחיה החודשיות בהגדרות כדי לעקוב אחרי קרן החירום."),
    ("Brings the emergency fund toward {n} months of living expenses.", "מקרב את קרן החירום ל־{n} חודשי מחיה."),
    ("Keeps on schedule: {names}.", "שומר על לוח הזמנים: {names}."),
    ("Everything left goes to long-term savings.", "כל השאר הולך לחיסכון לטווח ארוך."),
    ("{before}% → {after}% (target {target}%)", "{before}% ← {after}% (יעד {target}%)"),
    ("Set a target % for each fund in the {portfolio} on the Accounts page, and the calculator will split the money between them.",
     "הגדירו יעד באחוזים לכל קרן ב{portfolio} בעמוד החשבונות, והמחשבון יחלק ביניהן את הכסף."),
    ("The targets add up to {n}%, not 100%.", "סכום היעדים הוא {n}%, לא 100%."),
    ("Shares are compared against them as they are.", "החלקים מושווים אליהם כמו שהם."),
    ("No unit price yet for {names}, so those show an amount instead of units.",
     "עדיין אין מחיר ליחידה עבור {names}, אז מוצג סכום במקום יחידות."),
    ("Left out, because no price was ever found for {names}.", "לא נכללו, כי מעולם לא נמצא מחיר עבור {names}."),
    ("Check the number or ticker.", "כדאי לבדוק את המספר או הטיקר."),
    ("Buying alone brings every fund within its band, so nothing needs selling.",
     "קנייה לבדה מחזירה כל קרן לטווח, אז אין צורך למכור."),
    ("the split adds up to {split}, but this month's savings are {savings}",
     "סכום החלוקה הוא {split}, אבל החיסכון החודש הוא {savings}."),
    ("{months} months of living costs.", "{months} חודשי מחיה."),
    ("Goal: {low}–{high}.", "היעד: {low}–{high}."),
    ("{n} funds are outside the ±{band}% band.", "{n} קרנות מחוץ לטווח של ±{band}%."),
    ("Every fund is inside the ±{band}% band.", "כל הקרנות בתוך הטווח של ±{band}%."),
    ("{n} funds.", "{n} קרנות."),
    ("{now}% now", "{now}% עכשיו"), ("target {target}%", "יעד {target}%"),
    ("{share}% of this bucket", "{share}% מהייעוד"),
    ("{month} is approved and locked", "{month} אושר ונעול."),
]
# Most specific first, so "{share}% of this bucket" wins over "{funded} of {target}".
PATTERNS = [(re.compile(re.sub(r"\\\{(\w+)\\\}", r"(?P<\1>.+?)", re.escape(e))), h)
            for e, h in sorted(PATTERNS, key=lambda p: -len(re.sub(r"\{\w+\}", "", p[0])))]

TYPED = {"name", "fund", "names", "source"}

MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
          "November", "December"]
HE_MONTHS = ["ינואר", "פברואר", "מרץ", "אפריל", "מאי", "יוני", "יולי", "אוגוסט", "ספטמבר", "אוקטובר", "נובמבר",
             "דצמבר"]
_ABBR = "|".join(m[:3] for m in MONTHS)
_DAY = re.compile(rf"\b(\d{{1,2}}) ({_ABBR}) (\d{{4}})\b")
_MONTH = re.compile(rf"\b({'|'.join(MONTHS)}|{_ABBR})(?= \d{{4}}\b)")  # only with a year, so "May Growth Fund" stays
_DURATION = re.compile(r"(?:(\d+) years?)?(?:, )?(?:(\d+) months?)?")


def _month_he(name: str) -> str:
    return HE_MONTHS[[m[:3] for m in MONTHS].index(name[:3])]


def _count(n: int, one: str, two: str, many: str) -> str:
    return one if n == 1 else two if n == 2 else f"{n} {many}"


def _dates(text: str) -> str:
    """'14 Dec 2026' -> '14 בדצמבר 2026', 'October 2026' and 'Oct 2026' -> 'אוקטובר 2026'."""
    text = _DAY.sub(lambda m: f"{m[1]} ב{_month_he(m[2])} {m[3]}", text)
    return _MONTH.sub(lambda m: _month_he(m[1]), text)


def tr(text, lang: str) -> str:
    """A sentence the app built in English, in `lang`. Anything it doesn't know stays English."""
    if lang != "he" or not text:
        return text
    text = str(text)
    if text in HE:
        return HE[text]
    if text in MONTHS:
        return _month_he(text)
    if (d := _DURATION.fullmatch(text)) and any(d.groups()) and any(int(g) for g in d.groups() if g):
        years, months = (int(g) if g else 0 for g in d.groups())
        parts = [_count(years, "שנה", "שנתיים", "שנים") if years else "",
                 _count(months, "חודש", "חודשיים", "חודשים") if months else ""]
        return re.sub(r" ו(\d)", r" ו־\1", " ו".join(p for p in parts if p))
    # Several notes or sentences run together: one at a time, so a pattern never spans two.
    if len(pieces := text.split(" · ")) > 1:
        return " · ".join(tr(p, lang) for p in pieces)
    if len(pieces := re.split(r"(?<=\.) (?=[A-Z0-9₪\u2066])", text)) > 1:
        return " ".join(tr(p, lang) for p in pieces)
    for pattern, hebrew in PATTERNS:
        if m := pattern.fullmatch(text):
            # Names people typed (funds, goals, sources) stay exactly as typed; the app's own words are translated.
            parts = {k: v if k in TYPED else tr(v, lang) for k, v in m.groupdict().items()}
            if "names" in parts:
                parts["names"] = parts["names"].replace(" and ", " ו־")
            return hebrew.format(**parts)
    return _dates(text)


def lang_of(user) -> str:
    return (user or {}).get("language") or "en"


def t(text: str, lang: str, **values) -> str:
    text = HE.get(text, text) if lang == "he" else text
    return text.format(**values) if values else text


@pass_context
def gettext(ctx, text: str, **values) -> str:
    """`{{ _("Signed in as {name}", name=user.name) }}` in a template: the signed-in person's language.
    The text and each value are escaped, except a value that is already markup, such as a link."""
    lang = lang_of(ctx.get("user"))
    text = Markup.escape(HE.get(text, text) if lang == "he" else text)
    return text.format(**values) if values else text


@pass_context
def tr_filter(ctx, text) -> str:
    return tr(text, lang_of(ctx.get("user")))


@pass_context
def and_list(ctx, names) -> str:
    """['A', 'B', 'C'] -> 'A, B and C', or 'A, B ו־C' in Hebrew."""
    names = list(names)
    last = " ו־" if lang_of(ctx.get("user")) == "he" else " and "
    return last.join([", ".join(names[:-1]), names[-1]]) if len(names) > 1 else "".join(names)


def translated(fn):
    """A date or duration filter whose English result is translated for the signed-in person."""
    @pass_context
    def wrapped(ctx, value, *args, **kwargs):
        return tr(fn(value, *args, **kwargs), lang_of(ctx.get("user")))
    return wrapped


@pass_context
def tr_points(ctx, points):
    """A chart's points with their dates and series names translated, for the reading under it."""
    lang = lang_of(ctx.get("user"))
    return [{**p, "label": tr(p["label"], lang), "values": [{**v, "name": tr(v["name"], lang)} for v in p["values"]]}
            for p in points]
