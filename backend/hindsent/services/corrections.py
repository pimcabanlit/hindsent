"""The owner's corrections: found, noted, asked about, and read back on the next receipts (build plan, Phase 5, task 2;
docs/architecture.md, Corrections; the rules in domain/corrections.py). On the main Sprite only.

- **Find** (`step`, inside the lock on her log, before she reads the day's receipts). Her whole tab is read once. Each
  row she wrote that no longer holds what she wrote is compared with her expense; each budget line is compared with
  the plan as the last run read it. A change she can learn from becomes notes at once, so the next receipt from that
  shop is read with them, and is recorded in `corrections`, once.
- **Ask why.** Each correction gets one question, a check-in the 8 AM note carries, unless a question about the same
  shop or line already waits, or ASKS_WAITING_MAX questions about corrections wait. A correction with no question is
  still noted.
- **The answer** (`answer`): the owner's reason is added to the same notes, and the question is cleared everywhere. A
  reason that holds a code, a password or a long number is refused, and nothing changes.
- **Read back.** A line the owner gave a shop is applied by plain code (`on_lines`): after she reads a task, each
  expense whose shop, word for word, is a shop the owner moved to a plan line goes on that line, the newest note
  first. Her task is sent as it would be with no note, as a note in her task also changed how she read other emails
  (docs/practice-test.md, A correction on set A). An amount the owner changed needs reading, so those notes go to her
  (`remembered`): for each receipt, the ones whose shop has every one of its words in that email, as quoted data
  (`receipts.Remembered`). Plain code still checks her reading against the email, so a note can never log an amount
  or a shop the email doesn't hold. Both matches are plain code's, from `notes` in owner.db, with no call to the index.

Nothing here reads an email or makes a note from one: a note's shop is the one she logged, and its line, amount and
reason are the owner's. What it gives back is counts and IDs.

    python -m hindsent.services.corrections questions          her questions about corrections waiting: IDs and kinds
    python -m hindsent.services.corrections answer ID [WHY]    the owner's answer to one, with or without a reason
"""

import argparse
import re
import sys
import unicodedata
import uuid
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime

from sqlalchemy import Engine

from hindsent.core.settings import Settings
from hindsent.domain import brief as briefing
from hindsent.domain import corrections, notes
from hindsent.domain.budget import Plan
from hindsent.domain.corrections import ABOUT, ASK_LINE, ASK_ROW, ASKS_WAITING_MAX, Held, NotANote
from hindsent.domain.receipts import NOTES_A_RECEIPT, Readings, Receipt, Remembered
from hindsent.infrastructure.db.engine import open_db
from hindsent.infrastructure.db.owner.migrate import owner_db, upgrade_owner
from hindsent.infrastructure.db.owner.repository import Checkins, Corrections, Full, Notes

SHOP_KINDS = ("shop_line", "shop_amount")
GIVEN_KINDS = ("shop_amount",)  # the notes that go to her task; a line is plain code's (on_lines)
KINDS = (ASK_ROW, ASK_LINE)


@dataclass
class Corrected:
    """What the step did, for the daily run's diary: counts, and the corrections and questions by ID."""

    counts: Counter = field(default_factory=Counter)
    ids: list[str] = field(default_factory=list)


def step(
    engine: Engine, tab: Sequence[Sequence[object]], plan: Plan, basis: str | None, now: datetime, job_id: str
) -> Corrected:
    """Finds the owner's corrections since the last run. `tab` is her whole tab as Sheets holds it now, heading first,
    so this step holds no way to write to a sheet. `plan` is the plan as this run read it, by the confirmed map
    `basis` (its ID, or "layout"), None when it wasn't read by one."""
    if now.tzinfo is None:
        raise ValueError("a time without a time zone")
    done = Corrected()
    lines = [line.name for line in plan.lines]
    _rows(engine, tab, lines, now, job_id, done)
    _plan(engine, plan, basis, now, job_id, done)
    return done


