"""Fleur's daily run (docs/architecture.md, The daily run; build plan, Phase 4, task 1). On the main Sprite only.

`python -m hindsent.services.wake run --by automation` is what the 7:00 Manila automation starts. One job at a time
holds her log (`logbook.held`); a second one writes one diary line and ends. Then, in this order:

1. **Settle.** Any write to her tab that a crash left open is settled from the sheet first. A tab she can't account
   for stops the run before anything is read or paid for.
2. **Read mail since the cursor.** The cursor is the last message a run handled, read with an hour's overlap, or the
   time the owner chose to start from (`start`), with none. It starts from the last thing handled, never from the
   clock, so a day the automation skipped is caught up by the next run. A message already handled is skipped.
3. **Her reading.** Plain code holds back codes, full numbers and receipts sent again (`receipts.screen`). She reads
   the rest on a fresh fork of the rehearsal, 20 to a task, oldest first (`sprites.Rehearsals`), and plain code checks
   each reading again here (`receipts.outcome`). A run takes at most TASKS_MAX tasks, and a task starts only while
   the day's spend on Claude leaves room for one (architecture.md, Limits). Receipts it didn't get to wait for the
   next run: the cursor stops before the first of them.
4. **Log.** Her expenses go to her tab through the log writer (`services/logbook.py`), which skips any receipt
   already logged.
5. **Record.** Every message the run is done with goes into `mail_seen` with its outcome, and the cursor moves to the
   latest of them, in one step after the write. A crash before it means the next run reads them again, and the log
   writer skips what is already in her tab, so nothing is logged twice.
6. **Diary.** One `task` line for each of her tasks, with its tokens and cost, and one `wake_up` line for the run:
   counts and IDs only, never words of an email (safety promise 23). On the way, a `step` line as each step starts;
   the run is the current job for its whole length (`repository.job`), so each call through its traced gateways
   (`services/trace.py`, set up in `main`) and each question booked has its own line under the run's job.

A step that can't finish stops the run where it is and changes nothing after it (safety promise 21): the diary says
`couldnt_finish` and names the step. Readings that failed a check, or that she didn't hand in, are kept as `asked`,
for the owner's check-ins (Phase 4, task 2). A run longer than Fly's 30 idle seconds holds a keep-awake lease.

Then, still inside the lock: her follow-ups that are due (`services/followups.py`; the run doesn't read the planner
yet, so for now each due one is counted as unsure and waits), and the quiet-days count with her one nudge, from the
owner's sheets as typed (`services/reach_out.py`). A sheet that step can't read changes nothing there, and the run
says it couldn't finish.

The planner is read by the owner's confirmed map of it, or by spike 3's reader until there is one, and she maps it in a
fork when there is none or its layout changed, for the owner's yes (`services/planner_map.py`).

Her memory, when the settings name it (`services/memory.py`): after the planner is read, each of its entries becomes a
note, and the index is synced with her notes. Nothing here reads an email. One that can't be reached is counted in the
diary and changes nothing more: she works on without it, and the next run's sync finishes the index. Her look-ahead
then gets the past expenses around the past entries her memory finds like the coming ones, and the latest 400 when it
finds none or can't be reached (`overnight.like_before`).

Last, and only when every step before it finished, her dreaming (`services/dreaming.py`): plain code merges exact
repeats, she looks at the notes made since the last dream on one fork within the day's spend, and plain code checks
each finding before a note changes. With her memory the index is synced after it, so a merged note is out of every
search before the note goes. One that fails changes no note of hers, and the run says it couldn't finish.

Her limits and the owner's pause hold the whole run (services/limits.py; build plan, Phase 8, task 4). A task on a
fork starts only while what her tasks spent today and in the last hour leaves room for the most it may cost; at
either limit it waits for the next run, and the diary and the note say which limit. Her calls to Gmail and Sheets,
and to Pinecone, are counted against the day's caps as her trace writes them: at Composio's the run stops where it
is, at Pinecone's she works on without her memory. Paused, the run does nothing at all past reading the switch, and
it reads the switch again before each step and each task; the log and its record are never split by it.

Still to join the run: reading the planner for her follow-ups, and `public_status` (Phase 9).
"""

import argparse
import json
import re
import sys
import uuid
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Literal

from pydantic import Field, ValidationError
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import Engine

from hindsent.core.settings import Settings
from hindsent.domain import lookahead, plannermap, receipts, sheetmap
from hindsent.domain.logbook import LogRow, NotARow, from_outcome
from hindsent.domain.planner import Planner
from hindsent.domain.receipts import MANILA, Readings, Receipt, Remembered
from hindsent.infrastructure.db.engine import open_db
from hindsent.infrastructure.db.owner.migrate import owner_db, upgrade_owner
from hindsent.infrastructure.db.owner.repository import (
    Diary,
    DiaryLine,
    Full,
    Handled,
    LogWrites,
    MailSeen,
    Notes,
    SheetMaps,
    job,
)
from hindsent.infrastructure.mail import (
    InboxReader,
    InboxSettings,
    LogWriter,
    MailError,
    MailReader,
    MailSettings,
    SheetSettings,
    inbox_gateway,
    sprite_gateway,
)
from hindsent.infrastructure.memory import Memory, MemoryFault, MemorySettings
from hindsent.infrastructure.memory import sprite_gateway as memory_gateway
from hindsent.infrastructure.sprites import (
    Rehearsals,
    RehearsalSettings,
    SpriteError,
    post_here,
    run_here,
    what_it_spent,
)
from hindsent.services import (
    corrections,
    dreaming,
    followups,
    logbook,
    outcomes,
    overnight,
    planner_map,
    reach_out,
    review,
    sheet_map,
    site_copy,
)
from hindsent.services import memory as remember
from hindsent.services.limits import (
    TROUBLES,
    AgentMailDayCap,
    Allowance,
    ComposioDayCap,
    Limits,
    LiveLimits,
    Paused,
    PineconeDayCap,
    paused,
    room,
)
from hindsent.services.logbook import Busy, Stuck
from hindsent.services.trace import Tracer

