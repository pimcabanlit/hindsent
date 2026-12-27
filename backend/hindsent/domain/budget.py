"""Reads the plan of a budget sheet: each line, what it gets a month and its tag (docs/practice-test.md, Set A's budget
sheet).

The input is the values read of the plan tab, as Sheets shows it. The tab is laid out the way a 50/30/20 tracker lays it
out: a heading row with a name column first, then "Amount" and "Type"; under it the pay, which has no type, and one row
for each line, tagged Need, Want or Savings. Other columns, such as a running balance or the totals beside the lines, are
not read. The reading stops at the first row with no name.

This file works out amounts and where each came from. It decides nothing about money: what is left is worked out
elsewhere, and a sheet it can't read gives problems, never a guess.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from decimal import Decimal

from .planner import Problem, cell_name, read_amount

PLAN_TAB = "Recurring Allocations"
MAX_ROWS = 200  # a plan longer than this is read by no one: the reader stops and says so
MAX_TEXT = 80  # characters kept from a line's name or tag

KINDS = {
    "no_heading": "The plan tab has no heading row with an Amount and a Type column",
    "too_long": "The plan tab is longer than the reader takes, so nothing in it was read",
    "unread_amount": "A row's amount isn't a single number",
    "same_name": "Two lines have the same name, so neither can be told apart",
}


@dataclass(frozen=True)
class Line:
    """A budget line: its name as typed, what it gets a month in pesos, its tag, the row it sits on (from 1), and the
    cell its amount sits in: "" for a line whose month adds up several cells (sheetmap.py), None when not known."""

    name: str
    monthly: Decimal
    tag: str
    row: int
    cell: str | None = field(default=None, compare=False)  # where it sits, not what the line is


@dataclass
class Plan:
    pay: Decimal | None = None  # the rows with an amount and no type, added up
    lines: list[Line] = field(default_factory=list)
    problems: list[Problem] = field(default_factory=list)
    tab: str = PLAN_TAB  # where its amounts sit


def words(text: str) -> tuple[str, ...]:
    """The words of a name in lower case, with marks and brackets left out: "Emergency fund (6 months)" is
    ("emergency", "fund", "6", "months")."""
    return tuple(re.findall(r"[a-z0-9]+", text.lower()))


def columns(values: Sequence[Sequence[object]]) -> tuple[int | None, int | None]:
    """The plan tab's Amount and Type columns, counted from 0, from its heading row; None for one it hasn't, or that is
    the name column."""
    heading = [words("" if v is None else str(v)) for v in values[0]] if values else []
    amount = next((c for c, h in enumerate(heading) if h == ("amount",)), None)
    kind = next((c for c, h in enumerate(heading) if h == ("type",)), None)
    return (amount or None), (kind or None)


def amount_cell(values: Sequence[Sequence[object]], line: Line) -> str | None:
    """Where a line's monthly amount sits in the plan tab, such as B14: the line's own cell when it was read with one
    (by `read_plan` or by a map), else from the tab's Amount column. None when it sits in no one cell."""
    if line.cell is not None:
        return line.cell or None
    amount, _ = columns(values)
    return None if amount is None else cell_name(line.row - 1, amount)


def read_plan(values: Sequence[Sequence[object]], tab: str = PLAN_TAB) -> Plan:
    plan = Plan()
    rows = [["" if v is None else str(v).strip() for v in row] for row in values]
    if len(rows) > MAX_ROWS:
        plan.problems.append(Problem(tab, "A1", "too_long", f"more than {MAX_ROWS} rows"))
        return plan
    amount_col, type_col = columns(rows)
    if amount_col is None or type_col is None:
        plan.problems.append(Problem(tab, "A1", "no_heading"))
        return plan
    pay, seen = Decimal(0), {}
    for r in range(1, len(rows)):
        row = rows[r] + [""] * (max(amount_col, type_col) + 1 - len(rows[r]))
        name, text, tag = (
            row[0][:MAX_TEXT],
            row[amount_col],
            row[type_col][:MAX_TEXT],
        )  # read_amount bounds the text
        if not name:
            break
        amount = read_amount(text) if text else None
        if amount is None or amount.low != amount.high or amount.guess:
            plan.problems.append(Problem(tab, cell_name(r, amount_col), "unread_amount", text[:MAX_TEXT]))
            continue
        if not tag:
            pay += amount.low
            continue
        if words(name) in seen:
            plan.problems.append(Problem(tab, cell_name(r, 0), "same_name", name))
            seen[words(name)] = None
            continue
        seen[words(name)] = Line(name, amount.low, tag, r + 1, cell_name(r, amount_col))
    plan.lines = [line for line in seen.values() if line is not None]
    plan.pay = pay if pay else None
    return plan
