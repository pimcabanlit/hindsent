"""The worker: what her site asks for, done within a minute (docs/architecture.md, Approve, apply, undo; build plan,
Phase 8, task 3). On the main Sprite only.

Her site can't reach the sheet: a yes, a finish or an undo there writes a job in `jobs`, and nothing else. The worker
looks for one every few seconds (`serve`), and for each, in the order asked:

- `apply`: the owner's yes on a proposal, through `services/apply.py`, which checks it against the sheet again first;
- `finish` and `undo_change`: a change stopped halfway, written to the end; or an applied change, put back;
- `undo_day`: every write of her log on one Manila day, undone (`services/logbook.py`);
- `edit` and `undo_edit`: an edit card the owner approved in the chat, through `services/edit_apply.py`, which checks
  each tab it touches against the card again first; or that card, undone;
- `chat_log` and `undo_log`: what the owner told her they paid in a turn of the chat, as plain code checked it there
  and kept it with her reply, written to her log like a receipt's row once the owner pressed "Log it" under it, from the turn and the expense's number; or
  that write, undone.

It holds her log's lock (`logbook.held`) for each look, so it never runs beside the daily run; while that runs, the
jobs wait for the next look. A job that a crash left running is settled first: a change that had started writing
stops there, for the owner to finish or undo, and anything that is safe to run twice runs again. Each job has its own
diary line, counts and IDs only, and every call it makes to Sheets has a line under it (`services/trace.py`).

A Sprite sleeps 30 seconds after the last connection closes. A yes on her site is a connection, so the worker is
awake when the job is written, and it takes a keep-awake lease for as long as a job runs.

`python -m hindsent.services.worker serve` runs it, `once` does one look, and `jobs` lists the latest.
"""

import argparse
import json
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path

from sqlalchemy import Engine

from hindsent.core.settings import Settings
from hindsent.domain import chat
from hindsent.domain.logbook import NotARow
from hindsent.infrastructure.db.engine import open_db
from hindsent.infrastructure.db.owner.migrate import owner_db, upgrade_owner
from hindsent.infrastructure.db.owner.repository import (
    Approvals,
    Chats,
    Diary,
    DiaryLine,
    Edits,
    Job,
    LogWrites,
    job,
)
from hindsent.infrastructure.mail import LogWriter, PlanWriter, SheetEditor, SheetSettings, sprite_gateway
from hindsent.infrastructure.sprites import Rehearsals, RehearsalSettings, post_here, run_here
from hindsent.services import apply as applying
from hindsent.services import edit_apply, logbook
from hindsent.services.trace import Tracer

LOOK_EVERY = 5  # seconds between looks for a job: a yes is taken well within a minute
JOBS_A_LOOK = 5  # jobs done in one look; the rest wait for the next
LEASE_MINUTES = 10  # as long as one job may take, with room


@dataclass(frozen=True)
class Writers:
    """What one look writes through, made for that look, so each has its own call limit."""

    plan: Callable[[], PlanWriter]
    log: Callable[[], LogWriter]
    edit: Callable[[], SheetEditor] | None = None


def once(path: Path, engine: Engine, writers: Writers, clock: Callable[[], datetime] = lambda: datetime.now(UTC),
         lease=None) -> list[tuple[str, str, str]]:  # fmt: skip
    """One look: settles any job a crash left running, then does up to JOBS_A_LOOK waiting ones. Gives each job done
    as (ID, how it ended, our word for why). Another job holding her log means nothing is done this look."""
    book = Approvals(engine)
    try:
        with logbook.held(path):
            for stale in book.running():
                _settle(engine, stale, clock())
            done = []
            for _ in range(JOBS_A_LOOK):
                next_ = book.next_job()
                if next_ is None or not book.start(next_.id, clock()):
                    break
                if lease is not None and not done:
                    lease.keep_awake(LEASE_MINUTES)
                done.append(_do(engine, next_, writers, clock))
            if done and lease is not None:
                lease.release()
            return done
    except logbook.Busy:
        return []


def _settle(engine: Engine, stale: Job, now: datetime) -> None:
    """A job left running by a crash. One that only reads before it writes, or puts back what it wrote, runs again;
    a change that had begun writing stops where it was, for the owner to finish or undo."""
    book = Approvals(engine)
    yes = book.approval(stale.about) if stale.kind in ("apply", "finish") else None
    card = Edits(engine).get(stale.about) if stale.kind == "edit" else None
    if (
        stale.kind in ("undo_change", "undo_day", "chat_log", "undo_log", "undo_edit")
        or (stale.kind == "apply" and yes is not None and yes.used_at is None)
        or (card is not None and card.used_at is None)
    ):
        book.again(stale.id)
        return
    if stale.kind == "edit":
        edit_apply.settle(engine, stale.about, now)
        book.end(stale.id, "stopped", "crashed", now)
        _line(engine, stale, now, "couldnt_finish", {"crashed": 1})
        return
    applying.settle(engine, stale.about, now)
    book.end(stale.id, "stopped", "crashed", now)
    _line(engine, stale, now, "couldnt_finish", {"crashed": 1})


