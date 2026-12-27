"""Lays out a practice set's planner as it stood on a day, from the answer key alone, the way its owner keeps it in
Sheets: a calendar tab for each year, then a tab for each trip, a wishlist and goals (docs/practice-test.md, Set A).

The same layout serves twice. Written into the demo account's Sheets, it is the planner Fleur reads through Fly. Laid
out on a past day, it is the planner in a cut copy: an entry typed later is left out, and so is a cost typed in later.

Each tab comes out as the text typed into its cells (formulas included), the merged ranges in the layout read's form,
the cells that are crossed out, and where each planner entry sits. Where an entry sits names it by its ID in the key,
so it is an answer: `copy_at()` leaves it out, and is what goes into `planner.json` and a cut copy. `shown()` works out
what Sheets would show for the formulas used here, so a cut copy reads the same as the real sheet.
"""

import calendar
import re
from datetime import date, timedelta

from .engine import PLANNER_END, START

DAYS = ("SUN", "MON", "TUE", "WED", "THU", "FRI", "SAT")
EVENT_ROWS = 2  # rows for entries under each week's day numbers
_NUMBER = re.compile(r"^₱?(\d{1,3}(,\d{3})+|\d+)(\.\d+)?$")  # what Sheets takes as a number when it is typed
# a short month name and a year, which Sheets in the Philippine locale takes as a date and shows as "May 2026"
_MONTH_YEAR = re.compile(r"^(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec) (\d{4})$", re.IGNORECASE)


def cell(row: int, col: int) -> str:
    """A1-style name, counted from 0."""
    letters, col = "", col + 1
    while col:
        col, rest = divmod(col - 1, 26)
        letters = chr(65 + rest) + letters
    return f"{letters}{row + 1}"


def _day(text: str) -> date:
    return date.fromisoformat(text[:10])


def copy_at(rows: list[dict], when: date) -> dict[str, dict]:
    """The planner as she may see it: every tab as it stood at the end of `when`, with no answers in it. For a cut copy,
    `when` is the day before the cutoff, because she sees only what existed before it."""
    return {
        name: {k: tab[k] for k in ("values", "merges", "struck")}
        for name, tab in planner_at(rows, when).items()
    }


def planner_at(rows: list[dict], when: date) -> dict[str, dict]:
    """Every tab of the planner as it stood at the end of `when`, with where each entry sits (`places`, an answer).
    Only plain code that scores her reads `places`; anything she sees comes from `copy_at()`."""
    plans = [r for r in rows if r["kind"] == "plan" and _day(r["added"]) <= when]
    tabs: dict[str, dict] = {}
    for tab in sorted({p["tab"] for p in plans}):
        tabs[tab] = _calendar(tab, [p for p in plans if p["tab"] == tab], when)
    for t in rows:
        if t["kind"] == "table" and _day(t["added"]) <= when:
            tabs[t["tab"]] = _table(t, when)
    return tabs


def _months(year: int) -> list[tuple[int, int]]:
    """The months of a calendar tab: its year, from the month the planner starts to the month it ends."""
    return [(year, m) for m in range(1, 13) if START.replace(day=1) <= date(year, m, 1) <= PLANNER_END]


def _calendar(tab: str, plans: list[dict], when: date) -> dict:
    values: list[list[str]] = []
    merges: list[dict] = []
    struck: list[list[int]] = []
    places: dict[str, list[list[str]]] = {}
    for y, m in _months(int(tab)):
        if values:
            values.append([""] * 7)
        merges.append(_range(len(values), 0, 7))
        values.append([f"{calendar.month_name[m].upper()} {y}"] + [""] * 6)
        values.append(list(DAYS))
        first = date(y, m, 1)
        sunday = first - timedelta(days=(first.weekday() + 1) % 7)
        while sunday.month == m or sunday < first:
            week = [sunday + timedelta(days=i) for i in range(7)]
            values.append([str(d.day) if d.month == m else "" for d in week])
            grid = [[""] * 7 for _ in range(EVENT_ROWS)]
            whole = [
                [False] * 7 for _ in range(EVENT_ROWS)
            ]  # a cell under a merge, or crossed out, takes nothing more
            for p, start, end, text in _segments(plans, week, m):
                c0, c1 = week.index(start), week.index(end)
                span, alone = range(c0, c1 + 1), c1 > c0 or _crossed(p, when)
                row = next(
                    (r for r in range(EVENT_ROWS)
                     if not any(whole[r][c] for c in span) and not (alone and any(grid[r][c] for c in span))),
                    None,
                )  # fmt: skip
                if row is None:
                    raise ValueError(f"no room in the week of {sunday} for {p['id']}")
                r = len(values) + row
                grid[row][c0] = f"{grid[row][c0]}\n{text}" if grid[row][c0] else text
                for c in span:
                    whole[row][c] = whole[row][c] or alone
                if c1 > c0:
                    merges.append(_range(r, c0, c1 + 1))
                if _crossed(p, when):
                    struck.append([r, c0])
                places.setdefault(p["id"], []).append([cell(r, c0), start.isoformat(), end.isoformat()])
            values.extend(grid)
            sunday += timedelta(days=7)
            if sunday.month != m:
                break
    return {"values": values, "merges": merges, "struck": struck, "places": places}


