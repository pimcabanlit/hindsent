"""Ask Fleur anything about your money (build plan, Phase 3, task 4): the desk she works at, her read-only tools, and the
check of her answer. Everything here is plain code; her step is in `services/rehearsal.py`.

The main Sprite puts what a question could need on the desk: the budget plan, the goals with plain code's numbers, the
planner's entries for a year back and two months on, her past expenses, and the look-ahead's coming costs with no line.
She sees none of it until she asks: each tool hands her one budget line, one planner range or a few expenses, never
the whole sheet, and each result is numbered.

Her answer is a fixed format: what kind of answer it is, and which rows of which results answer the question. Plain
code renders those rows with Fleur's templates (`fleur.ask`). So whatever a planner entry or a receipt says, she can
only point at rows she was given: she has no tool that writes, sends or moves anything, and no words of her own reach
the owner. Every number shown is one plain code worked out.
"""

import dataclasses
import json
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from . import afford
from .budget import Plan, words
from .goals import Goal
from .lookahead import SHOP_MAX, TEXT_MAX, PastExpense, Unbudgeted, window_end
from .planner import Event, Price

ROWS_MAX = 20  # rows in one result; she is told how many more there are
DAYS_MAX = 62  # days in one planner range or spending search
BACK_DAYS = 366  # how far back the desk goes
WORDS_MAX = 5
WORD_MAX = 30
FACTS_MAX = 8
RESULTS_MAX = 12  # tool results in one answer


def whole_since(past: Sequence[PastExpense], cap: int) -> date | None:
    """When a list of payments was cut at `cap`, latest first, the first day it still holds whole: the day after its
    earliest, which may be missing some. None when nothing was cut."""
    return min(p.day for p in past) + timedelta(days=1) if len(past) >= cap else None


@dataclass(frozen=True)
class Desk:
    """What one question may need. `entries` are the planner's, joined (`lookahead.joined`), crossed-out ones included
    and marked. Nothing here is shown to her until a tool hands it over."""

    on: date
    question: str
    plan: Plan
    goals: tuple[Goal, ...]
    entries: tuple[Event, ...]
    past: tuple[PastExpense, ...]
    costs: tuple[Unbudgeted, ...]
    since: date | None = None  # the first day `past` is complete from, when it doesn't go back a whole year

    def complete_from(self) -> date:
        back = self.on - timedelta(days=BACK_DAYS)
        return back if self.since is None else max(back, self.since)

    def trimmed(self) -> "Desk":
        """Only what a tool could ever hand over: entries within a year back and two months on, payments within a
        year up to today. This is all that goes to the rehearsal."""
        back, ahead = self.on - timedelta(days=BACK_DAYS), window_end(self.on)
        return dataclasses.replace(
            self,
            entries=tuple(e for e in self.entries if e.last_day >= back and e.day <= ahead),
            past=tuple(p for p in self.past if back <= p.day <= self.on),
        )

    def opening(self) -> str:
        return json.dumps(
            {"today": self.on.isoformat(), "budget_lines": [line.name for line in self.plan.lines],
             "question": " ".join(self.question.split())[: afford.QUESTION_MAX]},
            ensure_ascii=False,
        )  # fmt: skip

    def afford_question(self) -> afford.Question:
        return afford.Question.of(self.question, self.on)


@dataclass(frozen=True)
class Result:
    """One tool's result: its number, its kind, the rows it showed her, and a summary plain code worked out."""

    n: int
    kind: str  # line, planner, spending, goals, afford
    rows: tuple = ()
    summary: object = (
        None  # spending: (count, total, first, last); afford: afford.Counted; planner: count not shown
    )