OVERLAP = timedelta(hours=1)  # mail is read from an hour before the last message handled
WORDS_DAYS = 40  # receipts sent again are looked for among this many days of handled mail; screen uses 10
MILLION = 1_000_000
# What her rehearsal may say went wrong (model.Reason), and what we say when it says something else
FAULTS = {
    "refused", "cut_off", "no_answer", "too_many_steps", "too_long", "too_slow", "too_expensive", "unavailable",
    "rejected", "tool_failed",
}  # fmt: skip


class WakeSettings(BaseSettings):
    """The run's own limits (architecture.md, Limits). None is a secret."""

    model_config = SettingsConfigDict(env_prefix="HINDSENT_WAKE_", extra="ignore")

    tasks_max: int = Field(10, ge=1, le=50)  # of 20 receipts each: a skipped week fits in one run
    # what one task may cost on Claude; what the run may spend in a day and an hour is her limits' (limits.py)
    task_dollars: float = Field(
        2.0, gt=0, le=10
    )  # what one task may cost: a task starts only with this much left
    lease_minutes: int = Field(30, ge=5, le=60)
    look_ahead: bool = True  # her look-ahead, one task a run, when the settings name a planner
    dream: bool = True  # her dreaming, last, when every step before it finished (services/dreaming.py)
    # what her dream's one task may cost, within the day's spend
    dream_dollars: float = Field(0.5, gt=0, le=2)


@dataclass(frozen=True)
class Reading:
    """Her hand-in for one task, untrusted until `receipts.outcome` checks it, and what the task used."""

    readings: Readings
    tokens_in: int = 0
    tokens_out: int = 0
    cost: int = 0  # millionths of a dollar


class ReadFault(Exception):
    """Her task ended without a hand-in. `reason` is a word from FAULTS, never her words. `known` says whether the fork
    said what the task used; when it didn't, the run counts the most it could have cost."""

    def __init__(
        self, reason: str, tokens_in: int = 0, tokens_out: int = 0, cost: int = 0, known: bool | None = None
    ):
        super().__init__(reason)
        self.reason, self.tokens_in, self.tokens_out, self.cost = reason, tokens_in, tokens_out, cost
        self.known = bool(tokens_in or tokens_out or cost) if known is None else known


# A task's receipts, the plan's lines, the time, and the owner's notes for those receipts (services/corrections.py)
Reader = Callable[[Sequence[Receipt], Sequence[str], datetime, Sequence[Remembered]], Reading]


def fork_reader(rehearsals: Rehearsals, task_dollars: float) -> Reader:
    """Her reading of one task, on a fresh fork, which may spend at most `task_dollars` on Claude. What the fork
    printed is checked for its shape only: the readings are checked against the emails by the caller."""

    def read(
        batch: Sequence[Receipt], lines: Sequence[str], now: datetime, remembered: Sequence[Remembered] = ()
    ) -> Reading:
        day = now.astimezone(MANILA).date()
        code, printed = rehearsals.task("read", receipts.to_json(batch, lines, day, remembered), task_dollars)
        try:
            answer = json.loads(printed)
        except ValueError:
            answer = None
        if not isinstance(answer, dict):
            raise ReadFault("no_answer")
        used, known = _used(answer.get("used")), isinstance(answer.get("used"), dict)
        if code != 0 or "answer" not in answer:
            fault = answer.get("fault")
            raise ReadFault(fault if fault in FAULTS else "no_answer", *used, known=known)
        try:
            return Reading(Readings.model_validate(answer["answer"]), *used)
        except ValidationError:
            raise ReadFault("rejected", *used, known=known) from None

    return read


@dataclass(frozen=True)
class Looked:
    """Her look-ahead answer, untrusted until `lookahead.check` passes it again here, and what the task used."""

    answer: lookahead.Answer
    tokens_in: int = 0
    tokens_out: int = 0
    cost: int = 0


Looker = Callable[[lookahead.Slice], Looked]


def fork_looker(rehearsals: Rehearsals, task_dollars: float) -> Looker:
    """Her look-ahead on a fresh fork, which may spend at most `task_dollars`. The slice that goes holds no tab,
    cell or ref of ours (`lookahead.to_json`); her answer is checked against our own slice by the caller."""

    def look(the_slice: lookahead.Slice) -> Looked:
        code, printed = rehearsals.task("look-ahead", lookahead.to_json(the_slice), task_dollars)
        try:
            answer = json.loads(printed)
        except ValueError:
            answer = None
        if not isinstance(answer, dict):
            raise ReadFault("no_answer")
        used, known = _used(answer.get("used")), isinstance(answer.get("used"), dict)
        if code != 0 or "answer" not in answer:
            fault = answer.get("fault")
            raise ReadFault(fault if fault in FAULTS else "no_answer", *used, known=known)
        try:
            return Looked(lookahead.Answer.model_validate(answer["answer"]), *used)
        except ValidationError:
            raise ReadFault("rejected", *used, known=known) from None

    return look


def fork_mapper(rehearsals: Rehearsals, task_dollars: float) -> sheet_map.Mapper:
    """Her map of the budget sheet, on a fresh fork, which may spend at most `task_dollars` on Claude. What the fork
    printed is checked for its shape only: the map is checked against the sheet by the caller (`sheet_map.step`)."""

    def map_it(tabs: Sequence[sheetmap.SeenTab]) -> sheet_map.MapReading:
        code, printed = rehearsals.task("map", sheetmap.to_json(tabs), task_dollars)
        try:
            answer = json.loads(printed)
        except ValueError:
            answer = None
        if not isinstance(answer, dict):
            raise sheet_map.MapFault("no_answer")
        used, known = _used(answer.get("used")), isinstance(answer.get("used"), dict)
        if code != 0 or "answer" not in answer:
            fault = answer.get("fault")
            raise sheet_map.MapFault(fault if fault in FAULTS else "no_answer", *used, known=known)
        try:
            return sheet_map.MapReading(sheetmap.Given.model_validate(answer["answer"]), *used)
        except ValidationError:
            raise sheet_map.MapFault("rejected", *used, known=known) from None

    return map_it


