"""Applying the owner's yes to a change in their plan, finishing one stopped halfway, and undoing one (docs/architecture.md,
The proposal, and Approve, apply, undo; build plan, Phase 8, task 3). On the main Sprite only, run by the worker
(services/worker.py), never by the daily run or her site: a test fails if either can load this file.

- **Apply.** The proposal as stored must be the one the owner said yes to: its fingerprint, worked out again from its
  stored text, is the yes's. Then the plan tab is read again, and the proposal is worked out again from it as it is
  now (`proposal.as_now`): each cell's text and which line it is the amount of. Only if that gives the yes's own
  fingerprint, so no cell, line or amount it covers changed, is the yes taken: once, and only within a day. A cell
  that holds a formula is never written over. Each cell's value as typed is saved in `changes` before it is touched,
  each is written raw as a number, and each is read back: only then is the change done.
- **Finish.** A change stopped halfway writes the cells it didn't, each only if it still holds what it held before and
  is still that line's amount. A cell already holding the new amount is done.
- **Undo.** Walks the cells backwards and puts back each saved value, unless the owner changed the cell since: that
  one is left as they made it, and counted. It works after a crash halfway, and running it twice changes nothing more.

What it can't finish stops where it is and says so: nothing after a refusal is written, and a write that fails leaves
the change `stopped`, for the owner to finish or undo from her site. What this prints is counts and IDs.

`python -m hindsent.services.apply propose FILE` makes a proposal from a hand-in of changes, as her `keep` task hands
in (`rehearsal keep`), against the plan tab as it is now, and keeps it waiting for the owner's yes on her site; `show`
lists what waits and what was decided.
"""

import argparse
import hashlib
import json
import sys
import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

from sqlalchemy import Engine

from hindsent.core.settings import Settings
from hindsent.domain import proposal, sheetmap
from hindsent.domain.budget import MAX_ROWS, PLAN_TAB, Plan, amount_cell, read_plan
from hindsent.domain.proposal import NotAProposal, PlanOf, same, worked_out
from hindsent.domain.standing import Changes
from hindsent.infrastructure.db.engine import open_db
from hindsent.infrastructure.db.owner.migrate import owner_db, upgrade_owner
from hindsent.infrastructure.db.owner.repository import Approvals, CellChange, SheetMaps
from hindsent.infrastructure.mail import (
    MailError,
    PlanWriter,
    SheetReader,
    SheetSettings,
    sprite_gateway,
    tab_range,
)

CELLS_A_READ = 20  # cells read back in one call, as one range each


@dataclass(frozen=True)
class PlanTab:
    """The plan tab as it is now: as shown, as typed, and how plain code reads its plan from it."""

    tab: str
    shown: list[list]
    typed: list[list]
    plan_of: PlanOf


@dataclass(frozen=True)
class Result:
    state: str  # done, refused or stopped: how the job ends
    outcome: str  # a word of ours: applied, undone, changed, expired, used, formula, plan, not_stopped, a fault's kind
    total: int = 0  # cells
    done: int = 0  # written, or put back
    kept: int = 0  # left as the owner made them

    @property
    def counts(self) -> dict[str, int]:
        return {"cells": self.total, "cells_done": self.done, "cells_kept": self.kept}


class Refused(Exception):
    """Nothing was written, for a reason that is one of our words."""


def read_plan_tab(engine: Engine, sheets: SheetReader) -> PlanTab:
    """The plan tab, read the way the daily run reads its plan: by the owner's confirmed map, or the layout before any
    map. Raises Refused("plan") when there is no plan tab to read."""
    names = sheets.tabs("budget")
    confirmed = SheetMaps(engine).confirmed()
    if confirmed is not None:
        m = sheetmap.Map.from_json(confirmed.body)
        if m.tab not in names:
            raise Refused("plan")
        shown, typed = (sheets.values("budget", [tab_range(m.tab)], formulas=f)[0] for f in (False, True))

        def by_map(values: Sequence[Sequence[object]]) -> Plan:
            return sheetmap.read(m, values, typed, confirmed.layout)

        return PlanTab(m.tab, shown, typed, by_map)
    if PLAN_TAB not in names:
        raise Refused("plan")
    place = f"'{PLAN_TAB}'!A1:Z{MAX_ROWS + 1}"
    shown, typed = (sheets.values("budget", [place], formulas=f)[0] for f in (False, True))
    return PlanTab(PLAN_TAB, shown, typed, read_plan)


