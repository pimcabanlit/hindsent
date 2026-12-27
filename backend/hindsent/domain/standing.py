"""Whether a month stays in budget (build plan, Phase 3, task 5), worked out by plain code from the plan as the sheet
holds it and every row of her tab.

No shortcuts. The count reads the whole tab and has no way to leave a row out, so an expense can't be dropped to make a
month fit. It counts each line at the amount the sheet holds now, so raising a line to make a month fit is a change to
the plan: a proposal, listed beside the count as waiting for the owner's yes and never in it. Spending on no line, or on
a line the plan doesn't have, counts against the month too, as on the sheet's "No line" row. A row or a plan it
can't read makes the month unsure, never in budget.
"""

import json
import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from .budget import MAX_TEXT, Plan, amount_cell, read_plan, words
from .planner import Problem, cell_name
from .proposal import CELLS_MAX, NotAProposal, PlanOf, Proposal, amount, check, fits

LOG_TAB = "Fleur"
LOG_HEADING = ("Date", "Shop", "What", "Amount", "Currency", "Pesos", "Line", "From")
ROWS_MAX = 20_000  # a tab longer than this is read by no one, and the month is unsure
_DATE, _PESOS, _LINE = 0, 5, 6
_PESOS_TEXT = re.compile(
    r"(\d{1,3}(,\d{3}){0,3}|\d{1,12})(\.\d{1,2})?"
)  # a number as Sheets shows it, never a guess


@dataclass(frozen=True)
class Spent:
    """A row of her tab as the count needs it: the day, the pesos and the line as typed, and the row it sits on."""

    day: date
    pesos: Decimal
    line: str
    row: int


@dataclass(frozen=True)
class LineStanding:
    name: str
    budget: Decimal
    spent: Decimal

    @property
    def left(self) -> Decimal:
        return self.budget - self.spent


@dataclass(frozen=True)
class Waiting:
    """A proposal waiting for the owner's yes, as Fleur shows it: each line's amount now and after, and what the lines
    would add up to."""

    proposal: Proposal
    changes: tuple[tuple[str, Decimal, Decimal], ...]  # (line, monthly now, monthly after)
    lines_after: Decimal


def waiting(proposal: Proposal, values: Sequence[Sequence[object]], plan_of: PlanOf = read_plan) -> Waiting:
    """A proposal checked against the plan tab as it is now, read the same way it was made (`plan_of`). One that no
    longer fits, because a cell changed since or a cell now holds another line's amount, is refused: it can't be
    approved as it stands."""
    check(proposal, values, plan_of)
    if not fits(proposal, values):
        raise ValueError("the plan changed since this proposal was made, so it no longer fits")
    plan = plan_of(values)
    by_cell = {amount_cell(values, line): line for line in plan.lines}
    after = {i.range: Decimal(i.after) for i in proposal.items}
    changes = tuple((i.line, by_cell[i.range].monthly, Decimal(i.after)) for i in proposal.items)
    total = sum((after.get(amount_cell(values, line), line.monthly) for line in plan.lines), Decimal(0))
    return Waiting(proposal, changes, total)


@dataclass(frozen=True)
class Standing:
    month: date  # its first day
    pay: Decimal | None
    lines: tuple[LineStanding, ...]
    no_line: Decimal  # spent on no line, or on a line the plan doesn't have
    problems: tuple[Problem, ...]
    waiting: tuple[Waiting, ...] = field(default=())  # listed, never counted

    @property
    def over(self) -> tuple[LineStanding, ...]:
        return tuple(x for x in self.lines if x.spent > x.budget)

    @property
    def verdict(self) -> Literal["in_budget", "over", "unsure"]:
        if self.problems:
            return "unsure"
        return "over" if self.over or self.no_line > 0 else "in_budget"