@dataclass
class Session:
    """The results of one attempt, in order. A fact can only point at one of these."""

    desk: Desk
    results: list[Result] = field(default_factory=list)
    calls: list = field(
        default_factory=list
    )  # her tool calls that gave a result, as [name, input], for a replay

    def add(self, kind: str, rows: Sequence = (), summary: object = None) -> Result:
        if len(self.results) >= RESULTS_MAX:
            raise TooMany(
                f"no more than {RESULTS_MAX} tool results in one answer: hand in with what you have"
            )
        r = Result(len(self.results) + 1, kind, tuple(rows), summary)
        self.results.append(r)
        return r


class Refused(ValueError):
    """A tool's answer to input it won't take. The message names field names and numbers only."""


class TooMany(Refused):
    pass


# --- her tools' inputs -------------------------------------------------------------------------------------------


class _Fixed(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ReadLine(_Fixed):
    name: str = Field(max_length=80)


class ReadPlanner(_Fixed):
    first: date
    last: date


class SearchSpending(_Fixed):
    words: list[Annotated[str, Field(max_length=WORD_MAX)]] = Field(
        default_factory=list, max_length=WORDS_MAX
    )
    first: date
    last: date


class ReadGoals(_Fixed):
    pass


class Afford(_Fixed):
    price: str = Field(max_length=afford.PRICE_MAX)
    month: Literal["this", "next", "after"] | None = None


class Fact(_Fixed):
    result: int = Field(ge=1)
    row: int | None = Field(default=None, ge=1)  # None: the result's summary


class Reply(_Fixed):
    kind: Literal["answered", "nothing_found", "investing", "not_money"]
    facts: list[Fact] = Field(default_factory=list, max_length=FACTS_MAX)


# --- the tools -----------------------------------------------------------------------------------------------------


def read_line(s: Session, asked: ReadLine) -> str:
    line = next((x for x in s.desk.plan.lines if x.name == asked.name), None)
    if line is None:
        raise Refused("name must be one of the budget_lines, exactly")
    r = s.add("line", [line])
    return _out(r, [{"row": 1, "name": line.name, "monthly": str(line.monthly), "tag": line.tag}])


def read_planner(s: Session, asked: ReadPlanner) -> str:
    _range(s.desk.on, asked.first, asked.last, ahead=True)
    # by day, then by place on the desk, which is the same on both Sprites
    found = [
        (e.day, i, e)
        for i, e in enumerate(s.desk.entries)
        if e.day <= asked.last and e.last_day >= asked.first
    ]
    found = [e for *_, e in sorted(found, key=lambda x: x[:2])]
    shown = found[:ROWS_MAX]
    r = s.add("planner", shown, len(found) - len(shown))
    return _out(r, [{"row": i, "first_day": e.day.isoformat(), "last_day": e.last_day.isoformat(),
                     "entry": e.title[:TEXT_MAX], "price_typed": _price(e.price),
                     "crossed_out": "unknown" if e.crossed_out is None else e.crossed_out}
                    for i, e in enumerate(shown, 1)], more=len(found) - len(shown))  # fmt: skip


def search_spending(s: Session, asked: SearchSpending) -> str:
    _range(s.desk.on, asked.first, asked.last, ahead=False)
    wanted = [tuple(words(w)) for w in asked.words]
    if not all(wanted):
        raise Refused("each word must hold letters a to z or digits; give no words to find every payment")
    first = max(asked.first, s.desk.complete_from())  # the summary counts only days the desk holds whole
    found = [(p.day, i, p) for i, p in enumerate(s.desk.past) if first <= p.day <= asked.last and p.day <= s.desk.on
             and (not wanted or any(_has(words(p.shop) + words(p.what), w) for w in wanted))]  # fmt: skip
    found = [
        p for *_, p in sorted(found, key=lambda x: (-x[0].toordinal(), x[1]))
    ]  # latest day first, then desk order: the same on both Sprites
    shown = found[:ROWS_MAX]
    total = sum((p.pesos for p in found), Decimal(0))
    r = s.add("spending", shown, (len(found), total, first, min(asked.last, s.desk.on)))
    return _out(r, [{"row": i, "day": p.day.isoformat(), "shop": p.shop[:SHOP_MAX], "what": p.what[:SHOP_MAX],
                     "pesos": str(p.pesos)} for i, p in enumerate(shown, 1)],
                summary={"payments": len(found), "pesos_in_all": str(total), "from": first.isoformat()},
                more=len(found) - len(shown))  # fmt: skip


def read_goals(s: Session, asked: ReadGoals) -> str:
    goals = list(s.desk.goals)[:ROWS_MAX]
    r = s.add("goals", goals)
    return _out(r, [{"row": i, "goal": g.title[:TEXT_MAX], "target": str(g.target), "saved": str(g.saved),
                     "percent": g.percent, "due": g.due.isoformat(), "needs_a_month": str(g.a_month),
                     "line": g.line, "short_a_month": str(g.short_a_month), "state": g.state}
                    for i, g in enumerate(goals, 1)])  # fmt: skip


def can_afford(s: Session, asked: Afford) -> str:
    read = afford.Read(kind="afford", price=asked.price, month=asked.month)
    try:
        c = afford.count(s.desk.plan, s.desk.goals, s.desk.costs, s.desk.afford_question(), read)
    except afford.NotARead as fault:
        raise Refused(str(fault)) from None
    except ValueError:
        raise Refused("the plan has no pay, so nothing can be counted") from None
    r = s.add("afford", (), c)
    return _out(r, [], summary={"verdict": c.verdict, "left": str(c.left), "after_the_price": str(c.after),
                                "through": c.until.isoformat()})  # fmt: skip


def check(reply: Reply, s: Session) -> None:
    """Refuses a reply that points at a result or row she wasn't given, at a summary that has none, or that says it
    answered with nothing to show."""
    by_n = {r.n: r for r in s.results}
    for f in reply.facts:
        r = by_n.get(f.result)
        if r is None:
            raise Refused(f"fact for result {f.result}: there is no such result")
        if f.row is None and r.kind not in ("spending", "afford"):
            raise Refused(
                f"fact for result {f.result}: only a spending or afford result has a summary; give a row"
            )
        if f.row is not None and not 1 <= f.row <= len(r.rows):
            raise Refused(f"fact for result {f.result}: it has rows 1 to {len(r.rows)}")
    if reply.kind == "answered" and not reply.facts:
        raise Refused("an answered reply needs at least one fact")
    if reply.kind != "answered" and reply.facts:
        raise Refused("only an answered reply holds facts")
    if len({(f.result, f.row) for f in reply.facts}) != len(reply.facts):
        raise Refused("each fact once")


# --- helpers -------------------------------------------------------------------------------------------------------


def _range(on: date, first: date, last: date, ahead: bool) -> None:
    if last < first or (last - first).days >= DAYS_MAX:
        raise Refused(f"first must be on or before last, and the range at most {DAYS_MAX} days")
    if first < on - timedelta(days=BACK_DAYS):
        raise Refused(f"the desk goes back {BACK_DAYS} days from today")
    if ahead and last > window_end(on):
        raise Refused("the planner can be read up to two months from today")
    if not ahead and first > on:
        raise Refused("spending can be searched up to today")


def _has(text: tuple[str, ...], wanted: tuple[str, ...]) -> bool:
    n = len(wanted)
    return any(text[i : i + n] == wanted for i in range(len(text) - n + 1))


def _price(price: Price | None) -> str | None:
    if price is None:
        return None
    text = str(price.low) if price.low == price.high else f"{price.low} to {price.high}"
    return f"about {text}" if price.guess else text


def _out(r: Result, rows: list[dict], summary: dict | None = None, more: int = 0) -> str:
    body: dict = {"result": r.n, "kind": r.kind, "rows": rows}
    if summary is not None:
        body["summary"] = summary
    if more:
        body["more_not_shown"] = more
    return json.dumps(body, ensure_ascii=False)