def fork_planner_mapper(rehearsals: Rehearsals, task_dollars: float) -> planner_map.Mapper:
    """Her map of the planner, on a fresh fork, which may spend at most `task_dollars` on Claude. What the fork printed
    is checked for its shape only: the map is checked against the planner by the caller (`planner_map.step`)."""

    def map_it(tabs: Sequence[plannermap.SeenTab]) -> planner_map.MapReading:
        code, printed = rehearsals.task("planner-map", sheetmap.to_json(tabs), task_dollars)
        try:
            answer = json.loads(printed)
        except ValueError:
            answer = None
        if not isinstance(answer, dict):
            raise planner_map.MapFault("no_answer")
        used, known = _used(answer.get("used")), isinstance(answer.get("used"), dict)
        if code != 0 or "answer" not in answer:
            fault = answer.get("fault")
            raise planner_map.MapFault(fault if fault in FAULTS else "no_answer", *used, known=known)
        try:
            return planner_map.MapReading(plannermap.Given.model_validate(answer["answer"]), *used)
        except ValidationError:
            raise planner_map.MapFault("rejected", *used, known=known) from None

    return map_it


def _used(used: object) -> tuple[int, int, int]:
    """Tokens in, tokens out and cost in millionths of a dollar, from the model module's `Used`."""
    if not isinstance(used, dict):
        return 0, 0, 0

    def number(name: str) -> float:
        value = used.get(name)
        return (
            value
            if isinstance(value, int | float) and not isinstance(value, bool) and 0 <= value < 1e12
            else 0
        )

    tokens_in = sum(int(number(n)) for n in ("tokens_new", "tokens_saved", "tokens_cached"))
    return tokens_in, int(number("tokens_out")), round(number("dollars") * MILLION)


@dataclass
class Ran:
    """What one run did, as the diary keeps it."""

    job_id: str
    outcome: Literal["done", "nothing_to_do", "refused", "couldnt_finish"] = "done"
    counts: Counter = field(default_factory=Counter)
    ids: list[str] = field(default_factory=list)
    trouble: str | None = None  # for the note: the step that couldn't finish, as a word of brief.Trouble
    planner: Planner | None = None  # as read this morning
    coming: list[lookahead.Unbudgeted] | None = (
        None  # from this morning's look-ahead; None when it didn't run
    )
    memory: Memory | None = (
        None  # her memory this morning; None when the settings name none or it couldn't be reached
    )
    steps: Callable[[str], None] | None = None  # writes a step's diary line as it starts
    is_paused: Callable[[], bool] | None = None  # reads the owner's switch now


# The two steps the pause never comes between: her expenses written, and the mail they came from marked handled
UNSPLIT = ("log", "record")


def _step(ran: Ran, name: str) -> None:
    """The run reached a step: counted for its own line, and a `step` line now, so the run can be followed. Paused
    meanwhile, the run stops here instead (`Paused`), unless the step finishes what the one before began."""
    if name not in UNSPLIT and ran.is_paused is not None and ran.is_paused():
        raise Paused()
    ran.counts[f"step_{name}"] = 1
    if ran.steps is not None:
        ran.steps(name)


Clock = Callable[[], datetime]


def wake(
    path: Path,
    engine: Engine,
    mail: Callable[[], MailReader],
    writer: LogWriter,
    reader: Reader,
    clock: Clock,
    started_by: Literal["automation", "owner"],
    settings: WakeSettings,
    lease: Rehearsals | None = None,
    looker: Looker | None = None,
    mapper: sheet_map.Mapper | None = None,
    memory: Callable[[], Memory] | None = None,
    dreamer: dreaming.Dreamer | None = None,
    limits: Limits | None = None,
    planner_mapper: planner_map.Mapper | None = None,
) -> Ran:
    """One daily run, holding her log. Whatever happens, it ends with one diary line, and, unless another job held the
    log, with the morning's note (`overnight.write_note`). Every line written meanwhile names its job (`trace`).
    `limits` are what her tasks may spend (her live limits, read again at each check, when None)."""
    ran = Ran(f"j_{uuid.uuid4().hex[:20]}")
    with job(ran.job_id, started_by):
        return _wake(ran, path, engine, mail, writer, reader, clock, started_by, settings, lease, looker, mapper,
                     memory, dreamer, limits or LiveLimits(), planner_mapper)  # fmt: skip


def _wake(ran, path, engine, mail, writer, reader, clock, started_by, settings, lease, looker, mapper, memory,
          dreamer, limits, planner_mapper=None) -> Ran:  # fmt: skip
    diary = Diary(engine)

    def step(name: str) -> None:
        diary.write(DiaryLine(at=clock(), event="step", started_by=started_by, job_id=ran.job_id,
                              counts={f"step_{name}": 1}, outcome="started"))  # fmt: skip

    ran.steps = step
    ran.is_paused = lambda: paused(engine)
    try:
        with logbook.held(path):
            # Paused, she does nothing past this: no lease, no call, no step. The note still says why
            held_back = ran.is_paused()
            leased = lease is not None and not held_back
            if leased:
                ran.counts["lease"] = int(lease.keep_awake(settings.lease_minutes))
            try:
                if held_back:
                    raise Paused()
                _run(ran, engine, mail, writer, reader, clock, started_by, settings, lease, looker, mapper, memory,
                     dreamer, limits, planner_mapper)  # fmt: skip
            except Paused:
                started = any(k.startswith("step_") for k in ran.counts)
                ran.outcome = "couldnt_finish" if started else "refused"
                ran.counts["paused"], ran.trouble = 1, TROUBLES["paused"]
            # today's calls to Gmail and Sheets, or to her own inbox, are used: she stops where she is
            except (ComposioDayCap, AgentMailDayCap) as fault:
                ran.outcome = "couldnt_finish"
                ran.counts[_name(fault)] = 1
                ran.trouble = TROUBLES["composio_day_cap"]
            except (MailError, Stuck, SpriteError, NotARow, ReadFault) as fault:
                ran.outcome = "couldnt_finish"
                ran.counts[_name(fault)] = 1
                ran.trouble = ran.trouble or _trouble(ran)
            except Busy:
                ran.trouble = ran.trouble or _trouble(ran)
                raise
            except Exception:
                ran.outcome = "couldnt_finish"
                ran.counts["crashed"] = 1
                ran.trouble = ran.trouble or _trouble(ran)
                raise
            finally:
                _note(ran, engine, clock)
                if leased:
                    lease.release()
    except Busy:  # another job holds her log, or a write is too recent to settle: nothing was changed
        ran.outcome, ran.counts["busy"] = "refused", 1
    except Exception:
        _diary(diary, ran, clock(), started_by)
        raise
    _diary(diary, ran, clock(), started_by)
    return ran


