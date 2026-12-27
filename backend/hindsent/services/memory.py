"""Her memory, kept in step with her notes (build plan, Phase 5, task 1; docs/architecture.md, Her memory). On the
main Sprite only.

`notes` in owner.db is the source of truth, and the index in Pinecone is the search over it:

- **Seed.** Each entry of the owner's planner becomes a note (`notes.from_planner`), keyed by where it sits and what it
  says, so a planner read again adds only what is new and updates a price that changed. An entry that leaves the
  planner stays in her memory: a planner often loses its past months, and the past is what she remembers it for. Only
  the owner forgets a note (the memory page, Phase 5, task 4). An entry that holds a code, a password or a long number
  is never made a note, and is counted as held.
- **Sync.** Kept notes the index doesn't hold as they are now are saved, and records whose note isn't kept any more
  are deleted by their IDs. `memory_records` says what the index holds, and moves only after Pinecone says yes, so a
  sync cut short is finished by the next one.
- **Rebuild.** As if the index held nothing: every note that isn't kept is deleted by its ID, and every kept one is
  saved again under its own ID. A test checks that the same searches find the same notes after it.
- **Recall.** A search gives back IDs; the notes are read from owner.db, and only kept ones are used. So a record the
  index still holds after its note was forgotten is never used.

No step here reads an email, and none can make a note from one (safety promise 12). Pinecone's answer is IDs and
scores only; the words she uses are always the notes'. The diary gets counts and IDs only.

    python -m hindsent.services.memory --settings F seed      the planner's entries as notes, then a sync
    python -m hindsent.services.memory --settings F sync      the index in step with the notes
    python -m hindsent.services.memory --settings F rebuild   the index made again from the notes
    python -m hindsent.services.memory --settings F search NAMESPACE TEXT   note IDs and kinds, best first
    python -m hindsent.services.memory status                 how many notes, by namespace, kind and state

The settings file is JSON: {"memory": {...}, "sheets": {...}} (MemorySettings, SheetSettings).
"""

import argparse
import json
import sys
import uuid
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime
from pathlib import Path

from sqlalchemy import Engine

from hindsent.core.settings import Settings
from hindsent.domain import notes
from hindsent.domain.notes import Held, NotANote, Note
from hindsent.domain.planner import Planner, read_planner
from hindsent.infrastructure.db.engine import open_db
from hindsent.infrastructure.db.owner.migrate import owner_db, upgrade_owner
from hindsent.infrastructure.db.owner.repository import Diary, DiaryLine, Full, Notes
from hindsent.infrastructure.mail import MailError, SheetReader, SheetSettings
from hindsent.infrastructure.mail import sprite_gateway as sheets_gateway
from hindsent.infrastructure.memory import BATCH_MAX, DELETE_MAX, Memory, MemoryFault, MemorySettings
from hindsent.infrastructure.memory import sprite_gateway as memory_gateway
from hindsent.services.reach_out import RANGES_A_CALL, tab_range


@dataclass(frozen=True)
class Seeded:
    added: tuple[str, ...]
    changed: tuple[str, ...]
    held: int  # entries that hold a code, a password or a long number
    skipped: int  # entries out of shape for a note, or crossed out


@dataclass
class Synced:
    saved: list[str] = field(default_factory=list)
    deleted: list[str] = field(default_factory=list)


def seed(planner: Planner, book: Notes, now: datetime) -> Seeded:
    """Every planner entry as a note. Crossed-out entries aren't made notes; one already made stays."""
    made, held, skipped = {}, 0, 0
    for event in planner.events:
        if event.crossed_out:
            skipped += 1
            continue
        try:
            note = notes.from_planner(event, now)
        except Held:
            held += 1
            continue
        except NotANote:
            skipped += 1
            continue
        made[note.id] = note  # the same entry read twice is one note
    added, changed = book.add(list(made.values()))
    return Seeded(tuple(added), tuple(changed), held, skipped)


def sync(book: Notes, memory: Memory, now: datetime) -> Synced:
    """Deletes, by ID, the records whose note isn't kept, then saves the kept notes the index doesn't hold as they are.
    Stops at the first call that fails, with what was done recorded."""
    done = Synced()
    unwanted: dict[str, list[str]] = {}
    for note_id, namespace in book.unwanted():
        unwanted.setdefault(namespace, []).append(note_id)
    for namespace, ids in unwanted.items():
        for start in range(0, len(ids), DELETE_MAX):
            part = ids[start : start + DELETE_MAX]
            memory.delete(namespace, part)
            book.mark_deleted(part)
            done.deleted += part
    _save(book, memory, book.unsent(), now, done)
    return done


def rebuild(book: Notes, memory: Memory, now: datetime) -> Synced:
    """The index made again from the notes, whatever it holds now."""
    done = Synced()
    gone: dict[str, list[str]] = {}
    for note_id, namespace in book.not_kept():
        gone.setdefault(namespace, []).append(note_id)
    for namespace, ids in gone.items():
        for start in range(0, len(ids), DELETE_MAX):
            memory.delete(namespace, ids[start : start + DELETE_MAX])
            done.deleted += ids[start : start + DELETE_MAX]
    book.mark_all_unsent()
    _save(book, memory, book.kept(), now, done)
    return done


