"""Server-drawn SVG charts: plain coordinates for the templates, so the strict CSP
holds. Pages work without JavaScript; static/chart.js only adds reading a value off
a line by tapping or hovering."""
import math
from datetime import date, datetime

from . import logic

GAP_DAYS = 40  # a longer stretch without data is drawn dashed, not as a solid trend
PIE_COLORS = 8  # categorical palette slots in style.css (--series-1..8)
UNTAGGED = "Untagged"


def _position(label: str) -> tuple[str, float]:
    """('date', day number) for '2026-10-18' or '2026-10', ('year', n) for '12',
    ('index', 0) for anything else."""
    for fmt in ("%Y-%m-%d", "%Y-%m"):
        try:
            return "date", float(datetime.strptime(label, fmt).toordinal())
        except ValueError:
            pass
    return ("year", float(label)) if label.isdigit() else ("index", 0.0)


def _nice_step(lo: float, hi: float, most: int = 4) -> float:
    """The finest round step that draws the lo-hi scale with at most `most` ticks."""
    magnitude = 10 ** math.floor(math.log10((hi - lo) / most))
    return next(step for m in (1, 2, 2.5, 5, 10, 20, 25) for step in (m * magnitude,)
                if math.ceil(hi / step) - math.floor(lo / step) < most)


def short_money(agorot: float, step: float = 0) -> str:
    """₪742K, ₪2.5M - with just enough decimals to tell neighbouring ticks apart."""
    shekels, step = agorot / 100, step / 100
    for size, suffix in ((1_000_000, "M"), (1_000, "K")):
        if abs(shekels) >= size:
            decimals = next((n for n in range(4) if abs(step / size * 10 ** n - round(step / size * 10 ** n)) < 1e-6), 3)
            text = f"{abs(shekels) / size:,.{decimals}f}"
            return f"{'−' if shekels < 0 else ''}₪{text}{suffix}"
    decimals = 0 if not step % 1 else 2  # a fund's unit price moves in agorot
    return f"{'−' if shekels < 0 else ''}₪{abs(shekels):,.{decimals}f}"


def _point_label(kind: str, label: str) -> str:
    if kind == "date":
        return logic.fmt_date_label(label)
    if kind == "year":
        return "Today" if label == "0" else f"In {label} year{'s' if label != '1' else ''}"
    return label


