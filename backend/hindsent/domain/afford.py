"""Can I afford this? (build plan, Phase 3, task 3). Plain code works out what the plan leaves after the goals and the
planned costs; Fleur only reads the question into fixed fields, and her answer is a template filled with these numbers
(`fleur.py`). She never sees the numbers and never does the sum.

It is the plan's view, not the bank's: what the pay leaves after every budget line, month by month, from this month
through the month of the purchase. Spending is not counted here until her own log exists (Phase 4, task 1), and this
month counts in full, as if its pay were not yet spent beyond its lines.

From that it takes:

- **Goal savings.** What each active goal needs a month beyond the line that feeds it (`goals.py`), for each month after
  this one, up to the goal's own month. This month counts as saved for already, as it does in `goals.py`.
- **Planned costs.** The look-ahead's coming costs with no line (`lookahead.py`), from tomorrow through the purchase's
  month, at the amount plain code suggested. One with no amount is listed and not counted, and then the answer can't be
  a yes. One that shares a distinctive word with an active goal's name, such as a Japan trip deposit and a Japan goal,
  is left to that goal, so it isn't counted twice.

The purchase can be this month, next month or the month after, because the look-ahead reads the planner no further than
two months on; counting stops at that day.
"""

import calendar
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from .budget import Plan, words
from .goals import Goal
from .lookahead import Unbudgeted, window_end
from .planner import read_amount

QUESTION_MAX = 300  # characters of a question she is given
ITEM_MAX = 60
PRICE_MAX = 40
MONTHS = ("this", "next", "after")  # the purchase's month: this one, the next, or the one after
# words of a goal's name that say nothing about what it is for, so a planned cost sharing one isn't the goal's
PLAIN_WORDS = frozenset(
    [
        "a",
        "an",
        "and",
        "the",
        "of",
        "for",
        "to",
        "my",
        "our",
        "w",
        "with",
        "trip",
        "fund",
        "funds",
        "savings",
        "saving",
        "months",
        "month",
        "year",
        "years",
        "goal",
        "new",
    ]
)


class Read(BaseModel):
    """Her reading of the question, in fixed fields. `item` and `price` are words of the question, as written."""

    model_config = ConfigDict(extra="forbid")

    kind: Literal["afford", "investing", "other"]
    item: str | None = Field(default=None, max_length=ITEM_MAX)
    price: str | None = Field(default=None, max_length=PRICE_MAX)
    month: Literal["this", "next", "after"] | None = None


class NotARead(ValueError):
    """Her reading doesn't fit the question. The message names field names only, never text from the question."""


@dataclass(frozen=True)
class Question:
    """What she is given: the owner's words, cut to length, and the day they asked."""

    text: str
    on: date

    @classmethod
    def of(cls, text: str, on: date) -> "Question":
        return cls(" ".join(text.split())[:QUESTION_MAX], on)

    def months(self) -> list[date]:
        """The first day of this month and of the two after it."""
        out, year, month = [], self.on.year, self.on.month
        for _ in MONTHS:
            out.append(date(year, month, 1))
            year, month = (year + 1, 1) if month == 12 else (year, month + 1)
        return out


@dataclass(frozen=True)
class GoalNeed:
    goal: str
    a_month: Decimal  # what it needs a month beyond its line
    months: int  # the months of the count it needs that for
    total: Decimal


@dataclass(frozen=True)
class Cost:
    title: str
    day: date
    pesos: Decimal | None  # None: no amount to go on, so not counted
    basis: str  # as the look-ahead gave it: past, typed or none
    goal: str | None  # the goal it is left to, when it shares a word with one


@dataclass(frozen=True)
class Counted:
    """Every number of one answer, worked out by plain code."""

    on: date
    until: date  # the last day counted
    months: int
    price: Decimal
    pay: Decimal
    lines: Decimal  # what every line takes a month
    free_a_month: Decimal
    free: Decimal  # free_a_month for each month counted
    goals: tuple[GoalNeed, ...]
    costs: tuple[Cost, ...]
    left: Decimal  # free, less the goals' needs and the counted costs
    after: Decimal  # left, less the price

    @property
    def unknown(self) -> tuple[Cost, ...]:
        return tuple(c for c in self.costs if c.pesos is None and c.goal is None)

    @property
    def verdict(self) -> str:
        """fits: something is left after the price, and every cost had an amount. short: the price is more than is
        left. unsure: it would fit, but a planned cost has no amount yet."""
        if self.after < 0:
            return "short"
        return "unsure" if self.unknown else "fits"


def check(read: Read, question: Question) -> None:
    """Refuses a reading of an afford question without a price, a price or item that isn't in the question's words, or
    a price that isn't one amount."""
    if read.kind != "afford":
        return
    if read.price is None:
        raise NotARead("an afford question needs price: the amount as written in the question")
    for name, value in (("price", read.price), ("item", read.item)):
        if value is not None and _plain(value) not in _plain(question.text):
            raise NotARead(f"{name} must be words of the question, as written")
    price = read_amount(read.price)
    if price is None or price.low != price.high or price.low <= 0:
        raise NotARead("price must be one amount of money, more than nothing")


def price_of(read: Read) -> Decimal:
    price = read_amount(read.price or "")
    if price is None:
        raise NotARead("price must be one amount of money")
    return price.low


def count(
    plan: Plan, goals: Sequence[Goal], costs: Sequence[Unbudgeted], question: Question, read: Read
) -> Counted:
    """The numbers for an afford question that `check` passed. Raises ValueError when the plan has no pay."""
    if plan.pay is None:
        raise ValueError("the plan has no pay, so nothing can be counted")
    price = price_of(read)
    month = question.months()[MONTHS.index(read.month or "this")]
    until = min(
        date(month.year, month.month, calendar.monthrange(month.year, month.month)[1]),
        window_end(question.on),
    )
    months = (month.year - question.on.year) * 12 + month.month - question.on.month + 1
    lines = sum((line.monthly for line in plan.lines), Decimal(0))
    free_a_month = plan.pay - lines
    active = [g for g in goals if g.state == "active"]
    needs = []
    for g in active:
        later = sum(1 for m in question.months()[1:months] if (m.year, m.month) <= (g.due.year, g.due.month))
        if g.short_a_month > 0 and later:
            needs.append(GoalNeed(g.title, g.short_a_month, later, g.short_a_month * later))
    counted = []
    for u in sorted(costs, key=lambda u: (u.entry.day, u.entry.n)):
        if question.on < u.entry.day <= until:
            counted.append(
                Cost(u.entry.title, u.entry.day, u.suggested, u.basis, _goal_of(u.entry.title, active))
            )
    spent = sum((c.pesos for c in counted if c.pesos is not None and c.goal is None), Decimal(0))
    free = free_a_month * months
    left = free - sum((n.total for n in needs), Decimal(0)) - spent
    return Counted(question.on, until, months, price, plan.pay, lines, free_a_month, free, tuple(needs),
                   tuple(counted), left, left - price)  # fmt: skip


def _goal_of(title: str, goals: Sequence[Goal]) -> str | None:
    mine = {w for w in words(title) if w not in PLAIN_WORDS and not w.isdigit()}
    for g in goals:
        if mine & {w for w in words(g.title) if w not in PLAIN_WORDS and not w.isdigit()}:
            return g.title
    return None


def _plain(text: str) -> str:
    return " ".join(text.lower().split())