def _save(book: Notes, memory: Memory, waiting: Sequence[Note], now: datetime, done: Synced) -> None:
    by_namespace: dict[str, list[notes.Record]] = {}
    for n in waiting:
        by_namespace.setdefault(n.namespace, []).append(notes.record(n))
    for records in by_namespace.values():
        for start in range(0, len(records), BATCH_MAX):
            part = records[start : start + BATCH_MAX]
            memory.put(part)
            book.mark_sent(part, now)
            done.saved += [r.id for r in part]


def recall(
    book: Notes,
    memory: Memory,
    namespace: str,
    text: str,
    top_k: int,
    now: datetime,
    kinds: Sequence[str] | None = None,
    before: date | None = None,
) -> list[Note]:
    """The kept notes most like `text`, best first, as owner.db holds them. Marks them used."""
    hits = memory.search(namespace, text, top_k, kinds, None if before is None else notes.day_number(before))
    found = book.get([h.id for h in hits])
    kept = [
        found[h.id]
        for h in hits
        if h.id in found and found[h.id].state == "kept" and found[h.id].namespace == namespace
    ]
    kept = [n for n in kept if (kinds is None or n.kind in kinds) and (before is None or n.day < before)]
    if kept:
        book.used([n.id for n in kept], now)
    return [replace(n, used_at=now) for n in kept]


def read_planner_sheet(sheets: SheetReader) -> Planner:
    """Every tab of the planner as the owner sees it. Without the layout read, crossed-out text can't be seen."""
    names = sheets.tabs("planner")
    tabs = {}
    for start in range(0, len(names), RANGES_A_CALL):
        part = names[start : start + RANGES_A_CALL]
        tabs |= dict(zip(part, sheets.values("planner", [tab_range(n) for n in part])))
    return read_planner(tabs)


def _diary(
    engine: Engine, job_id: str, now: datetime, outcome: str, memory: Memory | None, **counts: int
) -> None:
    used = {} if memory is None else {
        "calls": memory.used.calls, "embed_tokens": memory.used.embed_tokens, "read_units": memory.used.read_units,
    }  # fmt: skip
    Diary(engine).write(
        DiaryLine(
            at=now, event="memory", started_by="owner", job_id=job_id, counts=counts | used, outcome=outcome
        )
    )


def main(argv: list[str] | None = None, now: Callable[[], datetime] = lambda: datetime.now(UTC)) -> int:
    parser = argparse.ArgumentParser(prog="python -m hindsent.services.memory", description="Fleur's memory.")
    parser.add_argument("--settings", type=Path, help='a JSON file: {"memory": {...}, "sheets": {...}}')
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("seed", help="the planner's entries as notes, then a sync")
    commands.add_parser("sync", help="the index in step with the notes")
    commands.add_parser("rebuild", help="the index made again from the notes")
    look = commands.add_parser("search", help="note IDs and kinds, best first")
    look.add_argument("namespace", choices=notes.NAMESPACES)
    look.add_argument("text")
    commands.add_parser("status", help="how many notes, by namespace, kind and state")
    args = parser.parse_args(argv)

    path = owner_db(Settings().data_dir)
    upgrade_owner(path)
    engine = open_db(path)
    book = Notes(engine)
    if args.command == "status":
        for (namespace, kind, state), n in sorted(book.tally().items()):
            print(namespace, kind, state, n)
        print(
            "in the index",
            len(book.sent_hashes()),
            "waiting",
            len(book.unsent()),
            "to delete",
            len(book.unwanted()),
        )
        return 0

    given = json.loads(args.settings.read_text()) if args.settings else {}
    memory_settings = (
        MemorySettings(_env_file=None, **given["memory"]) if "memory" in given else MemorySettings()
    )
    memory = Memory(memory_settings, memory_gateway(memory_settings))
    job_id, started = f"m_{uuid.uuid4().hex[:12]}", now()
    counts: Counter[str] = Counter()
    try:
        if args.command == "seed":
            sheet_settings = (
                SheetSettings(_env_file=None, **given["sheets"]) if "sheets" in given else SheetSettings()
            )
            seeded = seed(
                read_planner_sheet(SheetReader(sheet_settings, sheets_gateway(sheet_settings))), book, started
            )
            counts |= {"added": len(seeded.added), "changed": len(seeded.changed), "held": seeded.held,
                       "skipped": seeded.skipped}  # fmt: skip
        if args.command in ("seed", "sync", "rebuild"):
            done = (rebuild if args.command == "rebuild" else sync)(book, memory, started)
            counts |= {"saved": len(done.saved), "deleted": len(done.deleted)}
        if args.command == "search":
            for n in recall(book, memory, args.namespace, args.text, memory_settings.top_k_max, started):
                print(n.id, n.kind)
    except (MemoryFault, MailError, Full) as fault:
        _diary(engine, job_id, now(), "couldnt_finish", memory, **counts)
        print(f"{job_id} couldnt_finish {type(fault).__name__}")
        return 1
    if args.command != "search":
        _diary(engine, job_id, now(), "done", memory, **counts)
        print(job_id, "done", json.dumps(dict(counts), sort_keys=True))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as fault:  # noqa: BLE001 - only its kind is printed: a traceback can hold what a call carried
        print(f"stopped: {type(fault).__name__}", file=sys.stderr)
        sys.exit(1)
