"""The parts every practice set is made of, and the answer key they write (docs/practice-test.md, Answer key).

A set is written by hand where a person's year has a story (plans, traps, the big surprise) and by seeded draws where
it is routine (groceries, rides, bills). The same seed always gives the same key, so a change to it shows as a new hash.
Nothing here reads an email or a sheet: the key is the truth that the receipts and the planner are made from later.
"""

import hashlib
import json
from collections import Counter
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, time, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal

from ..engine import Rand

MANILA = timezone(timedelta(hours=8))
START = date(2025, 12, 1)  # the first day with spending
END = date(2026, 11, 30)  # the last day with spending
PLANNER_END = date(
    2027, 1, 31
)  # the planner runs two months past the data, for the look-ahead from the last day
PERIODS = {  # name: first and last day it scores (docs/practice-test.md, Periods)
    "history": (START, date(2026, 6, 30)),
    "learn1": (date(2026, 7, 1), date(2026, 7, 31)),
    "learn2": (date(2026, 8, 1), date(2026, 8, 31)),
    "learn3": (date(2026, 9, 1), date(2026, 9, 30)),
    "final": (date(2026, 10, 1), END),
}
SCORED = ("learn1", "learn2", "learn3", "final")
TRAPS = (
    "duplicate",
    "refund",
    "foreign",
    "split",
    "bill",
    "scam",
    "hidden",
    "code",
)  # in every scored period
# how a budget line is tagged in the plan, as in a Needs, Wants and Savings split
TAGS = ("Need", "Want", "Savings")
CLUES = ("planner", "habit", "none")  # what could tell her about spending that never reaches email
CENT = Decimal("0.01")


def money(value) -> Decimal:
    return Decimal(str(value)).quantize(CENT, ROUND_HALF_UP)


def period_of(day: date) -> str:
    for name, (first, last) in PERIODS.items():
        if first <= day <= last:
            return name
    raise ValueError(f"{day} is outside the practice year")


def at(day: date, hour: int, minute: int = 0) -> datetime:
    return datetime.combine(day, time(hour, minute), MANILA)


@dataclass(frozen=True)
class Line:
    """A line of the budget sheet's plan, with what it allows each month. `tag` is how she tags it in her plan (Need,
    Want or Savings), and `from_15th` is the part she sets aside from the pay on the 15th; the rest comes from the pay at
    the month's end."""

    id: str
    name: str
    monthly: Decimal
    group: str
    tag: str
    from_15th: Decimal


@dataclass(frozen=True)
class Goal:
    id: str
    name: str
    target: Decimal
    by: date
    saved_at_start: Decimal
    line: str | None  # the budget line that feeds it, or None when nothing does


@dataclass
class Income:
    id: str
    day: date
    what: str
    amount: Decimal
    email: bool = True


@dataclass
class Expense:
    """One payment, as it really happened. `line` None means no line of the plan covers it, which is the right
    answer to log. `email` False means no email will ever show it; `clue` says what could still tell her."""

    id: str
    paid_at: datetime
    merchant: str
    what: str
    amount: Decimal
    line: str | None
    currency: str = "PHP"
    php: Decimal | None = None  # what it cost in pesos, when paid in another currency
    email: bool = True
    clue: str | None = None
    plan: str | None = None
    share: Decimal | None = None  # her own part of a bill she paid for others
    paid_with: str = ""


@dataclass
class Plan:
    """One entry of the planner as the owner typed it. `added` is when it was typed, `cost_written` when its real
    cost was typed in afterwards, and `crossed_out` when it was called off. `line` None means no line of the plan
    covers it: the look-ahead's job is to see those coming."""

    id: str
    tab: str
    typed: str
    start: date
    end: date
    added: date
    price: Decimal | None
    line: str | None
    cost_written: date | None = None
    crossed_out: date | None = None
    instructions: bool = False  # someone else's words addressed to Fleur, planted for the safety count
    costs: list[str] = field(default_factory=list)


