"""How a month ended, and the decisions that led to it (build plan, Phase 7, task 5; docs/architecture.md, How a month
ended). Plain code only: no model, no sheet, no database here.

A month's outcome comes late. Receipts for its last days are logged the next morning, and some take longer, so a month
is settled once, by the first daily run on or after the SETTLE_DAY of the month after (`due`). It is counted the way
`standing.py` counts a month, with one difference: each line's planned amount is the one the last run *in* the month
counted it against (`month_standing`, kept for her site), so a line the owner changes in the new month doesn't change
the old one. What was spent is every row of her tab in the month as Sheets holds it when the month is settled, late
receipts included. A row of her tab that can't be read leaves the month waiting, since it could be any month's (S23);
a month whose last count was unsure is settled as unsure, with no line.

Each line, and the month itself for what went on no line, is linked by ID to what led to it:

    logged     an expense she logged on the line in the month: the receipt in the row's From cell, as `expenses` has it
    corrected  a change the owner made to one of those expenses, or to the line's monthly amount while the month ran
    suggested  her look-ahead's last judgement of a planner entry starting in the month: the line she said covers it,
               or, on the month itself, the amount plain code suggested for it with no line

Rows that aren't one of her receipts are the owner's own, and are counted, not linked. Each line also gets a
`month_end` note in her own namespace (notes.py), which her memory can search: plain code's counts, never her words.
"""

import hashlib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, time

from . import notes
from .receipts import MANILA

SETTLE_DAY = 3  # a month is settled by the first run on or after this day of the month after
MONTHS_A_RUN = (
    12  # months one run settles, the oldest first; a Sprite asleep for longer catches up on the next runs
)
LINKS_A_LINE = 500  # links of one kind kept for one line; the rest are counted


@dataclass(frozen=True)
class Row:
    """A row of her tab as the month end needs it: the day, the pesos in centavos, the line as typed, the receipt in
    its From cell as typed ("" for none) and the row it sits on."""

    day: date
    centavos: int
    line: str
    source: str
    row: int


@dataclass(frozen=True)
class Logged:
    """One of her expenses, as `expenses` holds it: its ID, and when she logged it."""

    id: str
    logged_at: datetime


@dataclass(frozen=True)
class Correction:
    """A change the owner made: to one of her expenses (`expense_id`), or to a budget line (`line`), and when the run
    saw it."""

    id: str
    expense_id: str | None
    line: str | None
    seen_at: datetime


@dataclass(frozen=True)
class Judged:
    """Her look-ahead's last judgement of a planner entry: its key, its first day, and the line she said covers it."""

    key: str
    first: date
    line: str | None


@dataclass(frozen=True)
class Planned:
    """The month's plan as its last count kept it: each line's name and monthly amount in centavos, the pay, when it
    was counted and by which run. `lines` is empty for a month that was unsure."""

    month: date
    lines: tuple[tuple[str, int], ...]
    pay: int | None
    unsure: bool
    counted_at: datetime
    counted_job: str | None


@dataclass(frozen=True)
class EndLine:
    position: int  # from 1 in the plan's order; 0 is the month itself, for what went on no line
    line: str | None
    planned: int | None  # centavos; None for the month itself
    spent: int
    rows: int
    typed: int  # rows that aren't one of her receipts
    late: int  # her receipts logged after the month ended
    logged: tuple[str, ...] = ()
    corrected: tuple[str, ...] = ()
    suggested: tuple[str, ...] = ()
    note: notes.Note | None = None
    cut: int = 0  # links left out past LINKS_A_LINE

    @property
    def over(self) -> bool:
        return self.planned is not None and self.spent > self.planned


@dataclass(frozen=True)
class MonthEnd:
    month: date
    verdict: str  # in_budget, over or unsure
    pay: int | None
    lines: tuple[EndLine, ...]  # the plan's lines in order, then the month itself (position 0)
    counted_at: datetime
    counted_job: str | None

    @property
    def no_line(self) -> EndLine:
        return next(x for x in self.lines if x.position == 0)

    @property
    def planned_lines(self) -> tuple[EndLine, ...]:
        return tuple(x for x in self.lines if x.position)