def _crossed(p: dict, when: date) -> bool:
    """Crossed out by then. Such an entry gets a cell of its own, because Sheets crosses out a whole cell."""
    return bool(p["crossed_out"] and _day(p["crossed_out"]) <= when)


def _segments(plans: list[dict], week: list[date], month: int):
    """The entries that fall in this week of this month: an entry over several days is split at the week's end and
    the month's end, and each part after the first says "(cont.)"."""
    for p in sorted(plans, key=lambda p: (p["start"], p["id"])):
        start, end = _day(p["start"]), _day(p["end"])
        days = [d for d in week if d.month == month and start <= d <= end]
        if not days:
            continue
        first = days[0] == start
        title = p["typed"] if first else re.sub(r"\s*\[[^\]]*\]", "", p["typed"]).strip() + " (cont.)"
        yield p, days[0], days[-1], title


def _range(row: int, c0: int, c1: int) -> dict:
    return {"startRowIndex": row, "endRowIndex": row + 1, "startColumnIndex": c0, "endColumnIndex": c1}


def _table(t: dict, when: date) -> dict:
    values = [[line] + [""] * (len(t["heading"]) - 1) for line in t["top"]]
    if t["top"]:
        values.append([""] * len(t["heading"]))
    values.append(list(t["heading"]))
    first = len(values)
    for spec in t["rows"]:
        if _day(spec["added"]) > when:
            continue
        cells = list(spec["cells"])
        for col, day, text in sorted(spec["later"], key=lambda x: x[1]):
            if _day(day) <= when:
                cells[col] = text
        for col, formula in t["per_row"].items():
            cells[int(col)] = formula.format(r=len(values) + 1)
        values.append(cells)
    if t["total"]:
        last = len(values)
        values.append([""] * len(t["heading"]))
        total = ["Total"] + [""] * (len(t["heading"]) - 1)
        for col in t["total"]:
            letter = cell(0, col)[:-1]
            total[col] = f"=SUM({letter}{first + 1}:{letter}{last})"
        values.append(total)
    return {"values": values, "merges": [], "struck": [], "places": {}}


def number(text: str) -> float | None:
    """The number Sheets makes of what was typed, or None when it stays text."""
    if text in ("", None) or not _NUMBER.match(text):
        return None
    return float(text.lstrip("₱").replace(",", ""))


def shown(values: list[list[str]]) -> list[list[str]]:
    """What Sheets shows, as the demo account's sheet showed it when read back on Dec 27:

    - a SUM adds the cells it takes as numbers, and has thousands marks only when the first cell of its range was typed
      with them (it takes that cell's format);
    - a division of a number by text is #VALUE!;
    - a short month name and a year ("MAY 2026") becomes a date, shown as "May 2026". The longer names stay text.

    Those are the only formulas the layout writes. Empty cells at a row's end are left off, as the values read does.
    """
    out = []
    for row in values:
        shown_row = []
        for text in row:
            m = re.fullmatch(r"=SUM\(([A-Z])(\d+):([A-Z])(\d+)\)", text)
            d = re.fullmatch(r"=([A-Z])(\d+)/([A-Z])(\d+)", text)
            month = _MONTH_YEAR.match(text)
            if m:
                col, first = ord(m[1]) - 65, int(m[2]) - 1
                found = [number(values[r][col]) for r in range(first, int(m[4]))]
                total = sum(n for n in found if n is not None)
                marks = "," if number(values[first][col]) is not None and "," in values[first][col] else ""
                text = f"{total:{marks}.0f}" if total == int(total) else f"{total:{marks}.2f}"
            elif d:
                a, b = (
                    number(values[int(d[2]) - 1][ord(d[1]) - 65]),
                    number(values[int(d[4]) - 1][ord(d[3]) - 65]),
                )
                text = "#VALUE!" if a is None or b is None else ("#DIV/0!" if b == 0 else f"{a / b:.10g}")
            elif month:
                text = f"{month[1].title()} {month[2]}"
            shown_row.append(text)
        while shown_row and shown_row[-1] == "":
            shown_row.pop()
        out.append(shown_row)
    return out
