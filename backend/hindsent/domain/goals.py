"""Money goals and their progress, worked out by plain code from the sheets (build plan, Phase 3, task 1).

A goal is a row of a planner table with a target, what is saved so far and a date to reach it by, as on set A's
`Goals` tab: "Goal", "Target", "Saved", "By when", "Progress". The planner reader has already read the row
(`planner.py`); this file turns it into a goal and works out its numbers. The sheet's own Progress cell is never used: it
is checked against our own count instead, so a broken formula such as #VALUE! hides nothing.

How each number is worked out:

- **Progress** is saved ÷ target, shown as a whole percent rounded down, so a goal is never shown as 100% before it is
  reached.
- **Left** is the target less what is saved, and never below 0.
- **Months left** are the whole months after this one, up to and including the month it is due. This month counts as
  gone, because the sheet doesn't say whether this month's saving is in the Saved cell yet, so what a goal needs a month
  is never understated. A month and a year ("Dec 2026") means the end of that month.
- **A month** is what is left ÷ the months left, rounded up to the centavo. With no months left, it is all that is left.
- **The line that feeds it** is the one budget line tagged Savings whose whole name is in the goal's name ("Emergency
  fund" in "Emergency fund (6 months)"). When none matches, or more than one, no line feeds it, and the owner can say
  which. **Short a month** is what it needs a month less what that line puts in, and never below 0.

Amounts are pesos as `Decimal`, never floats. A goal whose target, saved amount or date can't be read is left out, with
a problem saying which, never guessed.
"""

import calendar
import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_CEILING, ROUND_FLOOR, Decimal, InvalidOperation

from .budget import Line, words
from .planner import Planner, Problem, Row, cell_name

SAVINGS_TAG = "savings"
CENTAVO = Decimal("0.01")
MAX_GOALS = 50  # a planner with more goals than this is read by no one: the reader stops and says so

# the headings of a goal table, as words (budget.words)
TARGET = {("target",)}  # the planner reader reads these two as amounts
SAVED = {("saved",)}
DUE = {("by", "when"), ("by",), ("due",), ("deadline",), ("target", "date"), ("due", "date")}
PROGRESS = {("progress",), ("percent",)}

KINDS = {
    "too_many": "The planner has more goals than the reader takes, so none were read",
    "no_target": "A goal's target isn't a single amount",
    "no_saved": "What a goal has saved isn't a single amount",
    "no_due": "A goal's date can't be read as a day or a month and a year",
    "progress_differs": "The sheet's progress for a goal doesn't match what is saved over its target",
    "lines_match": "More than one Savings line could feed a goal, so none was chosen",
    "cannot_count": "A goal's numbers couldn't be worked out exactly, so it was left out",
}

_MONTHS = {name.lower(): n for n, name in enumerate(calendar.month_name) if name}
_MONTHS |= {name[:3].lower(): n for name, n in list(_MONTHS.items())} | {"sept": 9}
_MONTH = "|".join(sorted(_MONTHS, key=len, reverse=True))
_MONTH_YEAR = re.compile(rf"^(?P<month>{_MONTH})\.?,?\s+(?P<year>20\d\d)$", re.IGNORECASE)
_MONTH_DAY_YEAR = re.compile(
    rf"^(?P<month>{_MONTH})\.?\s+(?P<day>\d{{1,2}}),?\s+(?P<year>20\d\d)$", re.IGNORECASE
)
_DAY_MONTH_YEAR = re.compile(
    rf"^(?P<day>\d{{1,2}})\s+(?P<month>{_MONTH})\.?,?\s+(?P<year>20\d\d)$", re.IGNORECASE
)
_ISO = re.compile(r"^(?P<year>20\d\d)-(?P<month>\d\d)-(?P<day>\d\d)$")
_SHOWN = re.compile(r"^(?P<number>\d+(?:\.(?P<places>\d+))?)(?P<percent>%)?$")


@dataclass(frozen=True)
class Goal:
    """A money goal and its numbers on a day. `row` is the goal's row in its tab, from 1."""

    title: str
    tab: str
    row: int
    target: Decimal
    saved: Decimal
    due: date
    on: date  # the day these numbers are for
    percent: int
    left: Decimal
    months_left: int
    a_month: Decimal
    line: str | None  # the name of the budget line that feeds it
    line_monthly: Decimal  # what that line puts in a month; 0 when no line feeds it
    short_a_month: Decimal

    @property
    def state(self) -> str:
        """As the goals table keeps it: "reached" once saved is the target or more, else "active"."""
        return "reached" if self.left == 0 else "active"


@dataclass
class Goals:
    goals: list[Goal] = field(default_factory=list)
    problems: list[Problem] = field(default_factory=list)


def read_goals(planner: Planner, lines: Sequence[Line], on: date) -> Goals:
    """Every goal in the planner's tables, with its numbers on the day `on`, fed by `lines` (budget.read_plan)."""
    out = Goals()
    rows = [r for r in planner.rows if _column(r, TARGET) and _column(r, DUE)]
    if len(rows) > MAX_GOALS:
        out.problems.append(Problem(rows[0].tab, "A1", "too_many", f"more than {MAX_GOALS} goals"))
        return out
    savings = [line for line in lines if words(line.tag) == (SAVINGS_TAG,)]
    for row in rows:
        try:
            goal = _goal(out, row, savings, on)
        except (
            InvalidOperation
        ):  # read_amount keeps amounts far inside what Decimal holds, so this is a last guard
            out.problems.append(Problem(row.tab, _cell(row, None), "cannot_count"))
            continue
        if goal:
            out.goals.append(goal)
    return out