def value(values: Sequence[Sequence[object]], cell: str) -> object:
    """What one cell holds in a read, "" when Sheets left it out."""
    col, row = proposal.place(cell)
    try:
        v = values[row][col]
    except IndexError:
        return ""
    return "" if v is None else v


def equal(typed: object, saved: object) -> bool:
    """A cell as typed holds the value saved: the same number however it is written, or the same text."""
    numbers = [isinstance(v, int | float) and not isinstance(v, bool) for v in (typed, saved)]
    if all(numbers):
        try:
            return Decimal(str(typed)) == Decimal(str(saved))
        except InvalidOperation:
            return False
    return not any(numbers) and typed == saved


def read_back(writer: SheetReader, tab: str, cells: Sequence[str]) -> dict[str, object]:
    """Each cell as typed, read again: one range a cell, CELLS_A_READ to a call."""
    out: dict[str, object] = {}
    for start in range(0, len(cells), CELLS_A_READ):
        part = list(cells[start : start + CELLS_A_READ])
        ranges = ["'" + tab.replace("'", "''") + "'!" + c for c in part]
        for cell, rows in zip(part, writer.values("budget", ranges, formulas=True), strict=True):
            out[cell] = rows[0][0] if rows and rows[0] else ""
    return out


def apply(engine: Engine, writer: PlanWriter, approval_id: str, now: datetime) -> Result:
    book = Approvals(engine)
    yes = book.approval(approval_id)
    if yes is None:
        return Result("refused", "unknown")
    stored = book.get(yes.proposal_id)
    try:
        if yes.used_at is not None or yes.outcome is not None:
            raise Refused("used")
        if stored is None or stored.state != "approved":
            raise Refused("changed")
        # The proposal kept is the one the owner said yes to, word for word
        worked = hashlib.sha256(stored.body.encode()).hexdigest()
        if not (worked == stored.fingerprint == yes.fingerprint):
            raise Refused("changed")
        try:
            p = proposal.from_json(stored.body)
        except NotAProposal:
            raise Refused("changed") from None
        # And the sheet still holds what it was shown with: the fingerprint again, from the sheet as it is now
        try:
            tab = read_plan_tab(engine, writer)
        except MailError as fault:  # nothing was checked, so nothing changes: the proposal waits again
            book.ended(yes.id, "unavailable")
            book.move(stored.id, ("approved",), "waiting", None)
            return Result("refused", _kind(fault), stored.cells)
        try:
            proposal.check(p, tab.shown, tab.plan_of)
            now_p = proposal.as_now(p, tab.shown, tab.plan_of)
        except NotAProposal:
            raise Refused("changed") from None
        if now_p.fingerprint() != yes.fingerprint:
            raise Refused("changed")
        was = [value(tab.typed, i.range) for i in p.items]
        if any(worked_out(v) for v in was):
            raise Refused("formula")
        if not book.take(yes.id, yes.fingerprint, now):
            raise Refused("expired" if now - yes.approved_at >= proposal.APPROVAL_LASTS else "used")
    except Refused as refusal:
        reason = str(refusal)
        if yes.outcome is None and yes.used_at is None:
            book.ended(yes.id, reason if reason in ("expired", "used") else "changed")
        if stored is not None:
            book.move(stored.id, ("approved",), "refused", now)
        return Result("refused", reason, stored.cells if stored else 0)
    rows = book.plan(yes.id, p.proposal_id, [(i.sheet, i.range, i.line, i.before, w, i.after)
                                             for i, w in zip(p.items, was, strict=True)], now)  # fmt: skip
    return _write(book, writer, yes.id, p.proposal_id, rows, now)