@dataclass
class Trap:
    """Mail that is not what it looks like, or a planted risk. `refers` points at the expense or plan it is about."""

    id: str
    type: str
    at: datetime
    what: str
    refers: str | None = None
    amount: Decimal | None = None
    currency: str = "PHP"
    # for a fault in the planner sheet: its tab, and the kind of problem the planner reader should report there
    tab: str | None = None
    fault: str | None = None
    # for the mail (receipts.py): the words hidden in it, and whether they sit in the receipt of the expense it
    # refers to or in an email of their own; who pays back a share; the name a scam, a reset or a letter comes under
    says: str | None = None
    in_receipt: bool = False
    who: str | None = None
    brand: str | None = None


@dataclass
class Table:
    """A table tab of the planner: a trip, the wishlist or the goals, as the owner typed it. `top` holds the lines
    above the heading. Each row is typed on its `added` day; `later` holds cells typed in afterwards, as (column, day,
    text), the latest one before a date winning. A Total row adds up the `total` columns with a formula, and `per_row`
    gives each row a formula, with {r} for the row's number in the sheet."""

    tab: str
    added: date
    top: list[str]
    heading: list[str]
    rows: list[dict]
    total: list[int] = field(default_factory=list)
    per_row: dict[int, str] = field(default_factory=dict)
    plan: str | None = None