def _rows(engine, tab, lines, now, job_id, done: Corrected) -> None:
    book, counts = Corrections(engine), done.counts
    seen = book.seen()
    for logged in book.logged():
        row = list(tab[logged.row - 1]) if logged.row <= len(tab) else []
        found = corrections.compare(logged, row, lines)
        if found is None:
            continue
        if isinstance(found, str):
            counts[f"rows_{found}"] += 1
            continue
        if (found.expense_id, found.row_hash) in seen:
            continue
        if counts["rows_corrected"] >= corrections.ROWS_A_RUN:
            counts["rows_waiting"] += 1  # the next run gets to it
            continue
        try:
            made = corrections.row_notes(found, now)
        except Held:
            counts["rows_held"] += 1
            continue
        except NotANote:
            counts["rows_out_of_shape"] += 1
            continue
        if not _keep(engine, made, counts):
            continue
        _record(engine, done, "expense", found.shop, found.what, now, job_id, ASK_ROW,
                expense_id=found.expense_id, row_hash=found.row_hash)  # fmt: skip
        seen.add((found.expense_id, found.row_hash))
        counts["rows_corrected"] += 1


def _plan(engine, plan: Plan, basis: str | None, now, job_id, done: Corrected) -> None:
    """A plan with a problem, read by no map, or with two lines of one name changes nothing (S23)."""
    counts, book = done.counts, Corrections(engine)
    amounts = corrections.amounts([(line.name, line.monthly) for line in plan.lines])
    if basis is None or plan.problems or not plan.lines or amounts is None:
        counts["plan_unsure"] = 1
        return
    before_basis, before = book.plan_seen()
    if before_basis != basis or not before:  # the first plan, or one read by another map: a new start
        book.keep_plan(basis, amounts, now)
        counts["plan_started"] = 1
        return
    changes = corrections.plan_changes(before, amounts)
    if changes is None:
        book.keep_plan(basis, amounts, now)
        counts["plan_rewritten"] = 1
        return
    for change in changes:
        correction_id = f"k_{uuid.uuid4().hex[:20]}"
        try:
            note = corrections.line_note(change, correction_id, now)
        except Held:
            counts["lines_held"] += 1
            continue
        except NotANote:
            counts["lines_out_of_shape"] += 1
            continue
        if not _keep(engine, [note], counts):
            continue
        _record(engine, done, "plan_line", change.line, change.what, now, job_id, ASK_LINE,
                correction_id=correction_id)  # fmt: skip
        counts["lines_corrected"] += 1
    book.keep_plan(basis, amounts, now)


def _keep(engine, made: Sequence[notes.Note], counts: Counter) -> bool:
    try:
        added, changed = Notes(engine).add(made)
    except Full:
        counts["correction_notes_full"] += 1
        return False
    counts["notes_corrected"] += len(added) + len(changed)
    return True


def _record(
    engine, done: Corrected, about, subject, what, now, job_id, kind, correction_id=None, **row
) -> None:
    book, quiet = Corrections(engine), Checkins(engine)
    ask = kind
    if quiet.waiting_of(KINDS) >= ASKS_WAITING_MAX or book.asked_about([subject]):
        ask = None
        done.counts["not_asked"] += 1
    made = book.record(about, subject, what, now, job_id, ask=ask, correction_id=correction_id, **row)
    if made is None:
        return
    correction, checkin = made
    done.ids.append(correction)
    if checkin is not None:
        done.ids.append(checkin)
        done.counts["asked"] += 1


# The owner's answer


class NotAnAnswer(ValueError):
    """Why an answer was refused, in our words only."""


def answer(engine: Engine, checkin_id: str, why: str, now: datetime) -> list[str]:
    """The owner's answer to one of her questions about a correction: the reason joins the notes it made, and the
    question is cleared. Gives the notes changed. An empty reason clears the question and changes no note."""
    quiet, book = Checkins(engine), Corrections(engine)
    asked = quiet.get(checkin_id)
    if asked is None or asked[0] not in KINDS or asked[1] != ABOUT or asked[2] is None:
        raise NotAnAnswer("not one of her questions about a correction")
    if asked[3] != "waiting":
        raise NotAnAnswer("that question was answered or dropped before")
    correction = book.get(asked[2])
    if correction is None:
        raise NotAnAnswer("its correction isn't there")
    why = notes.plain(why, 10_000)
    if len(why) > notes.WHY_MAX:
        raise NotAnAnswer(f"a reason is at most {notes.WHY_MAX} characters")
    changed: list[str] = []
    if why:
        ids, book_of_notes = _note_ids(correction), Notes(engine)
        # a note her dreaming merged into a repeat of it takes the reason on the kept note it joined
        joined = book_of_notes.merged_into(ids)
        found = book_of_notes.get([joined.get(i, i) for i in ids])
        kept = [n for n in found.values() if n.state == "kept"]
        try:
            again = [corrections.with_why(n, why, now) for n in kept]
        except Held:
            raise NotAnAnswer(
                "a reason that holds a code, a password or a long number is never kept"
            ) from None
        except NotANote:
            raise NotAnAnswer("a reason out of shape") from None
        _, changed = book_of_notes.add(again)
    became = ("note", changed[0]) if changed else ("nothing", None)
    quiet.answer(checkin_id, *became, now)
    return changed


