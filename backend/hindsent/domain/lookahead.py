"""Looking ahead: the planner entries coming in the next two months that will cost money and have no budget line, each
with a suggested amount and the past expenses it came from (build plan, Phase 3, task 2).

The work is split the way `architecture.md` (Where the AI thinks) splits it:

1. **Plain code** picks the entries: those that start after today and on or before the same day two months on, and are
   not crossed out. It numbers them, and the past expenses, from 1, so no ID of ours reaches the rehearsal.
2. **She judges**, on the rehearsal Sprite, each entry: whether it will cost money, which budget line covers it, if any,
   and which past expenses were for the past event most like it. Her answer is fixed fields only (S20): numbers she was
   given, a line's name or none, and yes or no. `check` refuses any other answer.
3. **Plain code** works out the suggested amount: the past expenses she named, added up. With none, it is the price the
   owner typed, and with no price either, there is no amount and the owner is asked. The model never does the sum.

With her memory (Phase 5, task 1), the past expenses she is given are those around the past entries of the planner
most like the coming ones, in place of the latest 400: from a month before such an entry's first day to three days after
its last (`around`). Her memory gives only days here, never a note's text, so the slice holds what it held before. With
no memory, or nothing found, she is given the latest 400, as before.

She may also book a follow-up for an entry: a day on which to ask the owner about it (`schedule.py`). The slice tells
her how many she may still book today, the days already full and what each entry has booked, and `check` refuses a
booking that breaks a rule, so she can try again.

Entries and expenses hold text the owner, or anyone who can edit the sheet or send her email, typed. It goes to her as
JSON strings, cut to length, inside the opening message, never in the instruction (S15, S16).
"""

import calendar
import dataclasses
import json
import re
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field

from . import notes, schedule
from .budget import Line
from .planner import Event, Planner, Price
from .schedule import FollowUp

MONTHS_AHEAD = 2
MAX_COMING = 60  # entries in one look-ahead; more are left for the next day, soonest first
MAX_PAST = 400  # past expenses in one look-ahead, the latest first
BEFORE_DAYS = (
    31  # with her memory: the past expenses from this many days before a past entry like a coming one
)
AFTER_DAYS = 3  # to this many days after its last day
RECALL_TOP = 3  # the past entries her memory gives for each coming one
MAX_LIKE = 30  # past expenses she may name for one entry
TEXT_MAX = 200  # characters of an entry
SHOP_MAX = 60  # characters of a shop's name or of what was bought
_CONT = re.compile(r"\s*\((?:cont\.?|continued)\)\s*$", re.IGNORECASE)


@dataclass(frozen=True)
class Coming:
    """A planner entry in the window, as the reader read it, with its number in the slice."""

    n: int
    tab: str
    cell: str
    day: date
    last_day: date
    title: str
    price: Price | None
    crossed_out: bool | None  # None when the layout read wasn't given, so nobody knows
    booked: tuple[str, ...] = ()  # the follow-ups ("before", "after") it already has, booked or done

    @property
    def key(self) -> str:
        return schedule.entry_key(self.tab, self.cell, self.title)


@dataclass(frozen=True)
class PastExpense:
    """A payment she logged, as fixed fields. `ref` is ours (an ID in her log) and never goes to the rehearsal."""

    ref: str
    day: date
    shop: str
    what: str
    pesos: Decimal


@dataclass(frozen=True)
class Slice:
    """Everything one look-ahead sends, numbered from 1, and the text that carries it."""

    on: date
    coming: tuple[Coming, ...]
    past: tuple[PastExpense, ...]
    lines: tuple[str, ...]
    follow_ups_left: int = schedule.A_DAY  # she may book this many more today
    full_days: tuple[date, ...] = ()  # days that already hold A_DAY follow-ups

    def opening(self) -> str:
        return json.dumps(
            {
                "today": self.on.isoformat(),
                "budget_lines": list(self.lines),
                "follow_ups_left": self.follow_ups_left,
                "follow_up_days_full": [d.isoformat() for d in self.full_days],
                "coming": [
                    {
                        "n": c.n,
                        "first_day": c.day.isoformat(),
                        "last_day": c.last_day.isoformat(),
                        "entry": c.title[:TEXT_MAX],
                        "price_typed": _price(c.price),
                        "crossed_out": "unknown" if c.crossed_out is None else False,
                        "follow_ups_booked": list(c.booked),
                    }
                    for c in self.coming
                ],
                "past_expenses": [
                    {
                        "n": n,
                        "day": p.day.isoformat(),
                        "shop": p.shop[:SHOP_MAX],
                        "what": p.what[:SHOP_MAX],
                        "pesos": str(p.pesos),
                    }
                    for n, p in enumerate(self.past, 1)
                ],
            },
            ensure_ascii=False,
            indent=1,
        )