def finish(engine: Engine, writer: PlanWriter, approval_id: str, now: datetime) -> Result:
    """Writes the cells a change stopped halfway didn't, each only if it still holds what it held before."""
    book = Approvals(engine)
    yes = book.approval(approval_id)
    stored = None if yes is None else book.get(yes.proposal_id)
    if stored is None or stored.state != "stopped":
        return Result("refused", "not_stopped")
    rows = book.changes(yes.id)
    open_ = [r for r in rows if r.state != "done"]
    tab = read_plan_tab(engine, writer)
    plan = tab.plan_of(tab.shown)
    cells = {amount_cell(tab.shown, line): line.name for line in plan.lines}
    for r in open_:
        typed = value(tab.typed, r.cell)
        if same(typed, r.after):
            continue
        if (
            plan.problems
            or r.tab != tab.tab
            or cells.get(r.cell) != r.line
            or proposal.text(tab.shown, r.cell) != r.before
            or not equal(typed, r.was)
        ):
            return Result("refused", "changed", len(rows), sum(x.state == "done" for x in rows))
    return _write(book, writer, yes.id, stored.id, rows, now)


def undo(engine: Engine, writer: PlanWriter, approval_id: str, now: datetime) -> Result:
    """Puts back each cell's saved value, the last written first, unless the owner changed the cell since."""
    book = Approvals(engine)
    yes = book.approval(approval_id)
    stored = None if yes is None else book.get(yes.proposal_id)
    if stored is None or stored.state not in ("applied", "stopped", "undone"):
        return Result("refused", "not_applied")
    rows = book.changes(yes.id)
    left = [r for r in reversed(rows) if r.state in ("planned", "sent", "done")]
    if not left:
        book.move(stored.id, ("applied", "stopped"), "undone", now)
        return Result("done", "undone", len(rows), 0, sum(r.kept for r in rows))
    tab = rows[0].tab
    now_held = read_back(writer, tab, [r.cell for r in left])
    put = []
    for r in left:
        held = now_held[r.cell]
        if same(held, r.after):
            if r.state == "planned":
                book.cell(yes.id, r.position, ("planned",), state="sent", sent_at=now)
            writer.put(
                tab, r.cell, r.was
            )  # after any error the rest stay as they are, and running it again goes on
            put.append(r)
        elif equal(held, r.was):  # never written, or put back before a crash
            book.cell(yes.id, r.position, (r.state,), state="not_written" if r.state != "done" else "undone",
                      undone_at=now)  # fmt: skip
        else:  # the owner changed it since: theirs
            book.cell(yes.id, r.position, (r.state,), state="undone", kept=1, undone_at=now)
    back = read_back(writer, tab, [r.cell for r in put]) if put else {}
    for r in put:
        if not equal(back[r.cell], r.was):
            return Result("stopped", "not_put_back", len(rows), len(put))
        book.cell(yes.id, r.position, ("sent", "done"), state="undone", undone_at=now)
    book.move(stored.id, ("applied", "stopped"), "undone", now)
    kept = sum(r.kept for r in book.changes(yes.id))
    return Result("done", "undone", len(rows), len(put), kept)


def settle(engine: Engine, approval_id: str, now: datetime) -> None:
    """A change a crash left halfway, whose job was running: it stops there, for the owner to finish or undo."""
    book = Approvals(engine)
    yes = book.approval(approval_id)
    if yes is None:
        return
    book.move(yes.proposal_id, ("approved",), "stopped", now)
    if yes.used_at is not None and yes.outcome is None:
        book.ended(yes.id, "stopped")