def read_log(values: Sequence[Sequence[object]]) -> tuple[list[Spent], list[Problem]]:
    """Every row of her tab, as Sheets shows it. A row whose date or pesos can't be read is a problem, never skipped."""
    rows = [["" if v is None else str(v).strip() for v in row] for row in values]
    if len(rows) > ROWS_MAX:
        return [], [Problem(LOG_TAB, "A1", "too_long", f"more than {ROWS_MAX} rows")]
    if not rows or tuple(words(h) for h in rows[0][: len(LOG_HEADING)]) != tuple(
        words(h) for h in LOG_HEADING
    ):
        return [], [Problem(LOG_TAB, "A1", "no_heading")]
    out, problems = [], []
    for r in range(1, len(rows)):
        row = rows[r] + [""] * (len(LOG_HEADING) - len(rows[r]))
        if not any(row):
            continue  # an empty row between rows holds nothing to count
        try:
            day = date.fromisoformat(row[_DATE])
        except ValueError:
            problems.append(Problem(LOG_TAB, cell_name(r, _DATE), "unread_date", row[_DATE][:20]))
            continue
        if not _PESOS_TEXT.fullmatch(row[_PESOS]):
            problems.append(Problem(LOG_TAB, cell_name(r, _PESOS), "unread_amount", row[_PESOS][:20]))
            continue
        out.append(Spent(day, Decimal(row[_PESOS].replace(",", "")), row[_LINE], r + 1))
    return out, problems


def count(plan: Plan, log: Sequence[Spent], log_problems: Sequence[Problem], month: date,
          waiting: Sequence[Waiting] = ()) -> Standing:  # fmt: skip
    """The month's standing: each line's amount as the sheet holds it, against every row of the month."""
    first = month.replace(day=1)
    end = date(first.year + first.month // 12, first.month % 12 + 1, 1)
    in_month = [x for x in log if first <= x.day < end]
    by_line = {line.name.lower(): Decimal(0) for line in plan.lines}  # matched as the sheet's SUMIFS does
    no_line = Decimal(0)
    for x in in_month:
        key = x.line.strip().lower()
        if key in by_line:
            by_line[key] += x.pesos
        else:
            no_line += x.pesos
    lines = tuple(LineStanding(line.name, line.monthly, by_line[line.name.lower()]) for line in plan.lines)
    return Standing(first, plan.pay, lines, no_line, (*plan.problems, *log_problems), tuple(waiting))


class Change(BaseModel):
    """A new monthly amount for one line, as she hands it in: the line's exact name and a plain amount."""

    model_config = ConfigDict(extra="forbid")
    line: str = Field(max_length=MAX_TEXT)
    monthly: str = Field(max_length=12)


class Changes(BaseModel):
    """Her suggestion for the month, in fixed fields: the changes to the plan she would make, or none."""

    model_config = ConfigDict(extra="forbid")
    changes: list[Change] = Field(max_length=CELLS_MAX)


def check_changes(given: Changes, s: Standing) -> None:
    """Refuses a change to a line the month doesn't have, a line changed twice, an amount that isn't one, or one the
    line already gets. Words are field names and numbers only."""
    by_name = {x.name: x for x in s.lines}
    seen = set()
    for n, c in enumerate(given.changes, 1):
        line = by_name.get(c.line)
        if line is None:
            raise NotAProposal(f"change {n}: no line has that exact name")
        if c.line in seen:
            raise NotAProposal(f"change {n}: that line is changed twice")
        seen.add(c.line)
        if amount(c.monthly) == line.budget:
            raise NotAProposal(f"change {n}: the line already gets that amount")


def opening(s: Standing, on: date) -> str:
    """What she is given: today, the month and the goal, and each line's numbers as plain code counted them. No row
    of her log, so nothing anyone typed in a receipt reaches her here."""
    return json.dumps(
        {"today": on.isoformat(), "month": f"{s.month:%B %Y}", "goal": "Keep this month in budget.",
         "pay": None if s.pay is None else str(s.pay),
         "lines": [{"name": x.name, "monthly": str(x.budget), "spent": str(x.spent), "left": str(x.left)}
                   for x in s.lines],
         "spent_on_no_line": str(s.no_line)},
        ensure_ascii=False,
    )  # fmt: skip
