"""Dreaming, on the main Sprite (build plan, Phase 5, task 3; docs/architecture.md, Her memory, Dreaming). What is a
repeat, a clash or an old note, and what each changes, is in `domain/dreaming.py`.

One dream (`step`), holding her log's lock, so it never runs beside the daily run:

1. Plain code merges the exact repeats among her kept notes. No fork, no spend.
2. The notes made since the last dream, beside the kept notes they may repeat, and a few that may look old, go to a
   fresh fork of the rehearsal as one task, when the day's spend leaves room for one. Her answer is note numbers.
3. Plain code checks it against our own slice again, and then merges, flags and marks. A refused or failed task changes
   nothing, and the next dream looks at the same notes again.
4. Past the limit, plain code retires her own lessons that look old.
5. A dream row records where the next one starts. Each change is in `note_marks`, with the state before, so `undo`
   puts a dream back.

The index follows at the next sync, which deletes every record whose note isn't kept, by ID (services/memory.py). The
diary gets counts only: a `task` line for her task, with its tokens and cost, and a `dream` line.

    python -m hindsent.services.dreaming --settings F run   one dream, then a sync when F names her memory
    python -m hindsent.services.dreaming show [DREAM_ID]     what a dream changed, the latest by default
    python -m hindsent.services.dreaming --settings F undo DREAM_ID   puts its notes back, then a sync

The settings file is JSON: {"rehearsal": {...}, "memory": {...}, "dream": {...}} (RehearsalSettings, MemorySettings,
DreamSettings). `show` prints the notes' subjects, for the owner on the main Sprite; nothing else here prints a note's
words.
"""

import argparse
import json
import sys
import uuid
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, time
from pathlib import Path
from typing import Literal

from pydantic import Field, ValidationError
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import Engine

from hindsent.core.settings import Settings
from hindsent.domain import dreaming
from hindsent.domain.receipts import MANILA
from hindsent.infrastructure.db.engine import open_db
from hindsent.infrastructure.db.owner.migrate import owner_db, upgrade_owner
from hindsent.infrastructure.db.owner.repository import Diary, DiaryLine, Dreams, Notes
from hindsent.infrastructure.memory import Memory, MemoryFault, MemorySettings
from hindsent.infrastructure.memory import sprite_gateway as memory_gateway
from hindsent.infrastructure.sprites import Rehearsals, RehearsalSettings, SpriteError
from hindsent.services import logbook, memory
from hindsent.services.logbook import Busy

MILLION = 1_000_000
# What her rehearsal may say went wrong (model.Reason), and what we say when it says something else
FAULTS = {
    "refused", "cut_off", "no_answer", "too_many_steps", "too_long", "too_slow", "too_expensive", "unavailable",
    "rejected", "tool_failed",
}  # fmt: skip


class DreamSettings(BaseSettings):
    """A dream's own limits (architecture.md, Limits). None is a secret."""

    model_config = SettingsConfigDict(env_prefix="HINDSENT_DREAM_", extra="ignore")

    task_dollars: float = Field(0.5, gt=0, le=2)  # one task of at most 80 notes
    dollars_a_day: float = Field(5.0, gt=0, le=20)  # the daily run's, counted from the diary's task lines


@dataclass(frozen=True)
class Dreamed:
    """Her hand-in, untrusted until `dreaming.check` passes it here, and what the task used."""

    answer: dreaming.Dream
    tokens_in: int = 0
    tokens_out: int = 0
    cost: int = 0  # millionths of a dollar


class DreamFault(Exception):
    """Her task ended without a hand-in. `reason` is a word of ours, never her words. `known` says whether the fork said
    what the task used; when it didn't, the day's spend counts the most it could have cost."""

    def __init__(
        self, reason: str, tokens_in: int = 0, tokens_out: int = 0, cost: int = 0, known: bool = False
    ):
        super().__init__(reason)
        self.reason, self.tokens_in, self.tokens_out, self.cost, self.known = (
            reason, tokens_in, tokens_out, cost, known,
        )  # fmt: skip


Dreamer = Callable[[dreaming.Slice], Dreamed]


def fork_dreamer(rehearsals: Rehearsals, task_dollars: float) -> Dreamer:
    """Her dream on a fresh fork, which may spend at most `task_dollars`. The slice holds no ID of ours
    (`dreaming.to_json`); what the fork printed is checked for its shape here, and against our own slice by `step`."""

    def dream(the_slice: dreaming.Slice) -> Dreamed:
        code, printed = rehearsals.task("dream", dreaming.to_json(the_slice), task_dollars)
        try:
            answer = json.loads(printed)
        except ValueError:
            answer = None
        if not isinstance(answer, dict):
            raise DreamFault("no_answer")
        used, known = _used(answer.get("used")), isinstance(answer.get("used"), dict)
        if code != 0 or "answer" not in answer:
            fault = answer.get("fault")
            raise DreamFault(fault if fault in FAULTS else "no_answer", *used, known=known)
        try:
            return Dreamed(dreaming.Dream.model_validate(answer["answer"]), *used)
        except ValidationError:
            raise DreamFault("rejected", *used, known=known) from None

    return dream


