"""Goal planner and the priority rules that suggest how to split a month's savings.

Rules, in order (defaults agreed in the plan):
  1. Emergency fund: top up to the minimum months of living expenses.
  2. Short-term savings: what each dated goal needs this month to be reached on time.
  3. Long-term savings: everything left.
The suggestion is only offered; long-term savings stays the default until you apply it.
"""
import math
from dataclasses import dataclass
from datetime import date

from . import estimates, logic, projection
from .db import BUCKETS

RECENT_MONTHS = 3


@dataclass
class GoalPlan:
    goal: dict
    funded: int
    months_left: int | None
    monthly_needed: int
    status: str  # reached | on_track | behind | past_due | unreachable | no_date | starting | no_amount
    suggest_date: str | None = None  # unreachable only: earliest month the current pace gets there
    suggest_amount: int | None = None  # unreachable only: what the current pace reaches by the date

    short: int = 0  # behind only: how much more a month it needs

    @property
    def remaining(self) -> int:
        return max(0, self.goal["target_amount"] - self.funded)

    @property
    def percent(self) -> int:
        t = self.goal["target_amount"]
        return min(100, round(self.funded * 100 / t)) if t else 0


@dataclass
class Suggestion:
    bucket: str
    amount: int
    reason: str


def months_between(start: date, end: date) -> int:
    """Whole months from start until end, counting the current month; at least 1."""
    months = (end.year - start.year) * 12 + (end.month - start.month)
    if end.day >= start.day:
        months += 1
    return max(1, months)


def recent_monthly(conn, bucket: str, n: int = RECENT_MONTHS) -> int:
    """Average amount put into a bucket, less what was taken out, over the last n approved months.
    Never below zero: goals and projections read it as a saving pace."""
    rows = conn.execute(
        """SELECT COALESCE(a.amount, 0)
                  - COALESCE((SELECT SUM(w.amount) FROM withdrawals w WHERE w.session_id = s.id AND w.bucket = a_b.bucket), 0) amount
           FROM sessions s CROSS JOIN (SELECT ? AS bucket) a_b
           LEFT JOIN allocations a ON a.session_id = s.id AND a.bucket = a_b.bucket
           WHERE s.status = 'approved' ORDER BY s.month DESC LIMIT ?""",
        (bucket, n),
    ).fetchall()
    return max(0, round(sum(r["amount"] for r in rows) / len(rows))) if rows else 0


def _due(target_date: str | None) -> date | None:
    """A goal's date. One saved before dates were checked may not be a real date; it counts as
    no date, so the Goals page still opens and it can be corrected there."""
    try:
        return date.fromisoformat(target_date) if target_date else None
    except ValueError:
        return None


def goal_plans(conn, today: date | None = None) -> list[GoalPlan]:
    """Each bucket's balance is credited to its goals earliest-date first; goals whose date has
    passed come last, so a stale one never drains a current one."""
    today = today or date.today()
    balances = {bucket: value for bucket, (value, _) in estimates.bucket_totals(conn).items()}  # today's values
    goals = conn.execute(
        "SELECT * FROM goals WHERE active = 1 ORDER BY bucket, target_date IS NULL, target_date, id"
    ).fetchall()
    goals.sort(key=lambda g: (g["bucket"], (_due(g["target_date"]) or today) < today))  # stable
    left = dict(balances)
    plans = []
    for g in goals:
        funded = min(g["target_amount"], left.get(g["bucket"], 0))
        left[g["bucket"]] = left.get(g["bucket"], 0) - funded
        remaining = g["target_amount"] - funded
        due = _due(g["target_date"])
        if due:
            months = months_between(today, due)
            needed = required_monthly(remaining, months, funded, projection.bucket_annual_yield(conn, g["bucket"]))
        else:
            months, needed = None, 0
        plans.append(GoalPlan(dict(g), funded, months, needed, ""))
    # Within a bucket (earliest date first) each goal takes its share of the recent pace.
    has_history = conn.execute("SELECT 1 FROM sessions WHERE status = 'approved' LIMIT 1").fetchone()
    total_pace = sum(recent_monthly(conn, b) for b in BUCKETS)
    full_pace: dict[str, int] = {}
    pace_left: dict[str, int] = {}
    for p in plans:
        bucket = p.goal["bucket"]
        if bucket not in full_pace:
            full_pace[bucket] = pace_left[bucket] = recent_monthly(conn, bucket)
        pace = pace_left[bucket]
        due = _due(p.goal["target_date"])
        if not p.goal["target_amount"]:
            p.status = "no_amount"  # picked during setup, amount still to come
        elif p.remaining == 0:
            p.status = "reached"
        elif p.months_left is None:
            p.status = "no_date"
        elif due < today:
            p.status = "past_due"
        elif not has_history:
            p.status = "starting"  # no approved month yet, so no pace to judge
        elif p.monthly_needed > max(3 * full_pace[bucket], total_pace):
            p.status = "unreachable"
            _suggest(conn, p, full_pace[bucket], today)
        else:
            p.status = "on_track" if pace >= p.monthly_needed else "behind"
            p.short = max(0, p.monthly_needed - pace)
            pace_left[bucket] = max(0, pace - p.monthly_needed)
    return plans