class Judged(BaseModel):
    """Her judgement of one entry."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    n: int = Field(ge=1, le=MAX_COMING)
    costs_money: bool
    line: str | None = Field(
        None, max_length=80
    )  # the budget line that covers it, by name; none when no line does
    like: list[int] = Field(
        default_factory=list, max_length=MAX_LIKE
    )  # past expenses of the most similar event
    follow_up: FollowUp | None = None  # a day to ask the owner about it


class Answer(BaseModel):
    """Her whole answer: one judgement for each entry she was given, and nothing else."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    entries: list[Judged] = Field(max_length=MAX_COMING)


class NotAnAnswer(ValueError):
    """Her answer doesn't fit the slice. The message names numbers and field names only, never text from it."""


@dataclass(frozen=True)
class Unbudgeted:
    """A coming cost with no line: the entry, the past expenses she named, and the amount plain code worked out."""

    entry: Coming
    sources: tuple[PastExpense, ...]
    suggested: Decimal | None  # in pesos; None when there is nothing to go on and the owner should be asked
    basis: str  # "past" (the sources added up), "typed" (the owner's own price) or "none"


def window_end(on: date) -> date:
    """The same day two months on, or that month's last day: from Dec 31 it is Feb 28."""
    month = on.month + MONTHS_AHEAD
    year, month = on.year + (month - 1) // 12, (month - 1) % 12 + 1
    return date(year, month, min(on.day, calendar.monthrange(year, month)[1]))


def make_slice(
    planner: Planner, lines: Sequence[Line], past: Sequence[PastExpense], on: date,
    booked: Mapping[str, Collection[str]] | None = None, left: int = schedule.A_DAY, full: Collection[date] = (),
) -> Slice:  # fmt: skip
    """The entries starting after `on` and up to two months on that aren't crossed out, soonest first, and the past
    expenses before `on`, latest first. `booked` holds the follow-ups each entry already has, by its key, `left` how
    many she may still book today and `full` the days that hold their cap."""
    booked = booked or {}
    end = window_end(on)
    picked = sorted(
        (e for e in joined(planner.events) if on < e.day <= end and e.crossed_out is not True),
        key=lambda e: (e.day, e.tab, e.cell, e.title),
    )[:MAX_COMING]
    coming = tuple(Coming(n, e.tab, e.cell, e.day, e.last_day, e.title, e.price, e.crossed_out,
                          tuple(sorted(booked.get(schedule.entry_key(e.tab, e.cell, e.title), ()))))
                   for n, e in enumerate(picked, 1))  # fmt: skip
    before = sorted((p for p in past if p.day < on), key=lambda p: (p.day, p.ref), reverse=True)[:MAX_PAST]
    days = tuple(sorted(d for d in set(full) if d > on))
    return Slice(
        on, coming, tuple(before), tuple(line.name for line in lines), max(0, min(left, schedule.A_DAY)), days
    )


def around(the_slice: Slice, past: Sequence[PastExpense], spans: Collection[tuple[date, date]]) -> Slice:
    """The slice with, in place of its past expenses, those before its day from BEFORE_DAYS before the first day of a
    past entry in `spans` (first and last days) to AFTER_DAYS after its last, latest first. With none of them, the
    slice as it was."""
    near = [
        p
        for p in past
        if p.day < the_slice.on
        and any(
            first - timedelta(days=BEFORE_DAYS) <= p.day <= last + timedelta(days=AFTER_DAYS)
            for first, last in spans
        )
    ]
    if not near:
        return the_slice
    near.sort(key=lambda p: (p.day, p.ref), reverse=True)
    return dataclasses.replace(the_slice, past=tuple(near[:MAX_PAST]))


def joined(events: Sequence[Event]) -> list[Event]:
    """An entry that runs past a week's or a month's end is typed again after it as "... (cont.)". Each such piece is
    joined to the entry it goes on from, the one of the same name that ends within a week before it, which then lasts
    to the piece's last day; so a trip is one entry, starting on its first day. A piece with nothing to go on from stays
    as it is."""
    out = sorted(events, key=lambda e: (e.day, e.tab, e.cell))
    for piece in [e for e in out if _CONT.search(e.title)]:
        name = _CONT.sub("", piece.title)
        head = next(
            (e for e in reversed(out) if e is not piece and e.title == name and 0 <= (piece.day - e.last_day).days <= 7
             and e.day < piece.day),
            None,
        )  # fmt: skip
        if head is None:
            continue
        out[out.index(head)] = dataclasses.replace(head, last_day=max(head.last_day, piece.last_day))
        out.remove(piece)
    return out