def _used(used: object) -> tuple[int, int, int]:
    """Tokens in, tokens out and cost in millionths of a dollar, from the model module's `Used`."""
    if not isinstance(used, dict):
        return 0, 0, 0

    def number(name: str) -> float:
        value = used.get(name)
        ok = isinstance(value, int | float) and not isinstance(value, bool) and 0 <= value < 1e12
        return value if ok else 0

    tokens_in = sum(int(number(n)) for n in ("tokens_new", "tokens_saved", "tokens_cached"))
    return tokens_in, int(number("tokens_out")), round(number("dollars") * MILLION)


@dataclass
class Dreamt:
    """What one dream did, as counts and its ID."""

    dream_id: str
    outcome: Literal["done", "couldnt_finish"] = "done"
    counts: Counter = field(default_factory=Counter)


def room(engine: Engine, now: datetime, settings: DreamSettings) -> bool:
    """Whether the day's spend, in Manila, leaves room for one task."""
    day_start = datetime.combine(now.astimezone(MANILA).date(), time(0), MANILA)
    spent = Diary(engine).cost_since("task", day_start)
    return spent + settings.task_dollars * MILLION <= settings.dollars_a_day * MILLION


def step(
    engine: Engine,
    dreamer: Dreamer | None,
    now: datetime,
    job_id: str,
    started_by: str,
    has_room: bool,
    task_dollars: float,
) -> Dreamt:
    """One dream (above). Call it holding her log's lock. `dreamer` None, or no `has_room`, does plain code's part only,
    and the notes wait for the next dream."""
    if now.tzinfo is None:
        raise ValueError("a time without a time zone")
    book, dreams = Notes(engine), Dreams(engine)
    dreamt = Dreamt(f"d_{uuid.uuid4().hex[:20]}")
    counts = dreamt.counts
    for top, others in dreaming.exact_repeats(book.kept()):
        counts["merged_exact"] += book.merge(top.id, [n.id for n in others], dreamt.dream_id, now)
    since = dreams.since()
    the_slice = dreaming.make_slice(book.kept(), since, book.marked_old(), now)
    through = since
    counts["looked"], counts["new"] = len(the_slice.seen), sum(s.new for s in the_slice.seen)
    if not the_slice.seen:
        pass
    elif dreamer is None:
        counts["no_dreamer"] = 1
    elif not has_room:
        counts["spend_cap"] = 1
    else:
        marks = _dream(engine, dreamer, the_slice, dreamt, now, job_id, started_by, task_dollars)
        if marks is not None:
            through = the_slice.through
            counts |= _apply(book, marks, dreamt.dream_id, now)
    retire = dreaming.retire(book.kept(), now)
    if retire:
        counts["retired"] += book.flag([m.note_id for m in retire], "retired", dreamt.dream_id, now)
    kept = book.count()
    counts["kept"], counts["over_limit"] = kept, max(0, kept - dreaming.KEEP_MAX)
    dreams.done(dreamt.dream_id, now, through)
    return dreamt


def _dream(engine, dreamer, the_slice, dreamt, now, job_id, started_by, task_dollars):
    """Her task and plain code's check of it: the marks, or None when it failed or was refused."""
    diary, size = Diary(engine), {"notes": len(the_slice.seen)}
    try:
        dreamed = dreamer(the_slice)
    except (DreamFault, SpriteError) as fault:
        known = isinstance(fault, DreamFault) and fault.known
        used = (
            (fault.tokens_in, fault.tokens_out, fault.cost)
            if known
            else (0, 0, round(task_dollars * MILLION))
        )
        why = f"fault_{fault.reason}" if isinstance(fault, DreamFault) else "sprite_error"
        _task(diary, now, job_id, started_by, size | {why: 1, **({} if known else {"cost_unknown": 1})}, used,
              "couldnt_finish")  # fmt: skip
        dreamt.outcome, dreamt.counts[why] = "couldnt_finish", 1
        return None
    used = (dreamed.tokens_in, dreamed.tokens_out, dreamed.cost)
    try:
        marks = dreaming.plan(dreamed.answer, the_slice)
    except dreaming.NotADream:
        _task(diary, now, job_id, started_by, size | {"dream_refused": 1}, used, "couldnt_finish")
        dreamt.outcome, dreamt.counts["dream_refused"] = "couldnt_finish", 1
        return None
    _task(diary, now, job_id, started_by, size, used, "done")
    return marks


