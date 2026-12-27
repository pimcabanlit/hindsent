"""The owner's corrections, as plain code finds them (build plan, Phase 5, task 2; docs/architecture.md, Corrections).

Plain code only: no network, no database, no model. Two kinds of change are the owner's to teach her by:

- **A row she logged.** Each row she wrote has its hash in `log_writes`. A row whose cells no longer hash the same was
  changed by the owner. Compared with her expense in `expenses`, a new line or a new amount is a correction: the line
  must be one of the plan's (in any case of letters, kept as the plan writes it), and the amount must be in the same
  currency. A row the owner emptied, or one that now holds another receipt, another currency, a line the plan doesn't
  have, or only another day, shop or words, teaches nothing she could apply, and is counted, never noted.
- **A budget line.** The plan's lines and their monthly amounts are kept from one run to the next (`plan_seen`). A line
  whose amount changed, a new line or a line gone is a correction, read only by the same map as the last time, and only
  when the plan was read whole: a plan with a problem in it changes nothing (S23). More than LINE_CHANGES_MAX at once is
  a new plan, not a correction, and is kept as the new start with no note.

Each correction becomes notes in fixed fields (`notes.py`): `shop_line` and `shop_amount` for a row, keyed by the
expense, so a second change to the same row updates its note; `line_amount` for a budget line, keyed by the correction.
The notes are made at once, without a reason, so the next receipt from that shop is read with them. The owner's reason
comes later, from her question (`services/corrections.py`), and is added to the same notes.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Literal

from . import logbook, notes
from .notes import Held, NotANote, Note

ROWS_A_RUN = 50  # row corrections one run records; the rest wait for the next run
LINE_CHANGES_MAX = 10  # budget line changes in one run; more is a new plan
ASKS_WAITING_MAX = (
    3  # her questions about corrections waiting at once; past it a correction is noted, not asked
)
ASK_ROW, ASK_LINE = "ask_why_row", "ask_why_line"  # the check-ins' kinds
ABOUT = "correction"  # what the check-in is about: a row of `corrections`

# What a changed row can be, when it teaches nothing she could apply
Skipped = Literal["cleared", "unreadable", "moved", "currency", "off_line", "off_plan", "other"]


@dataclass(frozen=True)
class Logged:
    """One expense she logged, as `expenses` holds it, and where her row for it is, with its hash as she wrote it."""

    expense_id: str
    receipt: str  # the receipt's Gmail ID, as her row's From column holds it
    paid_on: date
    shop: str
    line: str | None
    amount: int  # centavos of `currency`
    currency: str
    row: int  # the row of her tab, from 2
    hash: str  # logbook.fingerprint of the row she wrote


@dataclass(frozen=True)
class RowChange:
    """A row the owner changed in a way she can learn from. `line` is (was, now), `amount` (was, now) in centavos."""

    expense_id: str
    shop: str
    paid_on: date
    row_hash: str  # logbook.fingerprint of the row as the owner left it
    currency: str
    line: tuple[str | None, str] | None = None
    amount: tuple[int, int] | None = None

    @property
    def what(self) -> str:
        return "line_and_amount" if self.line and self.amount else "line" if self.line else "amount"


@dataclass(frozen=True)
class LineChange:
    """A budget line the owner changed: its monthly amount was and now, in centavos; None for added or removed."""

    line: str
    was: int | None
    now: int | None

    @property
    def what(self) -> str:
        return "added" if self.was is None else "removed" if self.now is None else "monthly"


def compare(logged: Logged, row: Sequence[object], lines: Sequence[str]) -> RowChange | Skipped | None:
    """What the owner did to her row: None when it holds what she wrote, a RowChange she can learn from, or the word
    for a change she can't. Read leniently: the owner may change the amount and leave the pesos as they were."""
    row = list(row) + [""] * (logbook.COLUMNS - len(row))
    hashed = logbook.fingerprint(row)
    if hashed == logged.hash:
        return None
    if logbook.is_empty(row):
        return "cleared"
    _, _, _, amount, currency, _, line, source = row[: logbook.COLUMNS]
    if not all(isinstance(v, str) for v in (currency, line, source)) or not _number(amount):
        return "unreadable"
    if source != logged.receipt:
        return "moved"
    if currency != logged.currency:
        return "currency"
    centavos = _centavos(amount)
    if centavos is None:
        return "unreadable"
    line_change: tuple[str | None, str] | None = None
    line_word: Skipped | None = None
    if line.strip().casefold() != (logged.line or "").casefold():
        if not line.strip():
            line_word = "off_line"
        else:
            named = plan_line(line, lines)
            if named is None:
                line_word = "off_plan"
            elif named != logged.line:
                line_change = (logged.line, named)
    amount_change = (logged.amount, centavos) if centavos != logged.amount else None
    if line_change is None and amount_change is None:
        return line_word or "other"
    return RowChange(
        logged.expense_id, logged.shop, logged.paid_on, hashed, logged.currency, line_change, amount_change
    )