def _empty(inbox: InboxReader, message_ids: list[str], counts: Counter) -> None:
    """Takes out of her own inbox the mail this run recorded as handled, and what nobody vouched for: the owner's own
    copy stays in their mail. Gmail's confirmations stay, for the owner. One that can't be taken out is counted and
    the rest wait: the next run knows a handled one already, and sets aside the rest again."""
    calls = inbox.calls
    try:
        for message_id in dict.fromkeys(message_ids):
            inbox.delete(message_id)
            counts["inbox_deleted"] += 1
    except (MailError, AgentMailDayCap) as fault:
        counts["inbox_not_deleted"] = len(dict.fromkeys(message_ids)) - counts["inbox_deleted"]
        counts[_name(fault)] = 1
    finally:
        counts["mail_calls"] += inbox.calls - calls


# The step a run had reached, to the word the note says it by
STEPS = {
    "step_settle": "log", "step_plan": "sheets", "step_map": "thinking", "step_corrections": "sheets", "step_mail": "mail", "step_read": "thinking", "step_log": "log",
    "step_record": "other", "step_planner": "planner", "step_planner_map": "thinking", "step_memory": "other", "step_followups": "other", "step_reach_out": "sheets",
    "step_outcomes": "sheets", "step_review": "other", "step_look_ahead": "thinking", "step_dream": "memory",
}  # fmt: skip


def _trouble(ran: Ran) -> str:
    reached = [step for step in STEPS if ran.counts.get(step)]
    return STEPS[reached[-1]] if reached else "other"


def _note(ran: Ran, engine: Engine, clock: Clock) -> None:
    """The morning's note, written whatever the run did. One that can't be written is counted, never raised: the
    run's own fault, if any, is the one the diary keeps."""
    if ran.counts.get("no_start"):
        ran.trouble = "no_start"
    try:
        overnight.write_note(engine, clock(), ran.job_id, ran.outcome, ran.trouble, ran.coming, ran.planner)
        ran.counts["note"] = 1
    except Exception:  # noqa: BLE001 - counted; the note at 8:00 says no run made one
        ran.counts["note_unwritten"] = 1