def _apply(book: Notes, marks: list[dreaming.Marked], dream_id: str, now: datetime) -> Counter:
    done: Counter = Counter()
    groups: dict[tuple[str, str | None], list[str]] = {}
    for m in marks:
        groups.setdefault((m.mark, m.other), []).append(m.note_id)
    for (mark, other), ids in sorted(groups.items(), key=lambda g: (g[0][0], g[0][1] or "")):
        if mark == "merged" and other is not None:
            done["merged"] += book.merge(other, ids, dream_id, now)
        else:
            done[mark] += book.flag(ids, mark, dream_id, now, other)
    return done


def _task(diary, at, job_id, started_by, counts, used, outcome) -> None:
    tokens_in, tokens_out, cost = used
    diary.write(
        DiaryLine(at=at, event="task", started_by=started_by, job_id=job_id, counts=counts, ids=[],
                  tokens_in=tokens_in, tokens_out=tokens_out, cost=cost, outcome=outcome)
    )  # fmt: skip


def main(argv: list[str] | None = None, now: Callable[[], datetime] = lambda: datetime.now(UTC)) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m hindsent.services.dreaming", description="Fleur's dreaming."
    )
    parser.add_argument("--settings", type=Path, help='a JSON file: {"rehearsal": {...}, "memory": {...}}')
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("run", help="one dream on a fork, then a sync")
    look = commands.add_parser("show", help="what a dream changed")
    look.add_argument("dream_id", nargs="?")
    back = commands.add_parser("undo", help="puts a dream's notes back, then a sync")
    back.add_argument("dream_id")
    args = parser.parse_args(argv)

    path = owner_db(Settings().data_dir)
    upgrade_owner(path)
    engine = open_db(path)
    book = Notes(engine)
    if args.command == "show":
        dream_id = args.dream_id or Dreams(engine).last()
        if dream_id is None:
            print("no dream yet")
            return 0
        marks = book.marks(dream_id)
        found = book.get([i for m in marks for i in (m[0], m[2]) if i])
        print(dream_id, len(marks), "changes")
        for note_id, mark, other, undone in marks:
            said = found[note_id].subject if note_id in found else ""
            beside = f" -> {other} {found[other].subject!r}" if other in found else ""
            print(mark, note_id, repr(said) + beside, "undone" if undone else "")
        return 0

    given = json.loads(args.settings.read_text()) if args.settings else {}

    def from_file(kind, name):
        return kind(_env_file=None, **given[name]) if name in given else kind()

    remember = None
    if "memory" in given:
        memory_settings = from_file(MemorySettings, "memory")
        remember = Memory(memory_settings, memory_gateway(memory_settings))
    job_id, started = f"j_{uuid.uuid4().hex[:20]}", now()
    counts: Counter = Counter()
    outcome = "done"
    try:
        with logbook.held(path):
            if args.command == "undo":
                restored, left = book.restore(args.dream_id, started)
                counts |= {"restored": restored, "left": left}
            else:
                settings = from_file(DreamSettings, "dream")
                rehearsals = Rehearsals(
                    from_file(RehearsalSettings, "rehearsal"), ledger=path.parent / "forks"
                )
                dreamt = step(engine, fork_dreamer(rehearsals, settings.task_dollars), started, job_id, "owner",
                              room(engine, started, settings), settings.task_dollars)  # fmt: skip
                counts |= dreamt.counts
                outcome = dreamt.outcome
            if remember is not None:
                synced = memory.sync(book, remember, now())
                counts |= {"saved": len(synced.saved), "deleted": len(synced.deleted)}
    except Busy:
        print(f"{job_id} refused busy")
        return 1
    except MemoryFault as fault:
        counts[f"sync_{type(fault).__name__.lower()}"] = 1
        outcome = "couldnt_finish"
    counts = Counter({k: v for k, v in counts.items() if v})
    Diary(engine).write(DiaryLine(at=now(), event="dream", started_by="owner", job_id=job_id, counts=dict(counts),
                                  outcome=outcome))  # fmt: skip
    print(job_id, outcome, json.dumps(dict(counts), sort_keys=True))
    return 0 if outcome == "done" else 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as fault:  # noqa: BLE001 - only its kind is printed: a traceback can hold what a call carried
        print(f"stopped: {type(fault).__name__}", file=sys.stderr)
        sys.exit(1)