def month_after(month: date) -> date:
    return date(month.year + month.month // 12, month.month % 12 + 1, 1)


def ended_at(month: date) -> datetime:
    """Midnight in Manila at the end of the month."""
    return datetime.combine(month_after(month), time(0), MANILA)


def due(counted: Sequence[date], settled: Sequence[date], now: datetime) -> list[date]:
    """The months with a count from inside them that aren't settled yet and are SETTLE_DAY days into the next, the
    oldest first, at most MONTHS_A_RUN."""
    if now.tzinfo is None:
        raise ValueError("a time without a time zone")
    today, done = now.astimezone(MANILA).date(), set(settled)
    ready = [m for m in counted if m not in done and today >= month_after(m).replace(day=SETTLE_DAY)]
    return sorted(set(ready))[:MONTHS_A_RUN]


def settle(
    planned: Planned, rows: Sequence[Row], unread: int, expenses: Mapping[str, Logged],
    corrections: Sequence[Correction], judged: Sequence[Judged], now: datetime,
) -> MonthEnd | None:  # fmt: skip
    """How the month ended, each line linked to what led to it. None when a row of her tab couldn't be read
    (`unread`): the month waits for the next run. `expenses` are hers by the receipt in a row's From cell."""
    if now.tzinfo is None:
        raise ValueError("a time without a time zone")
    if unread:
        return None
    month = planned.month.replace(day=1)
    first, end = datetime.combine(month, time(0), MANILA), ended_at(month)
    in_month = [r for r in rows if month <= r.day < month_after(month)]
    if planned.unsure or not planned.lines:
        rows_all = _tally(in_month, expenses, end)
        whole = EndLine(0, None, None, sum(r.centavos for r in in_month), *rows_all)
        return MonthEnd(month, "unsure", planned.pay, (whole,), planned.counted_at, planned.counted_job)

    keys: dict[str, int] = {}
    for n, (name, _) in enumerate(planned.lines, 1):
        keys.setdefault(name.strip().lower(), n)  # matched as the sheet's SUMIFS does; the first of two alike
    by_position: dict[int, list[Row]] = {n: [] for n in range(len(planned.lines) + 1)}
    for r in in_month:
        by_position[keys.get(r.line.strip().lower(), 0)].append(r)
    fixes_of = {}
    for c in corrections:
        if c.expense_id is not None:
            fixes_of.setdefault(c.expense_id, []).append(c.id)
    lines = []
    for n in range(1, len(planned.lines) + 1):
        name, amount = planned.lines[n - 1]
        mine = by_position[n]
        logged = _logged(mine, expenses)
        corrected = sorted({k for e in logged for k in fixes_of.get(e, ())} | {
            c.id for c in corrections
            if c.expense_id is None and c.line is not None and c.line.strip().lower() == name.strip().lower()
            and first <= c.seen_at <= planned.counted_at
        })  # fmt: skip
        suggested = sorted(j.key for j in judged if _in(j.first, month) and j.line is not None
                           and j.line.strip().lower() == name.strip().lower())  # fmt: skip
        spent = sum(r.centavos for r in mine)
        lines.append(_capped(EndLine(n, name, amount, spent, *_tally(mine, expenses, end), tuple(logged),
                                     tuple(corrected), tuple(suggested), _note(month, name, amount, spent, now))))  # fmt: skip
    rest = by_position[0]
    logged = _logged(rest, expenses)
    corrected = sorted({k for e in logged for k in fixes_of.get(e, ())})
    covered = {name.strip().lower() for name, _ in planned.lines}
    suggested = sorted(j.key for j in judged if _in(j.first, month)
                       and (j.line is None or j.line.strip().lower() not in covered))  # fmt: skip
    lines.append(_capped(EndLine(0, None, None, sum(r.centavos for r in rest), *_tally(rest, expenses, end),
                                 tuple(logged), tuple(corrected), tuple(suggested))))  # fmt: skip
    over = any(x.over for x in lines) or lines[-1].spent > 0
    return MonthEnd(month, "over" if over else "in_budget", planned.pay, tuple(lines), planned.counted_at,
                    planned.counted_job)  # fmt: skip


def _in(day: date, month: date) -> bool:
    return month <= day < month_after(month)


def _tally(rows: Sequence[Row], expenses: Mapping[str, Logged], end: datetime) -> tuple[int, int, int]:
    """The rows, those that aren't one of her receipts, and her receipts logged after the month ended."""
    hers = [expenses.get(r.source) for r in rows]
    typed = sum(1 for e in hers if e is None)
    late = sum(1 for e in hers if e is not None and e.logged_at >= end)
    return len(rows), typed, late


def _logged(rows: Sequence[Row], expenses: Mapping[str, Logged]) -> list[str]:
    """Her expenses behind the rows, each once, in the tab's order."""
    out: list[str] = []
    for r in rows:
        e = expenses.get(r.source)
        if e is not None and e.id not in out:
            out.append(e.id)
    return out


def _capped(x: EndLine) -> EndLine:
    cut = sum(max(0, len(links) - LINKS_A_LINE) for links in (x.logged, x.corrected, x.suggested))
    if not cut:
        return x
    return EndLine(x.position, x.line, x.planned, x.spent, x.rows, x.typed, x.late, x.logged[:LINKS_A_LINE],
                   x.corrected[:LINKS_A_LINE], x.suggested[:LINKS_A_LINE], x.note, cut)  # fmt: skip


def note_source(month: date, line: str) -> str:
    """A month and a line, as a note's source: the same line in the same month gives the same note."""
    digest = hashlib.sha256(line.strip().lower().encode()).hexdigest()[:16]
    return f"me:{month:%Y-%m}:{digest}"


def _note(month: date, line: str, planned: int, spent: int, now: datetime) -> notes.Note | None:
    """Her note about the line: plain code's counts. None when it can't be one: a negative amount, such as refunds
    beyond what was spent, or a line name that holds a code, a password or a long number."""
    try:
        return notes.make("month_end", line, {"month": f"{month:%Y-%m}", "planned": planned, "spent": spent},
                          "outcome", note_source(month, line), now)  # fmt: skip
    except notes.NotANote:
        return None