def due_day(text: str) -> date | None:
    """ "Dec 2026" is Dec 31, 2026; "Dec 15, 2026", "15 Dec 2026" and "2026-12-15" are that day."""
    text = text.strip()
    try:
        if m := _MONTH_YEAR.match(text):
            year, month = int(m["year"]), _MONTHS[m["month"].lower()]
            return date(year, month, calendar.monthrange(year, month)[1])
        if m := _MONTH_DAY_YEAR.match(text) or _DAY_MONTH_YEAR.match(text):
            return date(int(m["year"]), _MONTHS[m["month"].lower()], int(m["day"]))
        if m := _ISO.match(text):
            return date(int(m["year"]), int(m["month"]), int(m["day"]))
    except ValueError:
        return None
    return None


def months_after(on: date, due: date) -> int:
    """The whole months after the month of `on`, up to and including the month of `due`: from Jun 30 to Dec 31 is 6."""
    return max((due.year - on.year) * 12 + due.month - on.month, 0)


def _goal(out: Goals, row: Row, savings: Sequence[Line], on: date) -> Goal | None:
    title = next(iter(row.cells.values()), "")
    target_name, saved_name, due_name = _column(row, TARGET), _column(row, SAVED), _column(row, DUE)
    target = row.amounts.get(target_name)
    if target is None or target.low != target.high or target.low <= 0:
        out.problems.append(
            Problem(row.tab, _cell(row, target_name), "no_target", row.cells.get(target_name, ""))
        )
        return None
    saved_text = row.cells.get(saved_name, "") if saved_name else ""
    saved = row.amounts.get(saved_name) if saved_name else None
    if saved_text == "":  # nothing saved yet, as the sheet's own formula reads an empty cell
        saved_amount = Decimal(0)
    elif saved is None or saved.low != saved.high:
        out.problems.append(Problem(row.tab, _cell(row, saved_name), "no_saved", saved_text))
        return None
    else:
        saved_amount = saved.low
    due = due_day(row.cells.get(due_name, ""))
    if due is None:
        out.problems.append(Problem(row.tab, _cell(row, due_name), "no_due", row.cells.get(due_name, "")))
        return None
    line = _feeding_line(out, row, title, savings)
    left = max(target.low - saved_amount, Decimal(0))
    months = months_after(on, due)
    a_month = (left / months if months else left).quantize(CENTAVO, rounding=ROUND_CEILING)
    monthly = line.monthly if line else Decimal(0)
    _check_progress(out, row, saved_amount / target.low)
    return Goal(
        title=title,
        tab=row.tab,
        row=row.line,
        target=target.low,
        saved=saved_amount,
        due=due,
        on=on,
        percent=int((saved_amount * 100 / target.low).to_integral_value(rounding=ROUND_FLOOR)),
        left=left,
        months_left=months,
        a_month=a_month,
        line=line.name if line else None,
        line_monthly=monthly,
        short_a_month=max(a_month - monthly, Decimal(0)).quantize(CENTAVO),
    )


def _cell(row: Row, column: str | None) -> str:
    """The cell's A1 name, such as B2; the row's first cell when there is no column."""
    return cell_name(row.line - 1, list(row.cells).index(column) if column in row.cells else 0)


def _column(row: Row, names: set[tuple[str, ...]]) -> str | None:
    return next((h for h in row.cells if words(h) in names), None)


def _feeding_line(out: Goals, row: Row, title: str, savings: Sequence[Line]) -> Line | None:
    goal_words = words(title)
    found = [line for line in savings if words(line.name) and _within(words(line.name), goal_words)]
    if len(found) > 1:
        out.problems.append(
            Problem(row.tab, _cell(row, None), "lines_match", ", ".join(x.name for x in found))
        )
        return None
    return found[0] if found else None


def _within(part: tuple[str, ...], whole: tuple[str, ...]) -> bool:
    return any(whole[i : i + len(part)] == part for i in range(len(whole) - len(part) + 1))


def _check_progress(out: Goals, row: Row, ours: Decimal) -> None:
    """The sheet's Progress cell, if it shows a number, must match ours to the places it shows. An error such as #VALUE!
    is reported by the planner reader, and a cell with no number says nothing."""
    name = _column(row, PROGRESS)
    m = _SHOWN.match(row.cells.get(name, "")) if name else None
    if not m:
        return
    try:
        shown = Decimal(m["number"]) / (100 if m["percent"] else 1)
    except InvalidOperation:
        return
    places = len(m["places"] or "") + (2 if m["percent"] else 0)
    if abs(shown - ours) > Decimal(5) / Decimal(10) ** (places + 1):
        out.problems.append(Problem(row.tab, _cell(row, name), "progress_differs", row.cells[name]))