def _do(engine: Engine, j: Job, writers: Writers, clock: Callable[[], datetime]) -> tuple[str, str, str]:
    book = Approvals(engine)
    with job(j.id, "owner"):
        try:
            if j.kind == "chat_log":
                result, counts = _chat_log(engine, j.about, writers, clock)
            elif j.kind == "undo_log":
                undone = logbook.undo(j.about, writers.log(), LogWrites(engine), clock())
                result = applying.Result(
                    "done", "undone", undone.cleared + undone.empty + undone.kept, undone.cleared, undone.kept
                )
                counts = {
                    "rows_cleared": undone.cleared,
                    "rows_empty": undone.empty,
                    "rows_kept": undone.kept,
                }
            elif j.kind in ("edit", "undo_edit"):
                if writers.edit is None:
                    result, counts = applying.Result("refused", "no_editor"), {}
                else:
                    act = edit_apply.apply if j.kind == "edit" else edit_apply.undo
                    result = act(engine, writers.edit(), j.about, clock())
                    counts = {"edits": result.total, "edits_done": result.done, "edits_kept": result.kept}
            elif j.kind == "undo_day":
                writer = writers.log()
                day = logbook.undo_day(date.fromisoformat(j.about), writer, LogWrites(engine), clock())
                result = applying.Result(
                    "done", "undone", day.cleared + day.empty + day.kept, day.cleared, day.kept
                )
                counts = {"writes": len(day.writes), "rows_cleared": day.cleared, "rows_empty": day.empty,
                          "rows_kept": day.kept}  # fmt: skip
            else:
                act = {"apply": applying.apply, "finish": applying.finish, "undo_change": applying.undo}[
                    j.kind
                ]
                result = act(engine, writers.plan(), j.about, clock())
                counts = result.counts
        except Exception as fault:  # noqa: BLE001 - its kind only: what a call carried never reaches a line
            result, counts = applying.Result("stopped", applying._kind(fault)), {}
            if j.kind in ("apply", "finish"):
                applying.settle(engine, j.about, clock())
            if j.kind == "edit":
                edit_apply.settle(engine, j.about, clock())
        now = clock()
        book.end(j.id, result.state, result.outcome, now, result.total, result.done, result.kept)
        outcome = {"done": "done", "refused": "refused"}.get(result.state, "couldnt_finish")
        _line(engine, j, now, outcome, {**counts, f"why_{result.outcome}"[:40]: 1})
    return j.id, result.state, result.outcome


def _chat_log(engine: Engine, turn_id: str, writers: Writers,
              clock: Callable[[], datetime]) -> tuple[applying.Result, dict[str, int]]:  # fmt: skip
    """What the owner told her in one turn, from her reply as the chat's service kept it, written to her log: each
    expense a row from the turn and its number, so it is written once however often this runs."""
    turn = Chats(engine).get(turn_id)
    shown = turn.shown() if turn is not None else None
    try:
        told = [chat.Logged.from_json(x) for x in (shown or {}).get("log", ())]
        rows = [x.row(f"{turn_id}:{n}") for n, x in enumerate(told, 1)]
    except (ValueError, NotARow):
        rows = []
    if not rows or len(rows) > chat.LOG_MAX:
        return applying.Result("refused", "no_log"), {}
    written = logbook.write(rows, writers.log(), LogWrites(engine), clock())
    result = applying.Result("done", "logged", len(rows), written.rows, len(written.skipped))
    return result, {
        "rows_written": written.rows,
        "rows_skipped": len(written.skipped),
        "writes": len(written.writes),
    }


def _line(engine: Engine, j: Job, at: datetime, outcome: str, counts: dict[str, int]) -> None:
    ids = [j.about] if j.kind != "undo_day" else []
    if j.kind in ("apply", "finish", "undo_change"):
        yes = Approvals(engine).approval(j.about)
        ids += [] if yes is None else [yes.proposal_id]
    Diary(engine).write(
        DiaryLine(
            at=at, event=j.kind, started_by="owner", job_id=j.id, counts=counts, ids=ids, outcome=outcome
        )
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m hindsent.services.worker", description="The worker.")
    parser.add_argument("--settings", type=Path, help='a JSON file: {"sheets": {...}, "rehearsal": {...}}')
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("serve", help="looks for a job every few seconds, and does it")
    commands.add_parser("once", help="one look")
    commands.add_parser("jobs", help="the latest jobs: ID, kind, state, why, and the counts")
    args = parser.parse_args(argv)
    path = owner_db(Settings().data_dir)
    upgrade_owner(path)
    engine = open_db(path)
    if args.command == "jobs":
        for j in Approvals(engine).jobs(20):
            print(j.id, j.kind, j.state, j.outcome or "-", j.total, j.done, j.kept)
        return 0
    given = json.loads(args.settings.read_text()) if args.settings else {}
    sheets = SheetSettings(_env_file=None, **given["sheets"]) if "sheets" in given else SheetSettings()
    trace = Tracer(engine)
    writers = Writers(
        lambda: PlanWriter(sheets, trace.composio(sprite_gateway(sheets))),
        lambda: LogWriter(sheets, trace.composio(sprite_gateway(sheets))),
        lambda: SheetEditor(sheets, trace.composio(sprite_gateway(sheets))),
    )
    lease = None
    if "rehearsal" in given:  # its lease only: the worker never forks
        run, post = trace.sprites(run_here, post_here)
        lease = Rehearsals(RehearsalSettings(_env_file=None, **given["rehearsal"]), run, post,
                           ledger=path.parent / "forks")  # fmt: skip
    while True:
        for job_id, state, why in once(path, engine, writers, lease=lease):
            print(job_id, state, why, flush=True)
        if args.command == "once":
            return 0
        time.sleep(LOOK_EVERY)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as fault:  # noqa: BLE001 - only its kind is printed: a traceback can hold what a call carried
        print(f"stopped: {type(fault).__name__}", file=sys.stderr)
        sys.exit(1)