def _note_ids(c) -> list[str]:
    if c.about == "expense":
        return [notes.note_id("owner", kind, "correction", c.expense_id) for kind in SHOP_KINDS]
    return [notes.note_id("owner", "line_amount", "correction", c.id)]


def ask(engine: Engine, checkin_id: str, kind: str, about_id: str | None) -> briefing.Ask:
    """One of her questions about a correction as the 8 AM note names it: the shop or the line, quoted, and for a row
    the day it was paid."""
    c = None if about_id is None else Corrections(engine).get(about_id)
    if c is None:
        return briefing.Ask(checkin_id, kind)
    paid_on = None
    if c.expense_id is not None:
        paid_on = Corrections(engine).paid_on(c.expense_id)
    return briefing.Ask(checkin_id, kind, c.subject, paid_on, paid_on)


# Read back on the next receipts


def remembered(book: Notes, batch: Sequence[Receipt], now: datetime) -> tuple[Remembered, ...]:
    """The owner's amount notes about the shops of a task's receipts: for each receipt, the kept `shop_amount` notes
    whose shop has every one of its words in that email, the newest first, at most NOTES_A_RECEIPT. Marks them used.
    A note's shop is the one she logged, copied from an email like it, so the match is exact, by plain code, and costs
    no call: her memory's search is for the planner, where a match has to be loose."""
    kept = [n for n in book.kept("owner", GIVEN_KINDS) if _words(n.subject)]
    kept.sort(key=lambda n: (n.made_at, n.id), reverse=True)
    out: list[Remembered] = []
    for r in batch:
        words = set(_words(f"{r.name}\n{r.sender}\n{r.subject}\n{r.text}"))
        found = [n for n in kept if set(_words(n.subject)) <= words][:NOTES_A_RECEIPT]
        out += [Remembered(r.number, n.id, notes.text_of(n)) for n in found]
    if out:
        book.used(sorted({m.note_id for m in out}), now)
    return tuple(out)


def on_lines(book: Notes, readings: Readings, lines: Sequence[str], now: datetime) -> tuple[Readings, int]:
    """Her readings with the owner's lines applied: each expense whose shop is, word for word, the shop of a kept
    `shop_line` note goes on that note's line, the newest note first, when the line is one of the plan's. Only the line
    changes, and `receipts.outcome` still checks the rest against the email. Returns the readings and how many moved;
    marks the notes used."""
    kept = [n for n in book.kept("owner", ("shop_line",)) if _words(n.subject)]
    kept.sort(key=lambda n: (n.made_at, n.id), reverse=True)
    out, moved, used = [], 0, set()
    for r in readings.readings:
        note = next((n for n in kept if r.kind == "expense" and _words(n.subject) == _words(r.shop)), None)
        line = corrections.plan_line(note.fields.line, lines) if note is not None else None
        if line is not None:
            used.add(note.id)
            if r.line != line:
                r, moved = r.model_copy(update={"line": line}), moved + 1
        out.append(r)
    if used:
        book.used(sorted(used), now)
    return Readings(readings=out), moved


def _words(text: str) -> list[str]:
    return re.findall(r"\w+", unicodedata.normalize("NFKC", text).casefold())


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m hindsent.services.corrections",
                                     description="Her questions about the owner's corrections.")  # fmt: skip
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("questions", help="her questions about corrections waiting: IDs and kinds")
    one = commands.add_parser("answer", help="the owner's answer to one, with or without a reason")
    one.add_argument("checkin_id")
    one.add_argument("why", nargs="?", default="")
    args = parser.parse_args(argv)
    path = owner_db(Settings().data_dir)
    upgrade_owner(path)
    engine = open_db(path)
    if args.command == "questions":
        for checkin, kind, _, _ in Checkins(engine).waiting():
            if kind in KINDS:
                print(checkin, kind)
        return 0
    try:
        changed = answer(engine, args.checkin_id, args.why, datetime.now(UTC))
    except NotAnAnswer as fault:
        print(f"refused: {fault}")
        return 1
    print(f"answered, {len(changed)} notes changed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