def band_chart(scenarios: dict[str, list[tuple[str, int]]], width: int = 640, height: int = 280,
               marks: tuple[str, ...] = ()) -> dict | None:
    """Lines over time, all sharing the same x-labels. One series is a plain trend, two
    a comparison, and three (low/mid/high) a shaded range with the middle one on top,
    so a projection doesn't look like one precise line. Points sit at their real dates.
    `marks` are days (a fund's buys) ringed on the first line, at the last point by then.
    None when there is nothing to draw: under two points, or every value is zero."""
    names = list(scenarios)
    series = scenarios[names[0]]
    all_values = [v for s in scenarios.values() for _, v in s]
    if len(series) < 2 or not any(all_values):
        return None
    labels = [label for label, _ in series]
    positions = [_position(label) for label in labels]
    kind = positions[0][0] if len({k for k, _ in positions}) == 1 else "index"
    xs = [p for _, p in positions] if kind != "index" else [float(i) for i in range(len(labels))]
    if xs[0] == xs[-1]:  # the first day with data: one value drawn as a flat line
        kind, xs = "index", [float(i) for i in range(len(labels))]

    lo, hi = min(all_values), max(all_values)
    if lo == hi:
        pad = abs(hi) / 10 or 1
        lo, hi = lo - pad, hi + pad
    if 0 <= lo < hi / 2:  # close enough to zero to show the whole height honestly
        lo = 0
    step = _nice_step(lo, hi)
    lo, hi = math.floor(lo / step) * step, math.ceil(hi / step) * step
    pad_l, pad_r, pad_t, pad_b = 100, 10, 18, 40  # room for the ₪ scale on the left, dates below

    def x_at(pos):
        return round(pad_l + (pos - xs[0]) / (xs[-1] - xs[0]) * (width - pad_l - pad_r), 1)

    def y_at(v):
        return round(pad_t + (1 - (v - lo) / (hi - lo)) * (height - pad_t - pad_b), 1)

    def join(points):
        return " ".join(f"{x},{y}" for x, y in points)

    coords = {n: [(x_at(p), y_at(v)) for p, (_, v) in zip(xs, scenarios[n])] for n in names}
    # Solid runs with data, and the dashed joins across long gaps between them.
    breaks = [i for i in range(1, len(xs)) if kind == "date" and xs[i] - xs[i - 1] > GAP_DAYS]
    starts, ends = [0] + breaks, breaks + [len(xs)]
    drawn = [{
        "name": n, "color": i,
        "runs": [join(coords[n][a:b]) for a, b in zip(starts, ends) if b - a > 1],
        "gaps": [join(coords[n][b - 1:b + 1]) for b in breaks],
        "dots": coords[n] if len(xs) <= 12 and kind == "date" else coords[n][-1:],
    } for i, n in enumerate(names)]
    band = join(coords[names[0]]) + " " + join(reversed(coords[names[2]])) if len(names) == 3 else None

    def mark_at(day):
        before = [i for i, label in enumerate(labels) if label <= day]
        return coords[names[0]][before[-1]] if before else None

    # A range's lines are named where they end, highest first, at least a line of text apart.
    ends = []
    if band:
        for i in (2, 1, 0):
            (_, y), value = coords[names[i]][-1], scenarios[names[i]][-1][1]
            y += 20 if i == 0 else -8
            ends.append({"name": names[i], "mid": i == 1, "y": max(y, ends[-1]["y"] + 30) if ends else y,
                         "amount": logic.LTR + short_money(value, 10 ** (math.floor(math.log10(max(abs(value), 1))) - 2)) + logic.END})
    ticks = [lo + step * i for i in range(round((hi - lo) / step) + 1)]
    x_ticks = []
    if kind == "date":
        long_span = xs[-1] - xs[0] > 300

        def text(pos):
            d = date.fromordinal(round(pos))
            return d.strftime("%b %Y") if long_span else f"{d.day} {d.strftime('%b')}"
        x_ticks = [(x_at(xs[0]), text(xs[0]), "start")]
        if xs[-1] - xs[0] >= 14:
            middle = (xs[0] + xs[-1]) / 2
            x_ticks.append((x_at(middle), text(middle), "middle"))
        x_ticks.append((x_at(xs[-1]), "Today" if labels[-1] == date.today().isoformat() else text(xs[-1]), "end"))
    elif kind == "year":
        x_ticks = [(x_at(xs[0]), _point_label(kind, labels[0]), "start"),
                   (x_at(xs[-1]), _point_label(kind, labels[-1]), "end")]
    elif labels[0] == labels[-1]:
        x_ticks = [(x_at(xs[0]), "Today", "start")]

    return {
        "width": width, "height": height, "left": pad_l, "right": width - pad_r, "top": pad_t, "baseline": height - pad_b,
        "series": drawn, "lines": {n: join(c) for n, c in coords.items()},
        "band": band, "ends": ends, "mid": names[len(names) // 2],
        # A soft fill under a single line; not across a gap, where there is no data to fill.
        "area": f"{pad_l},{height - pad_b} {join(coords[names[0]])} {width - pad_r},{height - pad_b}"
                if len(names) == 1 and not breaks else None,
        "y_ticks": [{"y": y_at(t), "label": short_money(t, step)} for t in ticks],
        "x_ticks": [{"x": x, "label": t, "anchor": a} for x, t, a in x_ticks],
        "has_gap": bool(breaks),
        "marks": [m for m in map(mark_at, marks) if m],
        "first_label": labels[0], "last_label": labels[-1],
        "points": [{
            "x": x_at(p), "label": _point_label(kind, labels[i]),
            "values": [{"name": n, "y": coords[n][i][1], "text": logic.fmt_money(scenarios[n][i][1])} for n in names],
        } for i, p in enumerate(xs)],
    }


def year_bars(year: int, by_month: dict[str, int], width: int = 640, height: int = 220) -> dict | None:
    """Savings for each of the year's twelve months, empty ones included, so one busy
    month doesn't look like the whole year."""
    values = [by_month.get(f"{year}-{m:02d}", 0) for m in range(1, 13)]
    hi = max(values)
    if hi <= 0:
        return None
    pad_x, pad_t, pad_b, gap = 8, 34, 36, 10
    bar_w = (width - 2 * pad_x - gap * 11) / 12
    baseline = height - pad_b
    bars = []
    for i, v in enumerate(values):
        h = max(v, 0) / hi * (baseline - pad_t)
        x = pad_x + i * (bar_w + gap)
        bars.append({"x": round(x, 1), "y": round(baseline - h, 1), "w": round(bar_w, 1), "h": round(h, 1),
                     "center": round(x + bar_w / 2, 1), "letter": "JFMAMJJASOND"[i], "value": v,
                     "label": logic.fmt_month_label(f"{year}-{i + 1:02d}")})
    best = values.index(hi)
    return {"width": width, "height": height, "baseline": baseline, "bars": bars,
            "best": {**bars[best], "text": logic.fmt_money(hi),
                     "anchor": "start" if best == 0 else "end" if best == 11 else "middle",
                     "at": bars[best]["x"] if best == 0 else round(bars[best]["x"] + bar_w, 1) if best == 11
                     else bars[best]["center"]}}


def stacked_bar(values: list[int]) -> list[tuple[int, float]] | None:
    """(part number, width out of 100) for one bar, None when there is nothing to show.
    Each piece runs from the start of the bar to where its part ends, longest first, so
    every shorter piece is drawn on top and its rounded end covers the start of the next."""
    total = sum(max(v, 0) for v in values)
    if not total:
        return None
    out, end = [], 0
    for i, v in enumerate(values):
        if v > 0:
            end += v
            out.append((i, round(end * 100 / total, 2)))
    return out[::-1]


def percents(values: list[int]) -> list[int]:
    """Whole percentages that add to exactly 100: the biggest remainders get the spare points."""
    parts = [max(v, 0) for v in values]
    total = sum(parts)
    if not total:
        return [0] * len(parts)
    out = [v * 100 // total for v in parts]
    for i in sorted(range(len(parts)), key=lambda i: -(parts[i] * 100 % total))[:100 - sum(out)]:
        out[i] += 1
    return out


def pie_chart(items: list[tuple[str, str, int]], size: int = 160) -> dict | None:
    """Coordinates for a pie, largest slice first. `items` is (label, ticker, value).
    Beyond PIE_COLORS slices the smallest fold into "Other" (never a generated hue, per
    the categorical-color rule). Untagged money comes last in a neutral gray: it's
    missing information, not a category."""
    items = sorted((i for i in items if i[2] > 0), key=lambda i: (i[0] == UNTAGGED, i[0] == "Other", -i[2]))
    if not items:
        return None
    if len(items) > PIE_COLORS:
        untagged = [i for i in items if i[0] == UNTAGGED]
        named = [i for i in items if i[0] not in (UNTAGGED, "Other")]
        keep = PIE_COLORS - 1 - len(untagged)
        rest = sum(v for _, _, v in items) - sum(v for _, _, v in named[:keep] + untagged)
        items = named[:keep] + [("Other", "", rest)] + untagged
    total = sum(v for _, _, v in items)
    r = size / 2
    cx = cy = size / 2
    slices, angle = [], -90.0
    for i, (label, ticker, value) in enumerate(items):
        frac = value / total
        sweep = frac * 360
        if frac >= 0.9999:  # one slice fills the whole circle; a 360° arc degenerates, so draw it in two halves
            path = (f"M {cx},{cy - r:.2f} A {r:.2f},{r:.2f} 0 1,1 {cx - 0.01:.2f},{cy - r:.2f} "
                    f"A {r:.2f},{r:.2f} 0 1,1 {cx:.2f},{cy - r:.2f} Z")
        else:
            start, end = math.radians(angle), math.radians(angle + sweep)
            x1, y1 = cx + r * math.cos(start), cy + r * math.sin(start)
            x2, y2 = cx + r * math.cos(end), cy + r * math.sin(end)
            large_arc = 1 if sweep > 180 else 0
            path = f"M {cx},{cy} L {x1:.2f},{y1:.2f} A {r:.2f},{r:.2f} 0 {large_arc},1 {x2:.2f},{y2:.2f} Z"
        slices.append({"label": label, "ticker": ticker, "value": value, "pct": round(frac * 100, 1),
                       "path": path, "color": "none" if label == UNTAGGED else i % PIE_COLORS})
        angle += sweep
    return {"size": size, "slices": slices, "total": total}


def treemap(values: list[int], width: float, height: float) -> list[tuple[float, float, float, float]]:
    """(x, y, w, h) for each value, largest first, squarified so tiles stay close to square.
    Values must be positive and sorted largest first."""
    total = sum(values)
    areas = [v * width * height / total for v in values]
    out, x, y, w, h, row = [], 0.0, 0.0, float(width), float(height), []

    def worst(r, side):
        s = sum(r)
        return max(side * side * max(r) / (s * s), s * s / (side * side * min(r)))

    def lay(r):
        nonlocal x, y, w, h
        s = sum(r)
        if w >= h:
            cw, cy = s / h, y
            for a in r:
                out.append((x, cy, cw, a / cw))
                cy += a / cw
            x, w = x + cw, w - cw
        else:
            rh, cx = s / w, x
            for a in r:
                out.append((cx, y, a / rh, rh))
                cx += a / rh
            y, h = y + rh, h - rh

    for a in areas:
        if row and worst(row + [a], min(w, h)) > worst(row, min(w, h)):
            lay(row)
            row = []
        row.append(a)
    if row:
        lay(row)
    return [tuple(round(n, 1) for n in r) for r in out]


def sparkline(prices: list[float], width: int = 56, height: int = 14) -> str | None:
    """Polyline points for a small price line, None under two prices."""
    if len(prices) < 2:
        return None
    lo, hi = min(prices), max(prices)
    span = (hi - lo) or 1
    return " ".join(f"{i * width / (len(prices) - 1):.1f},{height - 1 - (p - lo) / span * (height - 2):.1f}"
                    for i, p in enumerate(prices))


def tile_label(text: str, w: float, h: float) -> tuple[int, list[str]] | None:
    """The font size and lines (wrapped at spaces) that fit a w×h tile, or None: a word is
    never cut short. Width is estimated at 0.55 em a character, enough for Latin and Hebrew."""
    for size in (13, 12):
        per_line = int((w - 10) / (size * 0.55))
        lines: list[str] = []
        for word in text.split():
            if len(word) > per_line:
                lines = []
                break
            if lines and len(lines[-1]) + 1 + len(word) <= per_line:
                lines[-1] += " " + word
            else:
                lines.append(word)
        below = size + 3 if len(lines) > 1 else 0  # a wrapped name also needs room for the change under it
        if lines and len(lines) * (size + 3) + below + 9 <= h:
            return size, lines
    return None