def _run(
    ran, engine, mail, writer, reader, clock, started_by, settings, lease, looker, mapper, memory=None,
    dreamer=None, limits=None, planner_mapper=None,
) -> None:  # fmt: skip
    limits = limits or LiveLimits()
    seen, book, diary, counts = MailSeen(engine), LogWrites(engine), Diary(engine), ran.counts
    ran.memory = None if memory is None else memory()  # one for the whole run, within its calls
    cursor = seen.cursor()
    if cursor is None:  # the owner hasn't said where her reading starts
        ran.outcome, counts["no_start"] = "refused", 1
        return

    # 1. Settle what a crash left open, before anything is read or paid for
    _step(ran, "settle")
    settled = logbook.finish(writer, book, clock())
    counts["settled_done"], counts["settled_not_written"] = len(settled.done), len(settled.not_written)
    ran.ids += [*settled.done, *settled.not_written]

    # A fork that a killed run left is deleted first. What its task spent was never written down, so it counts
    # against the day's spend as the most a task may cost
    if lease is not None:
        try:
            swept = lease.sweep()
        except SpriteError as fault:
            swept, counts[_name(fault)] = 0, 1
        if swept:
            counts["forks_swept"] = swept
            _task(diary, ran, clock(), started_by, 0, 0, 0, swept * round(settings.task_dollars * MILLION),
                  "couldnt_finish", "killed", True, kind="forks", size=swept)  # fmt: skip

    # 2. Her line names, by the owner's confirmed map of their sheet, and her map when it needs one
    # (services/sheet_map.py). Then the mail since the cursor
    _step(ran, "plan")
    for_run = sheet_map.plan(engine, writer)
    plan = for_run.plan
    counts["plan_lines"], counts["plan_problems"] = len(plan.lines), len(plan.problems)
    counts[f"plan_by_{for_run.by}"] = 1
    if mapper is not None and not sheet_map.sure(for_run):
        _step(ran, "map")
        blocked = room(engine, clock(), settings.task_dollars, limits)
        mapped = sheet_map.step(engine, writer, mapper, for_run, clock(), ran.job_id, started_by, blocked is None,
                                settings.task_dollars, cap=blocked or "spend_cap")  # fmt: skip
        counts.update(mapped.counts)
        ran.ids += mapped.ids
        if mapped.outcome != "done":
            ran.outcome = "couldnt_finish"
    if not plan.lines:  # with no lines she would put every expense on none: wait until the plan can be read
        ran.outcome = "couldnt_finish"
        return
    lines = tuple(line.name for line in plan.lines)

    # 2b. What the owner changed since the last run, in her rows and in the plan: noted now, so today's receipts are
    # read with it, and asked about in the note (services/corrections.py). Her tab can't be read: the run stops here
    _step(ran, "corrections")
    basis = {"map": _confirmed(engine), "layout": "layout"}.get(for_run.by)
    corrected = corrections.step(engine, writer.tab(), plan, basis, clock(), ran.job_id)
    counts.update(corrected.counts)
    ran.ids += corrected.ids

    _step(ran, "mail")
    since = cursor.since - OVERLAP if cursor.set_by == "run" else cursor.since
    reader_of_mail = mail()
    try:
        copy = reader_of_mail.copy(since)
    finally:
        counts["mail_calls"] = reader_of_mail.calls
    inbox = reader_of_mail.last if isinstance(reader_of_mail, InboxReader) else None
    if inbox is not None:  # her own inbox: what nobody vouched for, and Gmail's confirmations, by count
        counts["set_aside"], counts["confirmations"] = len(inbox.set_aside), len(inbox.confirmations)
    listed = [lm.message for lm in copy.messages]
    known = seen.known([m.id for m in listed] + list(copy.unreadable))
    new = sorted((m for m in listed if m.id not in known), key=lambda m: (m.received_at, m.id))
    unreadable = sorted(set(copy.unreadable) - known)
    counts["mail_listed"], counts["mail_new"], counts["unreadable"] = len(listed), len(new), len(unreadable)

    # 3. Plain code screens, she reads, plain code checks
    _step(ran, "read")
    now = clock()
    last = {
        w: at.astimezone(MANILA).date()
        for w, at in seen.words_since(now - timedelta(days=WORDS_DAYS)).items()
    }
    screened = receipts.screen(new, last)
    outcome: dict[str, str] = {m.id: "sent" for m in new if m.direction != "received"}
    outcome |= {h.message_id: f"held_{h.why}" for h in screened.held}
    outcome |= dict.fromkeys(screened.repeats, "repeat")
    words = {m.id: receipts.fingerprint(m) for m in new if outcome.get(m.id) in (None, "repeat")}
    rows: list[LogRow] = []
    tasks = receipts.batches(screened.receipts)
    lease_at = clock()
    for n, batch in enumerate(tasks):
        if n >= settings.tasks_max:
            counts["tasks_left"] = len(tasks) - n
            break
        # paused meanwhile: what she read so far is logged and recorded, and the next step stops the run
        if ran.is_paused is not None and ran.is_paused():
            counts["tasks_left"] = len(tasks) - n
            break
        blocked = room(engine, clock(), settings.task_dollars, limits)
        if blocked:
            counts[blocked], counts["tasks_left"] = 1, len(tasks) - n
            ran.trouble = ran.trouble or TROUBLES[blocked]
            break
        if lease is not None and clock() - lease_at > timedelta(minutes=settings.lease_minutes / 2):
            lease.keep_awake(settings.lease_minutes)
            lease_at = clock()
        try:
            remembered = corrections.remembered(Notes(engine), batch, clock())
            counts["notes_given"] += len(remembered)
            reading = reader(batch, lines, clock(), remembered)
        except (ReadFault, SpriteError) as fault:
            # what it spent, or when that didn't come back, the most it could have spent, for the day's cap
            used, cost_known = what_it_spent(fault, settings.task_dollars)
            unknown = not cost_known
            if unknown:
                counts["cost_unknown"] = 1
            _task(diary, ran, clock(), started_by, len(batch), *used, "couldnt_finish", _name(fault), unknown)
            ran.outcome, counts["tasks_failed"], counts["tasks_left"] = "couldnt_finish", 1, len(tasks) - n
            ran.trouble = ran.trouble or "thinking"
            counts[_name(fault)] = 1
            break
        _task(
            diary, ran, clock(), started_by, len(batch), reading.tokens_in, reading.tokens_out, reading.cost
        )
        counts["tasks"] += 1
        readings, ruled = review.on_rules(engine, reading.readings, lines)  # the owner's shop rules, then
        readings, moved = corrections.on_lines(Notes(engine), readings, lines, clock())  # notes word for word
        counts["lines_from_rules"] += ruled
        counts["lines_from_notes"] += moved
        checked = receipts.outcome(readings, batch, lines)
        outcome |= dict.fromkeys(checked.asked, "asked")
        outcome |= dict(checked.not_spending)
        for message_id, row in zip(checked.logged, checked.rows, strict=True):
            try:
                rows.append(from_outcome(row))
                outcome[message_id] = "logged"
            except NotARow:  # a reading plain code passed that still can't be a row: the owner is asked
                outcome[message_id] = "asked"

    # Done with: every message before the first receipt she didn't get to. The rest wait for the next run
    unread = [m for m in new if m.id not in outcome]
    cut = (unread[0].received_at, unread[0].id) if unread else None
    done = [m for m in new if cut is None or (m.received_at, m.id) < cut]
    counts["waiting"] = len(new) - len(done)

    # 4. Her expenses to her tab
    if rows:
        _step(ran, "log")
        written = logbook.write(rows, writer, book, clock())
        for message_id in written.skipped:
            outcome[message_id] = "already_logged"
        counts["rows_written"] = written.rows
        ran.ids += list(written.writes)

    # 5. Record what is done, and move the cursor
    _step(ran, "record")
    handled = [Handled(m.id, m.received_at, words.get(m.id), outcome[m.id]) for m in done]
    handled += [Handled(i, None, None, "unreadable") for i in unreadable]
    seen.record(handled, ran.job_id, clock())
    counts.update(Counter(h.outcome for h in handled if h.outcome != "unreadable"))
    if inbox is not None:
        # this run's, and any an earlier run handled but couldn't take out
        done_with = [h.message_id for h in handled] + sorted(known)
        theirs = [inbox.ids[i] for i in done_with if i in inbox.ids]
        _empty(reader_of_mail, theirs + list(inbox.set_aside), counts)

    # 6. The planner, read whole with its layout, for her follow-ups and the look-ahead: by the owner's confirmed map
    # of it, or by spike 3's reader until there is one, and her map when it needs one (services/planner_map.py). One
    # that can't be read changes nothing: no follow-up runs or is cancelled, and there is no look-ahead
    _step(ran, "planner")
    for_planner = None
    try:
        for_planner = planner_map.planner(engine, writer)
        ran.planner = for_planner.planner
    except MailError as fault:
        counts["planner_unread"], counts[_name(fault)] = 1, 1
        ran.outcome, ran.trouble = "couldnt_finish", ran.trouble or "planner"
    if ran.planner is not None:
        counts["planner_events"], counts["planner_problems"] = (
            len(ran.planner.events),
            len(ran.planner.problems),
        )
        counts[f"planner_by_{for_planner.by}"] = 1
    if planner_mapper is not None and for_planner is not None and not planner_map.sure(for_planner):
        _step(ran, "planner_map")
        blocked = room(engine, clock(), settings.task_dollars, limits)
        mapped = planner_map.step(engine, planner_mapper, for_planner, clock(), ran.job_id, started_by,
                                  blocked is None, settings.task_dollars, cap=blocked or "spend_cap")  # fmt: skip
        counts.update(mapped.counts)
        ran.ids += mapped.ids
        if mapped.outcome != "done":
            ran.outcome = "couldnt_finish"

    # 6b. Her memory: the planner's entries as notes, and the index in step with her notes (services/memory.py). One
    # that can't be reached is counted, and she works on without it
    _remember(ran, engine, clock)

    # 7. Her follow-ups that are due, checked against the planner as read this morning (services/followups.py)
    _step(ran, "followups")
    due = followups.run_due(engine, clock(), ran.planner)
    counts.update(due)

    # 8. Did the owner touch their sheets? The quiet-days count, and her one nudge after three (services/reach_out.py).
    # A sheet it can't read changes nothing there, and the run says it couldn't finish
    _step(ran, "reach_out")
    try:
        reached = reach_out.step(engine, writer, clock())
    finally:
        counts["sheet_calls"] = writer.calls
    counts.update(reached.counts)
    ran.ids += reached.ids
    if reached.outcome != "done":
        ran.outcome, ran.trouble = "couldnt_finish", ran.trouble or "sheets"

    # 8a. This month's standing for her site, counted from her tab after today's logging and the plan read above
    # (services/site_copy.py). Her tab out of reach is counted and changes nothing, and the run goes on
    _step(ran, "site_copy")
    try:
        counts.update(site_copy.step(engine, writer.tab, plan, clock(), ran.job_id))
    finally:
        counts["sheet_calls"] = writer.calls

    # 8b. How last month ended, settled once a few days into this one, from her tab as it is now, with the logs,
    # corrections and judgements that led to it (services/outcomes.py). Only on a morning a month is due; her tab out
    # of reach leaves it for the next run, and the run goes on
    months_settled = 0
    if outcomes.due(engine, clock()):
        _step(ran, "outcomes")
        try:
            ended = outcomes.step(engine, writer.tab, clock(), ran.job_id, started_by)
        finally:
            counts["sheet_calls"] = writer.calls
        counts.update(ended.counts)
        ran.ids += ended.ids
        months_settled = ended.counts["months_settled"]

    # 8c. Her weekly self-review, on the first run on or after a Monday: plain code groups the week before's repeated
    # failures, from her trace and the owner's corrections in owner.db, into issues, each with one fix for the owner
    # to accept (services/review.py). Owner.db refusing it leaves the week for the next run, and the run goes on
    if review.due(engine, clock()):
        _step(ran, "review")
        reviewed = review.step(engine, clock(), ran.job_id, started_by)
        counts.update(reviewed.counts)
        ran.ids += reviewed.ids

    # 9. The look-ahead: one task on a fork, within the day's spend, then her follow-ups booked under the cap
    booked = _look_ahead(ran, engine, writer, plan, clock, started_by, settings, lease, looker, limits)
    counts["sheet_calls"] = writer.calls
    if (
        ran.coming is not None
    ):  # 9a. what it found, for her site (services/site_copy.py); the last look stays if not
        counts.update(site_copy.look(engine, ran.coming, clock(), ran.job_id))

    # 10. Her dreaming, last, and only when every step before it finished: plain code merges exact repeats, she looks at
    # the notes made since the last dream on a fork within the day's spend, and plain code checks each finding before
    # a note changes (services/dreaming.py). The index follows at once when her memory is here
    changed = _dream(ran, engine, clock, started_by, settings, lease, dreamer, limits)
    acted = (
        due["followups_run"] or due["followups_cancelled"] or reached.counts.get("sheets_changed")
        or reached.counts.get("nudges") or reached.counts.get("nudges_dropped") or booked or changed
        or months_settled
    )  # fmt: skip
    if ran.outcome == "done" and not (new or unreadable or settled.done or settled.not_written or acted):
        ran.outcome = "nothing_to_do"