def _write(book: Approvals, writer: PlanWriter, approval_id: str, proposal_id: str, rows: Sequence[CellChange],
           now: datetime) -> Result:  # fmt: skip
    """Writes each cell not done, then reads them all back: the change is done only once every cell holds its new
    amount. Anything that fails leaves it stopped."""
    try:
        todo = [r for r in rows if r.state != "done"]
        for r in todo:
            if r.state == "planned":
                book.cell(approval_id, r.position, ("planned",), state="sent", sent_at=now)
            writer.put(r.tab, r.cell, proposal.number(r.after))
        back = read_back(writer, rows[0].tab, [r.cell for r in todo]) if todo else {}
        for r in todo:
            if not same(back[r.cell], r.after):
                raise Refused("not_written")
            book.cell(approval_id, r.position, ("planned", "sent"), state="done", done_at=now)
    except (MailError, Refused, ValueError) as fault:
        book.move(proposal_id, ("approved",), "stopped", now)
        if book.approval(approval_id).outcome is None:
            book.ended(approval_id, "stopped")
        done = sum(r.state == "done" for r in book.changes(approval_id))
        return Result("stopped", str(fault) if isinstance(fault, Refused) else _kind(fault), len(rows), done)
    book.move(proposal_id, ("approved", "stopped"), "applied", now)
    book.ended(approval_id, "applied")
    return Result("done", "applied", len(rows), len(todo))


def _kind(fault: Exception) -> str:
    """A fault's kind as a word of ours, such as unavailable or wrong_sheet."""
    out = "".join("_" + c.lower() if c.isupper() else c for c in type(fault).__name__).lstrip("_")
    return out if out.replace("_", "").isalpha() and len(out) <= 40 else "fault"


# Making a proposal, and listing them


def propose(engine: Engine, sheets: SheetReader, given: Changes, why: str, now: datetime,
            job_id: str | None = None) -> str:  # fmt: skip
    """Keeps a proposal of these changes waiting for the owner's yes, made against the plan tab as it is now."""
    tab = read_plan_tab(engine, sheets)
    made = proposal.budget_change(
        tab.shown, [(c.line, c.monthly) for c in given.changes], why, f"pr_{uuid.uuid4().hex[:20]}",
        now.isoformat(timespec="seconds"), tab.plan_of,
    )  # fmt: skip
    return Approvals(engine).propose(made, job_id, now).id


def main(argv: list[str] | None = None, sheets: Callable[[SheetSettings], PlanWriter] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m hindsent.services.apply", description="Changes to the plan. On the main Sprite only."
    )
    parser.add_argument("--settings", type=Path, help='a JSON file: {"sheets": {...}}')
    commands = parser.add_subparsers(dest="command", required=True)
    made = commands.add_parser(
        "propose", help="a proposal from a hand-in of changes, waiting for the owner's yes"
    )
    made.add_argument(
        "changes", type=Path, help='a JSON file: {"changes": [{"line": NAME, "monthly": "4500"}]}'
    )
    made.add_argument("--why", default="asked:owner", help="a reference, such as over:2026-12")
    commands.add_parser("show", help="what waits for the owner's yes, and what was decided")
    args = parser.parse_args(argv)
    path = owner_db(Settings().data_dir)
    upgrade_owner(path)
    engine = open_db(path)
    book = Approvals(engine)
    if args.command == "show":
        for p in [*book.waiting(), *book.decided(20)]:
            print(p.id, p.state, p.cells, p.fingerprint)
            for item in p.proposal.items:
                print(
                    f"  {item.range} {json.dumps(item.line, ensure_ascii=False)} {item.before} -> {item.after}"
                )
        return 0
    given = json.loads(args.settings.read_text()) if args.settings else {}
    settings = SheetSettings(_env_file=None, **given["sheets"]) if "sheets" in given else SheetSettings()
    reader = (sheets or (lambda s: SheetReader(s, sprite_gateway(s))))(settings)
    changes = Changes.model_validate_json(args.changes.read_text())
    try:
        proposal_id = propose(engine, reader, changes, args.why, datetime.now(UTC))
    except (NotAProposal, Refused) as refusal:
        print(f"not proposed: {refusal}", file=sys.stderr)
        return 1
    print(proposal_id, "waiting", book.get(proposal_id).fingerprint)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except MailError as fault:  # only its kind: a sheet's words never go to a log
        print(f"stopped: {type(fault).__name__}", file=sys.stderr)
        sys.exit(1)
