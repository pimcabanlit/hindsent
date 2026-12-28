"""Her log on the budget sheet: write, finish what a crash left, and undo (docs/architecture.md, The daily run, step 4,
and Approve, apply, undo). Run on the main Sprite only.

- **Write.** A write first settles any write left open. Then it reads her whole tab, leaves out every receipt she
  already handled (in `expenses`, in any write but one that left nothing, or in the tab's From column), and saves the rows it will fill
  in `log_writes` as `planned`, with a hash of each row. It marks the write `sent`, appends the rows raw, reads them
  back and marks it `done` only if each row holds exactly what she wrote; her expenses join `expenses` in that same
  step. Any error stops the write where it is: nothing more is written in that job.
- **Finish.** A write still `planned` or `sent` is read from the sheet first. If its rows hold what she wrote, it is
  `done`. If they are empty and none of its receipts is anywhere in her tab, it is `not_written`, and its receipts can
  be written again. Anything else stops the log until the owner looks: she writes nothing more on top of it.
- **Undo.** Only the rows the write filled, and only those that still hold exactly what she wrote, are cleared and
  read back empty. A row the owner changed since is left as it is, and counted. Undoing twice changes nothing more,
  and an undo stopped halfway finishes the next time.

- **Undo a day.** Every write planned on one Manila day, the newest first: each is undone as above, after any left
  open is settled. A write stuck stops the day there; running it again goes on from what is left.

- **Look.** Her tab's look on a phone (`logbook.LOOK`, Phase 6, task 4): `dress` reads it, sets only the parts it
  lacks, and reads it again; a part still missing after that is an error. It never touches a value, so it has no undo
  of its own: what it set is a frozen heading, widths and number formats on her tab, which the owner can change back
  in Sheets, and Sheets' version history holds the look before.

She never moves, deletes or inserts a row, so a row number she saved stays the row she wrote. A row cleared in the
middle stays empty: the next write goes after the last row that holds anything. What this prints is counts and IDs.
- **One job at a time.** `held` locks her log for a job, and a write sent less than SETTLE_AFTER ago is never called
  `not_written`: it may still be on its way. A receipt whose row sits elsewhere in her tab stops an undo too.

"""

import argparse
import fcntl
import json
import os
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from hindsent.core.settings import Settings
from hindsent.domain import logbook
from hindsent.domain.logbook import LogRow, fingerprint, is_empty
from hindsent.infrastructure.db.engine import open_db
from hindsent.infrastructure.db.owner.migrate import owner_db, upgrade_owner
from hindsent.infrastructure.db.owner.repository import Expense, LogWrite, LogWrites
from hindsent.infrastructure.mail import (
    APPEND_MAX,
    LogWriter,
    SheetSettings,
    TooMuch,
    Unavailable,
    sprite_gateway,
)

# A write sent this recently may still be on its way to the sheet, so empty rows don't yet mean it left nothing. Far
# longer than the mail module's tries and waits for one call (3 tries of 60 seconds at most, and the waits between)
SETTLE_AFTER = timedelta(minutes=10)
LOCK = "log.lock"


class Stuck(Exception):
    """Her tab doesn't hold what a write says. Nothing more is written until the owner looks. The words are ours."""


class Busy(Exception):
    """Another job holds her log, or a write is too recent to settle. Try again later; nothing was changed."""