def _confirmed(engine: Engine) -> str | None:
    confirmed = SheetMaps(engine).confirmed()
    return None if confirmed is None else confirmed.id


def _remember(ran: Ran, engine: Engine, clock: Clock) -> None:
    """Seeds her notes from the planner as read this morning, then syncs the index. Nothing here reads an email. A
    failure is counted and changes nothing more: the notes stay, and the next run's sync finishes the index."""
    counts = ran.counts
    if ran.memory is None:
        return
    _step(ran, "memory")
    index = ran.memory
    book = Notes(engine)
    try:
        if ran.planner is not None:
            seeded = remember.seed(ran.planner, book, clock())
            counts["notes_added"], counts["notes_changed"] = len(seeded.added), len(seeded.changed)
            counts["notes_held"] = seeded.held
        synced = remember.sync(book, index, clock())
        counts["memory_saved"], counts["memory_deleted"] = len(synced.saved), len(synced.deleted)
    except (MemoryFault, Full, PineconeDayCap) as fault:
        counts["memory_unavailable"], counts[_name(fault)] = 1, 1
        ran.memory = None
    finally:
        counts["memory_calls"] = index.used.calls
        counts["memory_embed_tokens"] = index.used.embed_tokens


def _dream(ran, engine, clock, started_by, settings, lease, dreamer, limits) -> int:
    """One dream, holding the run's lock. Its own counts go in a `dream` diary line under the run's job, when it had
    anything to look at; the run's line keeps four of them. A task that failed or was refused changes no note, and the run says it couldn't finish. Gives
    how many notes changed."""
    counts = ran.counts
    if not settings.dream or ran.outcome != "done":
        return 0
    _step(ran, "dream")
    now = clock()
    blocked = room(engine, now, settings.dream_dollars, limits)
    if dreamer is not None and lease is not None:
        lease.keep_awake(settings.lease_minutes)
    dreamt = dreaming.step(engine, dreamer, now, ran.job_id, started_by, blocked is None, settings.dream_dollars,
                           cap=blocked or "spend_cap")  # fmt: skip
    did = {k: v for k, v in dreamt.counts.items() if v}
    if did.keys() - {"kept", "over_limit"}:  # a night with nothing new and nothing to merge keeps no line
        Diary(engine).write(DiaryLine(at=clock(), event="dream", started_by=started_by, job_id=ran.job_id, counts=did,
                                      outcome=dreamt.outcome))  # fmt: skip
    changed = sum(dreamt.counts[k] for k in ("merged_exact", "merged", "clashing", "old", "retired"))
    counts["dream_looked"], counts["dream_changed"] = dreamt.counts["looked"], changed
    counts["dream_kept"], counts["dream_over_limit"] = dreamt.counts["kept"], dreamt.counts["over_limit"]
    if blocked and dreamt.counts[blocked]:
        counts[f"dream_{blocked}"] = 1
        ran.trouble = ran.trouble or TROUBLES[blocked]
    if dreamt.outcome != "done":
        counts["dream_failed"] = 1  # the last step: the note says only that her notes weren't tidied
        ran.outcome, ran.trouble = "couldnt_finish", ran.trouble or "memory"
    if changed and ran.memory is not None:
        _sync(ran, engine, clock)
    return changed


