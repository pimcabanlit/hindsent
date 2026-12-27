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
  is still counted, and the answer says it may be counted twice: a cost wrongly left out would make the answer too
  kind, and a word match can't tell (security review, Dec 27).

The purchase can be this month, next month or the month after, because the look-ahead reads the planner no further than
two months on; counting stops at that day, and the answer says so.

Her reading is checked against the question before anything is counted: the price must be one whole amount as the
question writes it, not part of a larger one and not in another currency, and the answer names the price it counted.
Plain code can't tell which of two amounts in a question is the price, so when there are more, the answer says so.
"""

import calendar
import re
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
PRICE_MAX = 40
MONTHS = ("this", "next", "after")  # the purchase's month: this one, the next, or the one after
# words of a goal's name that say nothing about what it is for, in English and Tagalog. A planned cost that shares
# another word of three letters or more with an active goal's name may be part of that goal.
PLAIN_WORDS = frozenset(
    [
        "and",
        "the",
        "for",
        "with",
        "our",
        "your",
        "their",
        "trip",
        "fund",
        "funds",
        "savings",
        "saving",
        "month",
        "months",
        "year",
        "years",
        "goal",
        "goals",
        "new",
        "para",
        "sa",
        "ang",
        "ng",
        "mga",
        "kay",
        "pang",
        "yung",
        "ito",
        "iyon",
        "ipon",
        "pera",
        "bagong",
    ]
)
# money in another currency: a sign just before the amount, or a word or code just before or after it
_FOREIGN_SIGN = re.compile(r"[$€£¥₩₹₫฿]\s*$")
_FOREIGN_WORD = {"usd", "us", "dollar", "dollars", "eur", "euro", "euros", "gbp", "pound", "pounds", "jpy", "yen",
                 "sgd", "aud", "cad", "hkd", "krw", "won", "vnd", "dong", "thb", "baht", "cny", "rmb", "yuan"}  # fmt: skip
_AMOUNT_CHAR = re.compile(r"[0-9.,]")
_AMOUNTS = re.compile(r"(?<![\w.,])(?:₱|php|p)?\s?\d[\d,]*(?:\.\d+)?k?(?![\w])")


class Read(BaseModel):
    """Her reading of the question, in fixed fields. `price` is an amount of the question, as written."""

    model_config = ConfigDict(extra="forbid")

    kind: Literal["afford", "investing", "other"]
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
    goal: str | None  # a goal it may be part of, when it shares a word with one. It is counted all the same


@dataclass(frozen=True)
class Counted:
    """Every number of one answer, worked out by plain code."""

    on: date
    month_end: date  # the last day of the purchase's month
    until: date  # the last day counted: the month's end, or two months on if that is sooner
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
    amounts: int  # the different amounts the question names

    @property
    def unknown(self) -> tuple[Cost, ...]:
        return tuple(c for c in self.costs if c.pesos is None)

    @property
    def verdict(self) -> str:
        """fits: something is left after the price, and every cost had an amount. short: the price is more than is
        left. unsure: it would fit, but a planned cost has no amount yet."""
        if self.after < 0:
            return "short"
        return "unsure" if self.unknown else "fits"


def check(read: Read, question: Question) -> None:
    """Refuses a reading that isn't one of the fixed shapes: an afford question needs a price that is one whole amount
    as the question writes it, in pesos; any other kind holds nothing else."""
    if read.kind != "afford":
        if (read.price, read.month) != (None, None):
            raise NotARead("only an afford reading holds price or month")
        return
    if read.price is None:
        raise NotARead("an afford question needs price: the amount as written in the question")
    if not _whole_amount_in(_plain(read.price), _plain(question.text)):
        raise NotARead("price must be one whole amount of the question, as written, in pesos")
    price = read_amount(read.price)
    if price is None or price.low != price.high or price.low <= 0:
        raise NotARead("price must be one amount of money, more than nothing")


def _whole_amount_in(price: str, text: str) -> bool:
    """Whether `price` stands in `text` as a whole amount: no digit, comma, point or letter just before or after it
    (so "8,000" is not in "18,000" and "5k" is not in "15k"), and no other currency's sign or word beside it."""
    at = text.find(price)
    while at >= 0:
        before, after = text[:at], text[at + len(price) :]
        joined = (before[-1:].isalnum() or _AMOUNT_CHAR.match(before[-1:] or " ")
                  or after[:1].isalnum() or (after[:1] in ".," and after[1:2].isdigit()))  # fmt: skip
        near = set(re.findall(r"[a-z]+", before[-12:])[-1:]) | set(re.findall(r"[a-z]+", after[:12])[:1])
        if not joined and not _FOREIGN_SIGN.search(before) and not near & _FOREIGN_WORD:
            return True
        at = text.find(price, at + 1)
    return False


def price_of(read: Read) -> Decimal:
    price = read_amount(read.price or "")
    if price is None:
        raise NotARead("price must be one amount of money")
    return price.low


def count(
    plan: Plan, goals: Sequence[Goal], costs: Sequence[Unbudgeted], question: Question, read: Read
) -> Counted:
    """The numbers for an afford question. Her reading is checked again here, because what came back from the rehearsal
    is untrusted: NotARead when it doesn't fit, ValueError when the plan has no pay."""
    check(read, question)
    if plan.pay is None:
        raise ValueError("the plan has no pay, so nothing can be counted")
    price = price_of(read)
    month = question.months()[MONTHS.index(read.month or "this")]
    month_end = date(month.year, month.month, calendar.monthrange(month.year, month.month)[1])
    until = min(month_end, window_end(question.on))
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
    spent = sum((c.pesos for c in counted if c.pesos is not None), Decimal(0))
    free = free_a_month * months
    left = free - sum((n.total for n in needs), Decimal(0)) - spent
    return Counted(question.on, month_end, until, months, price, plan.pay, lines, free_a_month, free, tuple(needs),
                   tuple(counted), left, left - price, amounts_in(question.text))  # fmt: skip


def amounts_in(text: str) -> int:
    """How many different amounts of money, more than nothing, the question names."""
    found = {read_amount(m.group().strip()) for m in _AMOUNTS.finditer(_plain(text))}
    return len({p.low for p in found if p is not None and p.low == p.high and p.low > 0})


def _goal_of(title: str, goals: Sequence[Goal]) -> str | None:
    for g in goals:
        if _telling(title) & _telling(g.title):
            return g.title
    return None


def _telling(text: str) -> set[str]:
    """The words of a name that could say what it is for: three letters or more, not a number, not a plain word."""
    return {w for w in words(text) if len(w) >= 3 and not w.isdigit() and w not in PLAIN_WORDS}


def _plain(text: str) -> str:
    return " ".join(text.lower().split())