def plan_line(typed: str, lines: Sequence[str]) -> str | None:
    """The plan's own name for a line the owner typed, in any case of letters and with spaces around it; None when the
    plan has no such line, or has two that only differ in case."""
    found = [name for name in lines if name.casefold() == typed.strip().casefold()]
    return found[0] if len(found) == 1 else None


def row_notes(change: RowChange, now: datetime, why: str = "") -> list[Note]:
    """Her notes for a row the owner changed: the line and the amount, each keyed by the expense. Raises Held when
    one would hold a code, a password or a long number, and NotANote when it is out of shape."""
    made = []
    if change.line is not None:
        was, line = change.line
        made.append(
            notes.make("shop_line", change.shop, {"line": line, "was": was, "why": why}, "correction",
                       change.expense_id, now)
        )  # fmt: skip
    if change.amount is not None:
        was_c, now_c = change.amount
        made.append(
            notes.make("shop_amount", change.shop,
                       {"was": was_c, "now": now_c, "currency": change.currency, "why": why}, "correction",
                       change.expense_id, now)
        )  # fmt: skip
    return made


def line_note(change: LineChange, correction_id: str, now: datetime, why: str = "") -> Note:
    return notes.make(
        "line_amount", change.line, {"was": change.was, "now": change.now, "why": why}, "correction",
        correction_id, now,
    )  # fmt: skip


def with_why(note: Note, why: str, now: datetime) -> Note:
    """The same note, made again with the owner's reason. Raises Held for a reason that holds a code, a password or a
    long number, and NotANote for one too long."""
    if len(why) > notes.WHY_MAX:
        raise NotANote("a reason too long")
    fields = note.fields.model_dump() | {"why": notes.plain(why, notes.WHY_MAX)}
    return notes.make(note.kind, note.subject, fields, note.source, note.source_id, now)


def amounts(lines: Sequence[tuple[str, Decimal]]) -> dict[str, int] | None:
    """Each line's monthly amount in centavos, by its name; None when two lines share a name, so a change can't be
    told from a move."""
    out: dict[str, int] = {}
    for name, monthly in lines:
        if name in out:
            return None
        out[name] = int((monthly * 100).to_integral_value())
    return out


def plan_changes(before: Mapping[str, int], now: Mapping[str, int]) -> list[LineChange] | None:
    """The lines whose monthly amount changed, then the lines added, then the lines gone, each in name order; None
    for more than LINE_CHANGES_MAX, which is a new plan rather than a correction."""
    changed = [
        LineChange(n, before[n], now[n]) for n in sorted(before.keys() & now.keys()) if before[n] != now[n]
    ]
    added = [LineChange(n, None, now[n]) for n in sorted(now.keys() - before.keys())]
    gone = [LineChange(n, before[n], None) for n in sorted(before.keys() - now.keys())]
    out = changed + added + gone
    return None if len(out) > LINE_CHANGES_MAX else out


def _number(value: object) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool)


def _centavos(value: float) -> int | None:
    try:
        number = Decimal(repr(value) if isinstance(value, float) else value)
    except InvalidOperation:
        return None
    if (
        not number.is_finite()
        or not 0 < number < logbook.AMOUNT_MAX
        or number != number.quantize(Decimal("0.01"))
    ):
        return None
    return int(number * 100)


__all__ = [
    "ASKS_WAITING_MAX", "ASK_LINE", "ASK_ROW", "Held", "LineChange", "Logged", "NotANote", "RowChange", "compare",
    "line_note", "plan_changes", "row_notes", "with_why",
]  # fmt: skip