def _sync(ran: Ran, engine: Engine, clock: Clock) -> None:
    """The index in step with her notes after a dream: merged, clashing and retired notes leave it, by ID. A failure is
    counted and changes nothing more; the next run's sync finishes it, and recall uses kept notes only meanwhile."""
    counts, index = ran.counts, ran.memory
    try:
        synced = remember.sync(Notes(engine), index, clock())
        counts["memory_saved"] += len(synced.saved)
        counts["memory_deleted"] += len(synced.deleted)
    except (MemoryFault, Full, PineconeDayCap) as fault:
        counts["memory_unavailable"], counts[_name(fault)] = 1, 1
        ran.memory = None
    finally:
        counts["memory_calls"] = index.used.calls
        counts["memory_embed_tokens"] = index.used.embed_tokens


def _like_before(ran: Ran, engine: Engine, the_slice, past, clock: Clock):
    """The slice with the past expenses around the past entries her memory finds like the coming ones
    (`overnight.like_before`), or as it was when there is no memory, it finds nothing or can't be reached. Only the
    days of what it finds are used, so nothing from a note reaches the rehearsal."""
    if ran.memory is None:
        return the_slice
    counts, index = ran.counts, ran.memory
    try:
        recalled = overnight.like_before(engine, index, the_slice, clock())
    except (MemoryFault, PineconeDayCap) as fault:
        counts["memory_unavailable"], counts[_name(fault)] = 1, 1
        ran.memory = None
        return the_slice
    finally:
        counts["memory_calls"] = index.used.calls
        counts["memory_embed_tokens"] = index.used.embed_tokens
    counts["recall_searched"], counts["recall_held"] = recalled.searched, recalled.held
    counts["recall_found"] = recalled.found
    near = lookahead.around(the_slice, past, recalled.spans)
    counts["past_near"] = int(near is not the_slice)
    return near


def _look_ahead(ran, engine, writer, plan, clock, started_by, settings, lease, looker, limits) -> int:
    """Her look-ahead, when there is a planner: what's coming with no line goes to the note, and the follow-ups she
    asks for are booked. Gives how many were booked."""
    counts, diary = ran.counts, Diary(engine)
    if looker is None or not settings.look_ahead or ran.planner is None:
        return 0
    _step(ran, "look_ahead")
    now = clock()
    try:
        past, unread = overnight.past(writer.tab())
    except MailError as fault:
        counts["past_unread"], counts[_name(fault)] = 1, 1
        ran.outcome, ran.trouble = "couldnt_finish", ran.trouble or "sheets"
        return 0
    counts["past_expenses"], counts["past_problems"] = len(past), unread
    the_slice = overnight.make_slice(engine, ran.planner, plan.lines, past, now)
    counts["coming_entries"] = len(the_slice.coming)
    if not the_slice.coming:  # nothing in the next two months: nothing to judge, and nothing coming
        ran.coming = []
        return 0
    blocked = room(engine, clock(), settings.task_dollars, limits)
    if blocked:
        counts[blocked] = 1
        ran.trouble = ran.trouble or TROUBLES[blocked]
        return 0
    if lease is not None:
        lease.keep_awake(settings.lease_minutes)
    the_slice = _like_before(ran, engine, the_slice, past, clock)
    counts["past_sent"] = len(the_slice.past)
    try:
        looked = looker(the_slice)
    except (ReadFault, SpriteError) as fault:
        used, known = what_it_spent(fault, settings.task_dollars)
        _task(diary, ran, clock(), started_by, 0, *used, "couldnt_finish", _name(fault), not known, kind="entries",
              size=len(the_slice.coming))  # fmt: skip
        counts["look_ahead_failed"], counts[_name(fault)] = 1, 1
        ran.outcome, ran.trouble = "couldnt_finish", ran.trouble or "thinking"
        return 0
    _task(diary, ran, clock(), started_by, 0, looked.tokens_in, looked.tokens_out, looked.cost, kind="entries",
          size=len(the_slice.coming))  # fmt: skip
    counts["tasks"] += 1
    try:
        booked = followups.book(engine, the_slice, looked.answer, clock())
        ran.coming = lookahead.unbudgeted(looked.answer, the_slice)
    except (
        lookahead.NotAnAnswer
    ):  # checked on the fork too, so this is an answer changed on its way: use none of it
        counts["look_ahead_rejected"] = 1
        ran.outcome, ran.trouble = "couldnt_finish", ran.trouble or "thinking"
        return 0
    counts.update(booked)
    counts["coming"] = len(ran.coming)
    # what she judged, kept for the month each entry falls in (services/outcomes.py)
    counts.update(outcomes.judged(engine, the_slice, looked.answer, ran.coming, clock(), ran.job_id))
    return booked["followups_booked"]


