"""The daily run's overnight work after her log (docs/architecture.md, Overnight, then the 8 AM note; build plan, Phase
4, task 5). On the main Sprite only, called by `services/wake.py` inside the lock on her log.

- **The planner,** read whole with both reads: the values, and the layout for merges and crossed-out text (Spike log
  14). Her follow-ups that are due are checked against it, and the look-ahead reads it.
- **The look-ahead,** once a run, on a fresh fork: the next two months of the planner, the plan's line names and her
  past expenses from her tab. Plain code checks her answer again here, books the follow-ups she asks for under the cap
  (`services/followups.py`) and adds up the suggested amounts (`lookahead.unbudgeted`). With her memory, the past
  expenses sent are those around the past entries most like the coming ones (`like_before`, `lookahead.around`).
- **The note,** written last: plain code counts each field from the tables (`briefs`), and `fleur.py` says it. The
  8:00 sender (`services/note.py`) sends it; the owner's site shows it.

Counts and IDs only go to the diary, never a title, a shop or an amount.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime

from sqlalchemy import Engine

from hindsent.domain import brief as briefing
from hindsent.domain import lookahead, notes, schedule
from hindsent.domain.budget import Line
from hindsent.domain.checkins import NUDGE
from hindsent.domain.logbook import NotARow, from_sheet
from hindsent.domain.planner import Merge, Planner, read_planner
from hindsent.domain.receipts import MANILA
from hindsent.infrastructure.db.owner.repository import Briefs, Checkins, Notes
from hindsent.infrastructure.mail import SheetReader, tab_range
from hindsent.infrastructure.memory import Memory
from hindsent.services import corrections, followups, reach_out
from hindsent.services import memory as remember

RANGES_A_CALL = 20  # as SheetReader.values and .layout take


def planner(sheets: SheetReader) -> Planner | None:
    """The owner's planner as typed and as laid out, or None when the settings name none. An error stops the step."""
    if not sheets.has("planner"):
        return None
    names = sheets.tabs("planner")
    values, merges, struck = {}, {}, {}
    for start in range(0, len(names), RANGES_A_CALL):
        part = names[start : start + RANGES_A_CALL]
        for name, rows in zip(part, sheets.values("planner", [tab_range(n) for n in part]), strict=True):
            values[name] = rows
        for name, (merged, crossed) in sheets.layout("planner", part).items():
            merges[name] = [Merge.from_sheets(m) for m in merged]
            struck[name] = crossed
    return read_planner(values, merges, struck)


def past(tab: Sequence[Sequence[object]]) -> tuple[list[lookahead.PastExpense], int]:
    """Her expenses from her tab as Sheets holds it, heading first, as the look-ahead takes them, and how many rows
    couldn't be read as hers. A row the owner cleared is empty, and is no expense."""
    out, unread = [], 0
    for n, row in enumerate(tab[1:], 2):
        if not any(c not in ("", None) for c in row):
            continue
        try:
            r = from_sheet(row)
        except NotARow:
            unread += 1
            continue
        if r.pesos is None:  # another currency with no rate: no amount to add up
            continue
        out.append(lookahead.PastExpense(f"r{n}", r.day, r.shop, r.what, r.pesos))
    return out, unread


def make_slice(engine: Engine, the_planner: Planner, lines: Sequence[Line], past_expenses, now: datetime):
    booked, left, full = followups.taken(engine, now)
    return lookahead.make_slice(
        the_planner, lines, past_expenses, now.astimezone(MANILA).date(), booked, left, full
    )


@dataclass(frozen=True)
class Recalled:
    """The days of the past planner entries her memory found like the coming ones, and how many it was asked about."""

    spans: frozenset[tuple[date, date]]  # each one's first and last day
    searched: int  # coming entries searched for
    held: int  # coming entries not searched for: their text holds a code, a password or a long number
    found: int  # past entries found, each once


def like_before(engine: Engine, memory: Memory, the_slice: lookahead.Slice, now: datetime) -> Recalled:
    """For each coming entry, the past entries of the planner most like it, from before the slice's day, as her notes
    hold them. Only the entry's words are searched for, and only planner notes are found. A fault stops the step
    (`MemoryFault`)."""
    book, spans, found, searched, held = Notes(engine), set(), set(), 0, 0
    for c in the_slice.coming:
        text = notes.plain(c.title, notes.SUBJECT_MAX)
        if not text or notes.sensitive(c.title):
            held += 1
            continue
        searched += 1
        for n in remember.recall(book, memory, "owner", text, lookahead.RECALL_TOP, now,
                                 kinds=("planner_entry",), before=the_slice.on):  # fmt: skip
            spans.add((n.fields.first, n.fields.last))
            found.add(n.id)
    return Recalled(frozenset(spans), searched, held, len(found))


def asks(engine: Engine, the_planner: Planner | None, now: datetime) -> list[briefing.Ask]:
    """Her questions waiting by now, nudges aside, the oldest first, each with its planner entry when it can be found."""
    entries = None if the_planner is None else followups.entries_of(the_planner)
    out = []
    for checkin, kind, about, about_id in Checkins(engine).waiting(now):
        if kind == NUDGE:
            continue
        if about == corrections.ABOUT:  # one of her questions about the owner's corrections
            out.append(corrections.ask(engine, checkin, kind, about_id))
            continue
        entry = entries.get(about_id) if entries is not None and about == schedule.ABOUT else None
        if entry is None:
            out.append(briefing.Ask(checkin, kind))
        else:
            out.append(briefing.Ask(checkin, kind, entry.title, entry.day, entry.last_day))
    return out


def write_note(
    engine: Engine,
    now: datetime,
    job_id: str,
    outcome: str,
    trouble: str | None,
    coming: list[lookahead.Unbudgeted] | None,
    the_planner: Planner | None,
) -> briefing.Brief:
    """The morning's note, counted from the tables now. `coming` is None when the look-ahead didn't run."""
    day, notes = now.astimezone(MANILA).date(), Briefs(engine)
    since = notes.since(notes.last_made_before(day), now)
    waiting = asks(engine, the_planner, now)
    nudge = reach_out.nudge_today(engine, now)
    named = tuple(
        briefing.Coming(u.entry.title, u.entry.day, u.entry.last_day, briefing.centavos(u.suggested), u.basis)
        for u in (coming or [])[: briefing.COMING_MAX]
    )
    made = briefing.Brief(
        day=day, outcome=outcome, trouble=trouble, logged=since.logged, centavos=since.pesos,
        foreign=since.foreign, not_logged=since.not_logged, looked_ahead=coming is not None,
        coming=len(coming or []), coming_named=named, asks=len(waiting),
        asks_named=tuple(waiting[: briefing.ASKS_MAX]), nudge_days=None if nudge is None else nudge[0],
        job_id=job_id,
    )  # fmt: skip
    notes.keep(day, now, **made.fields())
    return made