def _suggest(conn, p: GoalPlan, pace: int, today: date) -> None:
    """Fill an unreachable goal's two ways out: a later date, or a smaller amount."""
    y = projection.bucket_annual_yield(conn, p.goal["bucket"])
    n = projected_months(p.remaining, pace, p.funded, y)
    if n is not None and n <= 1200:  # beyond 100 years a date means nothing
        k = today.year * 12 + today.month - 1 + n
        p.suggest_date = f"{k // 12:04d}-{k % 12 + 1:02d}-01"
    r = (1 + y) ** (1 / 12) - 1 if y and y > 0 else 0
    grow = (1 + r) ** p.months_left
    p.suggest_amount = round(p.funded * grow + (pace * (grow - 1) / r if r > 1e-9 else pace * p.months_left))


def suggest_split(conn, savings: int, today: date | None = None) -> list[Suggestion]:
    left = savings
    out: list[Suggestion] = []

    def take(bucket, wanted, reason):
        nonlocal left
        amount = min(left, max(0, wanted))
        if amount:
            out.append(Suggestion(bucket, amount, reason))
            left -= amount

    emergency = next(s for s in logic.bucket_summaries(conn) if s.key == "emergency")
    status = logic.emergency_status(conn, emergency.balance)
    if status["shortfall"]:
        take("emergency", status["shortfall"],
             f"Brings the emergency fund toward {status['min']:g} months of living expenses.")

    short = [p for p in goal_plans(conn, today) if p.goal["bucket"] == "short_term" and p.monthly_needed and p.status != "past_due"]
    if short:
        names = ", ".join(p.goal["name"] for p in short)
        take("short_term", sum(p.monthly_needed for p in short), f"Keeps on schedule: {names}.")

    # Keren Hishtalmut and pension are funded automatically (payroll), never from this split.
    take("long_term", left, "Everything left goes to long-term savings.")
    return out


def projected_months(remaining: int, pace: int, funded: int = 0, annual_yield: float | None = None) -> int | None:
    """Months to close a goal's remaining amount, adding `pace` in new money each
    month. When `annual_yield` is known, the already-funded balance (and each
    month's new money) compounds at that rate; otherwise this is a flat division.
    None means there's no positive pace (and no growth) to project from."""
    if remaining <= 0:
        return 0
    target = funded + remaining
    if annual_yield and annual_yield > 0:
        r = (1 + annual_yield) ** (1 / 12) - 1
        denom, numer = funded * r + pace, target * r + pace
        if r > 1e-9 and denom > 0 and numer > 0:
            x = numer / denom
            if x > 1:
                return max(1, math.ceil(math.log(x) / math.log(1 + r)))
    if pace <= 0:
        return None
    return -(-remaining // pace)  # round up


def required_monthly(remaining: int, months: int, funded: int = 0, annual_yield: float | None = None) -> int:
    """Monthly deposit needed to close `remaining` within `months`, given `funded`
    already sitting in the goal. With a known annual_yield, both the already-
    funded balance and each month's new money compound at that rate (the exact
    inverse of future_value, solved for the payment); otherwise a flat division,
    identical to this app's behavior before compounding-aware goals existed."""
    if months <= 0:
        return max(0, remaining)
    if annual_yield and annual_yield > 0:
        r = (1 + annual_yield) ** (1 / 12) - 1
        target = remaining + funded
        grown = funded * (1 + r) ** months
        denom = (1 + r) ** months - 1
        if denom > 0:
            return max(0, round((target - grown) * r / denom))
    return max(0, -(-remaining // months))  # round up


def as_allocation(suggestions: list[Suggestion]) -> dict[str, int]:
    alloc = {b: 0 for b in BUCKETS}
    for s in suggestions:
        alloc[s.bucket] += s.amount
    return alloc


# ---- early retirement, by the rule of 300 ---------------------------------------------

RULE_OF_300 = 300        # 300 months of income: the same as taking out 4% a year
FIRE_REAL_RETURN = 0.04  # after inflation, so everything stays in today's shekels
FIRE_NAMES = ("fire", "early", "retire", "financial independence", "פרישה", "עצמאות")


def fire_goal(conn):
    """The long-term goal that stands for early retirement: the one named so, else None."""
    rows = conn.execute("SELECT * FROM goals WHERE active = 1 AND bucket = 'long_term' ORDER BY id").fetchall()
    # Plain "Retirement", one of the setup wizard's goals, is the ordinary kind.
    return next((g for g in rows if g["name"].strip().lower() != "retirement"
                 and any(w in g["name"].lower() for w in FIRE_NAMES)), None)


def fire_plan(conn, income: int) -> dict:
    """What it takes to live on `income` agorot a month, and how far the long-term savings
    and the IRA are from it at the present saving pace."""
    needed = income * RULE_OF_300
    saved = estimates.bucket_totals(conn).get("long_term", (0, False))[0]
    pace = recent_monthly(conn, "long_term")
    return {
        "income": income, "needed": needed, "saved": saved, "remaining": max(0, needed - saved),
        "percent": min(100, saved * 100 / needed) if needed else 0,
        "income_now": round(saved / RULE_OF_300), "pace": pace,
        "months": projected_months(needed - saved, pace, saved, FIRE_REAL_RETURN),
    }