@contextmanager
def held(path: Path) -> Iterator[None]:
    """Her log, for one job at a time: write, finish and undo each run inside it. The lock sits beside owner.db, in
    the folder only its owner can open, and goes with the process if it dies."""
    fd = os.open(path.parent / LOCK, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise Busy("another job holds her log") from None
        yield
    finally:
        os.close(fd)


@dataclass(frozen=True)
class Written:
    writes: tuple[str, ...]  # the writes done, by ID
    rows: int
    skipped: tuple[str, ...]  # receipts already logged, by Gmail ID


@dataclass(frozen=True)
class Finished:
    done: tuple[str, ...]
    not_written: tuple[str, ...]


@dataclass(frozen=True)
class Undone:
    cleared: int  # rows she emptied now
    empty: int  # rows that were empty already
    kept: int  # rows the owner changed since, left as they are
    again: bool = False  # the write was undone before: nothing more to do


@dataclass(frozen=True)
class UndoneDay:
    writes: tuple[str, ...]  # the writes undone now, newest first
    cleared: int
    empty: int
    kept: int


@dataclass(frozen=True)
class Dressed:
    set: tuple[str, ...]  # the parts of her look she set now, from logbook.LOOK_PARTS
    calls: int


def dress(writer: LogWriter) -> Dressed:
    """Gives her tab its look for a phone, part by part, and checks it took. Nothing to set costs one call."""
    before = writer.calls
    lacking = logbook.missing(writer.look())
    if lacking:
        writer.dress(lacking)
        still = logbook.missing(writer.look())
        if still:
            raise Unavailable(f"her tab still lacks {len(still)} parts of its look after they were set")
    return Dressed(lacking, writer.calls - before)


def write(rows: Sequence[LogRow], writer: LogWriter, book: LogWrites, now: datetime) -> Written:
    finish(writer, book, now)
    tab = writer.tab()
    handled = book.handled() | logbook.sources(tab)
    new, skipped = [], []
    for row in rows:
        if row.source in handled:
            skipped.append(row.source)
        else:
            handled.add(row.source)
            new.append(row)
    done = []
    for start in range(0, len(new), APPEND_MAX):
        chunk = new[start : start + APPEND_MAX]
        first = logbook.next_row(tab)
        if first + len(chunk) - 1 > logbook.ROWS_MAX:
            raise TooMuch(f"her tab would grow past {logbook.ROWS_MAX} rows")
        typed = [row.typed() for row in chunk]
        planned = book.plan(first, [fingerprint(t) for t in typed], [row.source for row in chunk], now)
        book.sent(planned.id, now)
        writer.append(first, typed)  # after any error the write stays open, and the next job reads it first
        back = writer.rows(first, planned.last_row)
        if [fingerprint(r) for r in back] != list(planned.hashes):
            raise Stuck(f"write {planned.id}: the rows read back aren't the rows she wrote")
        book.done(planned.id, [_expense(r) for r in back], now)
        done.append(planned.id)
        tab = list(tab[: first - 1]) + [[] for _ in range(first - 1 - len(tab))] + back
    return Written(tuple(done), len(new), tuple(skipped))


def finish(writer: LogWriter, book: LogWrites, now: datetime) -> Finished:
    """Settles every write a crash or an error left open, oldest first, from what her tab holds now."""
    done, not_written = [], []
    for w in book.open():
        tab = writer.tab()
        back = _rows(tab, w)
        if [fingerprint(r) for r in back] == list(w.hashes):
            book.done(w.id, [_expense(r) for r in back], now)
            done.append(w.id)
        elif all(is_empty(r) for r in back) and not set(w.sources) & logbook.sources(tab):
            if w.state == "sent" and w.sent_at and now - w.sent_at < SETTLE_AFTER:
                raise Busy(f"write {w.id} was sent moments ago: it may still be on its way")
            book.not_written(w.id, now)
            not_written.append(w.id)
        else:
            raise Stuck(f"write {w.id}: her tab doesn't hold what it says, so the owner has to look")
    return Finished(tuple(done), tuple(not_written))


def undo(write_id: str, writer: LogWriter, book: LogWrites, now: datetime) -> Undone:
    w = book.get(write_id)
    if w.state in ("undone", "not_written"):
        return Undone(0, 0, w.kept, again=True)
    tab = writer.tab()  # still her tab, with her heading
    back = _rows(tab, w)
    mine = [i for i, row in enumerate(back) if fingerprint(row) == w.hashes[i]]
    empty = [i for i, row in enumerate(back) if is_empty(row)]
    elsewhere = {w.sources[i] for i in empty} & logbook.sources(tab)
    if elsewhere:  # her row is in her tab, but not where the write says: moved, or put lower by Sheets
        raise Stuck(
            f"write {w.id}: {len(elsewhere)} of its rows are elsewhere in her tab, so the owner has to look"
        )
    for first, last in logbook.runs([w.first_row + i for i in mine]):
        writer.clear(first, last)
    after = writer.rows(w.first_row, w.last_row)
    if not all(is_empty(after[i]) for i in mine):
        raise Stuck(f"write {w.id}: a row she cleared isn't empty")
    kept = w.rows - len(mine) - len(empty)
    book.undone(w.id, [w.sources[i] for i in sorted(mine + empty)], kept, now)
    return Undone(len(mine), len(empty), kept)


def undo_day(day: date, writer: LogWriter, book: LogWrites, now: datetime) -> UndoneDay:
    """Undoes every write of hers planned on one Manila day, the newest first, so the rows she wrote that day leave
    her tab and nothing else does. Any write left open is settled from the sheet first."""
    finish(writer, book, now)
    writes, cleared, empty, kept = [], 0, 0, 0
    for w in book.of_day(day):
        result = undo(w.id, writer, book, now)
        writes.append(w.id)
        cleared, empty, kept = cleared + result.cleared, empty + result.empty, kept + result.kept
    return UndoneDay(tuple(writes), cleared, empty, kept)


def _rows(tab: Sequence[Sequence[object]], w: LogWrite) -> list[list]:
    rows = [list(tab[n - 1]) if n <= len(tab) else [] for n in range(w.first_row, w.last_row + 1)]
    return [row + [""] * (logbook.COLUMNS - len(row)) for row in rows]


def _expense(row: Sequence[object]) -> Expense:
    r = logbook.from_sheet(row)
    pesos = None if r.pesos is None or r.currency == logbook.HOME else int(r.pesos * 100)
    return Expense(r.day, r.centavos, r.currency, pesos, r.shop, r.line or None, r.source)


def main() -> None:
    parser = argparse.ArgumentParser(description="Her log on the budget sheet. On the main Sprite only.")
    parser.add_argument("--settings", type=Path, help="a JSON file of the sheet settings")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("writes", help="her latest writes: ID, place, rows, state and rows kept")
    commands.add_parser("finish", help="settles any write a crash left open")
    commands.add_parser("look", help="the parts of her tab's look for a phone that it lacks; changes nothing")
    commands.add_parser("dress", help="gives her tab the parts of its look it lacks, and checks them")
    one = commands.add_parser("undo", help="clears the rows of one write that still hold what she wrote")
    one.add_argument("write_id")
    a_day = commands.add_parser("undo-day", help="undoes every write of one Manila day, the newest first")
    a_day.add_argument("day", type=date.fromisoformat)
    args = parser.parse_args()
    path = owner_db(Settings().data_dir)
    upgrade_owner(path)
    book = LogWrites(open_db(path))
    if args.command == "writes":
        for w in book.recent(20):
            print(w.id, w.place, w.rows, w.state, w.kept)
        return
    settings = (
        SheetSettings(_env_file=None, **json.loads(args.settings.read_text()))
        if args.settings
        else SheetSettings()
    )
    writer = LogWriter(settings, sprite_gateway(settings))
    if args.command == "look":
        lacking = logbook.missing(writer.look())
        print(f"lacks: {', '.join(lacking) or 'nothing'}, {writer.calls} calls")
        return
    with held(path):
        now = datetime.now(UTC)
        if args.command == "dress":
            dressed = dress(writer)
            print(f"set: {', '.join(dressed.set) or 'nothing'}, {dressed.calls} calls")
        elif args.command == "finish":
            result = finish(writer, book, now)
            print(f"{len(result.done)} done, {len(result.not_written)} not written, {writer.calls} calls")
        elif args.command == "undo-day":
            day = undo_day(args.day, writer, book, now)
            print(f"{len(day.writes)} writes undone, {day.cleared} cleared, {day.empty} already empty, {day.kept} kept,"
                  f" {writer.calls} calls")  # fmt: skip
        else:
            result = undo(args.write_id, writer, book, now)
            print(
                f"{result.cleared} cleared, {result.empty} already empty, {result.kept} kept"
                f"{', undone before' if result.again else ''}, {writer.calls} calls"
            )


if __name__ == "__main__":
    main()