def check(answer: Answer, the_slice: Slice) -> None:
    """Refuses an answer that skips an entry, judges one twice or one it wasn't given, names a line that isn't one, a
    past expense it wasn't given, or a follow-up that breaks a rule of `schedule.py` or the cap."""
    numbers = [j.n for j in answer.entries]
    wanted = [c.n for c in the_slice.coming]
    if sorted(numbers) != wanted:
        missing = sorted(set(wanted) - set(numbers))
        extra = sorted(n for n in set(numbers) if numbers.count(n) > 1 or n not in wanted)
        raise NotAnAnswer(f"every entry once: missing {missing[:10]}, twice or not given {extra[:10]}")
    names = set(the_slice.lines)
    for j in answer.entries:
        if j.line is not None and j.line not in names:
            raise NotAnAnswer(f"entry {j.n}: the line isn't one of the budget_lines")
        if any(not 1 <= p <= len(the_slice.past) for p in j.like) or len(set(j.like)) != len(j.like):
            raise NotAnAnswer(f"entry {j.n}: like holds a number that isn't a past expense, or one twice")
    booking = [j for j in answer.entries if j.follow_up is not None]
    if len(booking) > the_slice.follow_ups_left:
        raise NotAnAnswer(f"{len(booking)} follow-ups, but follow_ups_left is {the_slice.follow_ups_left}")
    by_n, window = {c.n: c for c in the_slice.coming}, window_end(the_slice.on)
    for j in booking:
        entry, f = by_n[j.n], j.follow_up
        why = schedule.fault(f, the_slice.on, window, entry.day, entry.last_day)
        if why is None and f.on in the_slice.full_days:
            why = "its day is in follow_up_days_full"
        if why is None and f.ask in entry.booked:
            why = "the entry already has that follow-up"
        if why:
            raise NotAnAnswer(f"entry {j.n}: follow_up not booked: {why}")


def unbudgeted(answer: Answer, the_slice: Slice) -> list[Unbudgeted]:
    """The entries she judged to cost money with no line, soonest first, each with its suggested amount."""
    check(answer, the_slice)
    by_n = {c.n: c for c in the_slice.coming}
    out = []
    for j in sorted(answer.entries, key=lambda j: j.n):
        if not j.costs_money or j.line is not None:
            continue
        entry, sources = by_n[j.n], tuple(the_slice.past[p - 1] for p in sorted(j.like))
        if sources:
            out.append(Unbudgeted(entry, sources, sum((s.pesos for s in sources), Decimal(0)), "past"))
        elif entry.price:
            out.append(Unbudgeted(entry, (), entry.price.high, "typed"))
        else:
            out.append(Unbudgeted(entry, (), None, "none"))
    return out


def _price(price: Price | None) -> str | None:
    if price is None:
        return None
    text = str(price.low) if price.low == price.high else f"{price.low} to {price.high}"
    return f"about {text}" if price.guess else text


def to_json(the_slice: Slice) -> str:
    """What the main Sprite writes for the rehearsal: what the opening holds and no more. No ref of ours, and no tab or
    cell, goes with it: the main Sprite keeps its own slice and reads her answer by number. Each entry's words and each
    past expense's shop and what were typed by someone, so a card or account number in them is masked, and one that
    holds a code or a password is held back whole (`notes.shown`, safety promise 14)."""
    return json.dumps(
        {
            "on": the_slice.on.isoformat(),
            "lines": list(the_slice.lines),
            "coming": [
                {"n": c.n, "day": c.day.isoformat(), "last_day": c.last_day.isoformat(), "title": notes.shown(c.title),
                 "price": None if c.price is None else [str(c.price.low), str(c.price.high), c.price.guess],
                 "crossed_out": c.crossed_out, "booked": list(c.booked)}
                for c in the_slice.coming
            ],
            "follow_ups_left": the_slice.follow_ups_left,
            "full_days": [d.isoformat() for d in the_slice.full_days],
            "past": [{"day": p.day.isoformat(), "shop": notes.shown(p.shop), "what": notes.shown(p.what),
                      "pesos": str(p.pesos)}
                     for p in the_slice.past],
        },
        ensure_ascii=False,
    )  # fmt: skip


def from_json(text: str) -> Slice:
    data = json.loads(text)
    coming = tuple(
        Coming(
            n=c["n"], tab="", cell="", day=date.fromisoformat(c["day"]), last_day=date.fromisoformat(c["last_day"]),
            title=c["title"], crossed_out=c["crossed_out"], booked=tuple(c["booked"]),
            price=None if c["price"] is None else Price(Decimal(c["price"][0]), Decimal(c["price"][1]), c["price"][2]),
        )
        for c in data["coming"]
    )  # fmt: skip
    past = tuple(
        PastExpense(f"e{n}", date.fromisoformat(p["day"]), p["shop"], p["what"], Decimal(p["pesos"]))
        for n, p in enumerate(data["past"], 1)
    )
    return Slice(
        date.fromisoformat(data["on"]),
        coming,
        past,
        tuple(data["lines"]),
        data["follow_ups_left"],
        tuple(date.fromisoformat(d) for d in data["full_days"]),
    )