def _task(
    diary,
    ran,
    at,
    started_by,
    receipts_in,
    tokens_in,
    tokens_out,
    cost,
    outcome="done",
    why=None,
    unknown=False,
    kind="receipts",
    size=None,
) -> None:
    counts = {
        kind: receipts_in if size is None else size,
        **({why: 1} if why else {}),
        **({"cost_unknown": 1} if unknown else {}),
    }
    diary.write(
        DiaryLine(at=at, event="task", started_by=started_by, job_id=ran.job_id, counts=counts, ids=[],
                  tokens_in=tokens_in, tokens_out=tokens_out, cost=cost, outcome=outcome)
    )  # fmt: skip


def _diary(diary: Diary, ran: Ran, at: datetime, started_by: str) -> None:
    counts = {k: v for k, v in ran.counts.items() if v}
    diary.write(
        DiaryLine(at=at, event="wake_up", started_by=started_by, job_id=ran.job_id, counts=counts,
                  ids=ran.ids[:100], outcome=ran.outcome)
    )  # fmt: skip


def _name(fault: Exception) -> str:
    """A fault as a diary count's name: its class, in small letters, or her rehearsal's own word for it."""
    if isinstance(fault, ReadFault):
        return f"fault_{fault.reason}"
    return re.sub(r"(?<!^)(?=[A-Z])", "_", type(fault).__name__).lower()[:40]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m hindsent.services.wake", description="Fleur's daily run."
    )
    parser.add_argument(
        "--settings",
        type=Path,
        help='a JSON file: {"mail": {...}, "sheets": {...}, "rehearsal": {...}, "memory": {...}}, and "inbox": '
        "{...} to read the receipts the owner forwards to her own inbox instead of their Gmail",
    )
    commands = parser.add_subparsers(dest="command", required=True)
    go = commands.add_parser("run", help="one daily run")
    go.add_argument("--by", choices=["automation", "owner"], default="owner")
    start = commands.add_parser("start", help="where her reading of the mail starts, before the first run")
    start.add_argument("--from", dest="since", type=datetime.fromisoformat, required=True)
    commands.add_parser("status", help="the cursor and the last runs, as counts")
    args = parser.parse_args(argv)

    path = owner_db(Settings().data_dir)
    upgrade_owner(path)
    engine = open_db(path)
    seen = MailSeen(engine)
    if args.command == "start":
        if args.since.tzinfo is None:
            parser.error("give the time with its zone, such as 2026-12-27T07:00+08:00")
        seen.start(args.since, datetime.now(UTC))
        print(f"her reading starts from {args.since.astimezone(UTC).isoformat()}")
        return 0
    if args.command == "status":
        cursor = seen.cursor()
        print(
            "cursor",
            None if cursor is None else f"{cursor.since.isoformat()} {cursor.set_by} {cursor.job_id}",
        )
        for line in Diary(engine).recent(30):
            if line.event == "wake_up":
                print(
                    line.at.isoformat(),
                    line.started_by,
                    line.outcome,
                    json.dumps(line.counts, sort_keys=True),
                )
        return 0

    given = json.loads(args.settings.read_text()) if args.settings else {}

    def from_file(kind, name):
        return kind(_env_file=None, **given[name]) if name in given else kind()

    # Every gateway the run calls through writes a diary line for each call (services/trace.py)
    trace = Tracer(engine)
    # ...and her day's calls to Composio and Pinecone are counted from those lines, against their caps (limits.py)
    limits = LiveLimits()  # read again at each check, so a change counts from her next call
    allowance = Allowance(engine, limits)
    mail_settings, sheet_settings = from_file(MailSettings, "mail"), from_file(SheetSettings, "sheets")
    # An "inbox" key reads receipts from her own inbox, where the owner forwards them, instead of the owner's Gmail
    inbox_settings = from_file(InboxSettings, "inbox") if "inbox" in given else None

    def reader_of_mail():
        if inbox_settings is not None:
            gateway = trace.agentmail(inbox_gateway(inbox_settings))
            return InboxReader(inbox_settings, allowance.agentmail(gateway))
        return MailReader(mail_settings, allowance.composio(trace.composio(sprite_gateway(mail_settings))))

    run, post = trace.sprites(run_here, post_here)
    rehearsals = Rehearsals(
        from_file(RehearsalSettings, "rehearsal"), run, post, ledger=path.parent / "forks"
    )
    wake_settings = from_file(WakeSettings, "wake")
    memory_settings = from_file(MemorySettings, "memory") if "memory" in given else None
    ran = wake(
        path, engine,
        reader_of_mail,
        LogWriter(sheet_settings, allowance.composio(trace.composio(sprite_gateway(sheet_settings)))),
        fork_reader(rehearsals, wake_settings.task_dollars), lambda: datetime.now(UTC), args.by, wake_settings,
        rehearsals, fork_looker(rehearsals, wake_settings.task_dollars),
        fork_mapper(rehearsals, wake_settings.task_dollars),
        None if memory_settings is None
        else lambda: Memory(memory_settings, allowance.pinecone(trace.pinecone(memory_gateway(memory_settings)))),
        dreaming.fork_dreamer(rehearsals, wake_settings.dream_dollars), limits,
        fork_planner_mapper(rehearsals, wake_settings.task_dollars),
    )  # fmt: skip
    print(ran.job_id, ran.outcome, json.dumps(dict(ran.counts), sort_keys=True))
    return 0 if ran.outcome in ("done", "nothing_to_do") else 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as fault:  # noqa: BLE001 - only its kind is printed: a traceback can hold what a call carried
        print(f"stopped: {type(fault).__name__}", file=sys.stderr)
        sys.exit(1)