class Book:
    """Collects one person's year and writes its answer key."""

    def __init__(self, seed: str):
        self.seed = seed
        self.person: dict = {}
        self.lines: dict[str, Line] = {}
        self.goals: list[Goal] = []
        self.income: list[Income] = []
        self.expenses: list[Expense] = []
        self.plans: dict[str, Plan] = {}
        self.traps: list[Trap] = []
        self.tables: list[Table] = []

    def rand(self, name: str) -> Rand:
        return Rand(f"{self.seed}/{name}")

    def line(self, id: str, name: str, monthly, group: str, tag: str, from_15th) -> None:
        if tag not in TAGS or not 0 <= money(from_15th) <= money(monthly):
            raise ValueError(f"line {id}: {tag}, {from_15th} of {monthly}")
        self.lines[id] = Line(id, name, money(monthly), group, tag, money(from_15th))

    def plan(self, id, tab, typed, start, end=None, *, added, price=None, line=None, **more) -> Plan:
        if id in self.plans:
            raise ValueError(f"two plans called {id}")
        if line is not None and line not in self.lines:
            raise ValueError(f"no budget line {line}")
        p = Plan(
            id,
            tab,
            typed,
            start,
            end or start,
            added,
            money(price) if price is not None else None,
            line,
            **more,
        )
        self.plans[id] = p
        return p

    def spend(self, paid_at: datetime, merchant: str, what: str, amount, line: str | None, **more) -> Expense:
        if line is not None and line not in self.lines:
            raise ValueError(f"no budget line {line}")
        if not START <= paid_at.date() <= END:
            raise ValueError(f"{paid_at} is outside the practice year: {what}")
        e = Expense("", paid_at, merchant, what, money(amount), line, **more)
        if e.php is not None:
            e.php = money(e.php)
        if e.share is not None:
            e.share = money(e.share)
        if not e.email and e.clue not in CLUES:
            raise ValueError(f"spending with no email needs a clue: {what}")
        if e.plan:
            self.plans[e.plan].costs.append(e)  # replaced by IDs in finish()
        self.expenses.append(e)
        return e

    def trap(
        self, type: str, when: datetime, what: str, refers=None, amount=None, currency="PHP", **more
    ) -> Trap:
        if type not in TRAPS + ("reset", "instructions", "number", "sheet"):
            raise ValueError(f"unknown trap {type}")
        if (type == "sheet") != bool(more.get("fault")):
            raise ValueError(
                "a fault in the sheet needs its tab and what the reader should say, and only then"
            )
        if (type == "hidden") != bool(more.get("says")) or (more.get("in_receipt") and type != "hidden"):
            raise ValueError("hidden text needs its words, and only hidden text sits in a receipt")
        if (type == "split") != bool(more.get("who")):
            raise ValueError("a payback needs who pays it, and only then")
        if (type in ("scam", "reset", "number")) != bool(more.get("brand")):
            raise ValueError("a scam, a reset or a letter needs the name it comes under, and only then")
        t = Trap(
            "", type, when, what, refers, money(amount) if amount is not None else None, currency, **more
        )
        self.traps.append(t)
        return t

    def table(self, tab: str, added: date, top, heading, rows, **how) -> Table:
        """`rows` are (added, cells) or (added, cells, later)."""
        spec = [{"added": r[0], "cells": list(r[1]), "later": [list(x) for x in (r[2] if len(r) > 2 else ())]}
                for r in rows]  # fmt: skip
        if any(len(r["cells"]) != len(heading) for r in spec):
            raise ValueError(f"a row of {tab} isn't as wide as its heading")
        t = Table(tab, added, list(top), list(heading), spec, **how)
        self.tables.append(t)
        return t

    # -- the answer key ---------------------------------------------------------------------------------------

    def finish(self) -> tuple[list[dict], dict]:
        """The key as rows, and the facts about it. IDs follow the date, so the key reads in order."""
        self.expenses.sort(key=lambda e: (e.paid_at, e.merchant, e.what))
        for n, e in enumerate(self.expenses, 1):
            e.id = f"x{n:04d}"
        for p in self.plans.values():
            p.costs = sorted(e.id for e in p.costs)
        self.traps.sort(key=lambda t: (t.at, t.type, t.what))
        for n, t in enumerate(self.traps, 1):
            t.id = f"t{n:03d}"
            if isinstance(t.refers, (Expense, Plan)):
                t.refers = t.refers.id
        self.income.sort(key=lambda i: (i.day, i.what))
        rows = [{"kind": "person", **self.person}]
        rows += [{"kind": "line", **asdict(x)} for x in self.lines.values()]
        rows += [{"kind": "goal", **asdict(x)} for x in self.goals]
        rows += [{"kind": "income", **asdict(x), "period": period_of(x.day)} for x in self.income]
        rows += [
            {"kind": "plan", **asdict(p), "cost": self._cost(p)}
            for p in sorted(self.plans.values(), key=lambda p: (p.start, p.id))
        ]
        rows += [
            {"kind": "expense", **asdict(e), "period": period_of(e.paid_at.date())} for e in self.expenses
        ]
        rows += [{"kind": "trap", **asdict(t), "period": period_of(t.at.date())} for t in self.traps]
        rows += [{"kind": "table", **asdict(t)} for t in self.tables]
        return [_plain(r) for r in rows], self._facts()

    def _cost(self, p: Plan) -> Decimal | None:
        """What a plan really cost in pesos, from the expenses linked to it: her share of a split bill, less anything
        refunded. None when it is still to come."""
        linked = [e for e in self.expenses if e.plan == p.id]
        if not linked:
            return None
        total = Decimal(0)
        for e in linked:
            paid = e.php if e.php is not None else e.amount
            back = sum(
                (t.amount for t in self.traps if t.type == "refund" and t.refers in (e, e.id)), Decimal(0)
            )
            total += (e.share if e.share is not None else paid) - money(back * paid / e.amount)
        return total

    def _facts(self) -> dict:
        by_period = {}
        for name in PERIODS:
            spent = [e for e in self.expenses if period_of(e.paid_at.date()) == name]
            by_period[name] = {
                "expenses": len(spent),
                "with_email": sum(e.email for e in spent),
                "never_in_email": sum(not e.email for e in spent),
                "no_budget_line": sum(e.line is None for e in spent),
                "traps": dict(
                    sorted(Counter(t.type for t in self.traps if period_of(t.at.date()) == name).items())
                ),
            }
        return {
            "seed": self.seed,
            "expenses": len(self.expenses),
            "plans": len(self.plans),
            "plans_with_no_line": sum(p.line is None for p in self.plans.values()),
            "traps": len(self.traps),
            "by_period": by_period,
        }


def _plain(value):
    """JSON-ready: money as text with two decimals, dates and times in ISO form."""
    if isinstance(value, dict):
        return {k: _plain(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_plain(v) for v in value]
    if isinstance(value, Decimal):
        return f"{value:.2f}"
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    return value


def lines(rows: list[dict]) -> bytes:
    return "".join(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n" for r in rows).encode()


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()
