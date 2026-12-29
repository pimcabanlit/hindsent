"""The only code that reads or writes owner.db. The other tables get their classes with the tasks that first use them.

A diary line is names, counts and IDs. It is checked here, before SQLite's own rules see it: a name is small letters
and _, a count a whole number of 0 or more, and an ID letters, digits and _.:!#- with no space and no @, so no sentence
or address fits (docs/safety.md, promise 23). A pattern can't tell an ID from a number shaped like one, so callers pass
only IDs from our own records and Gmail's, never a value read from an email.

A line is made by calling DiaryLine(...), whose refusal names only the fields it refused: never their values, never a
key of `counts`, never an unknown field's name, and with no error chained to it that could.

The trace (build plan, Phase 7, task 1): a job such as the daily run sets itself as the current job (`job`) for its
whole length, so every line written meanwhile names it: her steps, each call its gateways make (`services/trace.py`)
and each check-in, which `Checkins` writes in the same step as the question itself, so no question is asked, answered
or dropped without its line. Outside a job, a line is the owner's.
"""

import hashlib
import json
import re
import secrets
import uuid
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Annotated

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints, ValidationError
from sqlalchemy import (
    Engine,
    Text,
    and_,
    case,
    delete,
    exists,
    func,
    insert,
    literal,
    literal_column,
    or_,
    select,
    type_coerce,
    update,
)
from sqlalchemy.exc import IntegrityError

from hindsent.domain import notes, outcomes, proposal, review, schedule, sheet_edit
from hindsent.domain.corrections import Logged
from hindsent.domain.notes import Note, Record

from .tables import (
    CHAT_STEPS,
    HANDLED,
    PUSH_HOST,
    SHORT,
    SUBSCRIPTIONS_MAX,
    ApprovalRow,
    BriefRow,
    BudgetLineRow,
    ChangeRow,
    ChatStepRow,
    ChatTurnRow,
    CheckinRow,
    ComingCostRow,
    ComingLookRow,
    CorrectionRow,
    CursorRow,
    DiaryRow,
    DreamRow,
    EditStepRow,
    ExpenseRow,
    FormTokenRow,
    GoalRow,
    JobRow,
    LogWriteRow,
    MailSeenRow,
    MemoryChoiceRow,
    MemoryRecordRow,
    MonthEndLineRow,
    MonthEndLinkRow,
    MonthEndRow,
    MonthStandingRow,
    NoteMarkRow,
    NoteRow,
    PauseRow,
    PlannerEventRow,
    PlannerMapRow,
    PlanSeenRow,
    ProposalRow,
    PushSubscriptionRow,
    ReviewIssueRow,
    ReviewLinkRow,
    ReviewRow,
    ScheduleRow,
    SheetCopyRow,
    SheetEditRow,
    SheetMapRow,
    ShopRuleRow,
    SuggestionRow,
)

# a word from our code, never text from outside
Name = Annotated[str, StringConstraints(pattern=r"^[a-z_]{1,40}$")]
# a Gmail ID, a row, a cell: no spaces, no @
Id = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_.:!#-]{1,80}$")]
Count = Annotated[int, Field(ge=0, strict=True)]


class NotADiaryLine(ValueError):
    pass


class DiaryLine(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    def __init__(self, **fields):
        try:
            super().__init__(**fields)
            return
        except ValidationError as error:
            places = {str(e["loc"][0]) for e in error.errors(include_input=False) if e["loc"]}
        known = sorted(places & set(type(self).model_fields))
        # raised outside the except block, so Pydantic's error, which holds the values, isn't chained to it
        raise NotADiaryLine(
            f"a diary line with {', '.join(known) or 'a field it does not have'} out of shape"
        )

    at: AwareDatetime
    event: Name  # wake_up, task, model_call, tool_call, checkin
    started_by: Name  # automation, owner, schedule
    job_id: Id | None = None
    counts: dict[Name, Count] = Field(default_factory=dict, max_length=60)
    ids: list[Id] = Field(default_factory=list, max_length=100)
    tokens_in: Count = 0
    tokens_out: Count = 0
    cost: Count = 0  # in millionths of a dollar
    outcome: Name  # done, nothing_to_do, refused, couldnt_finish


_JOB: ContextVar[tuple[str | None, str]] = ContextVar("job", default=(None, "owner"))


@contextmanager
def job(job_id: str, started_by: str) -> Iterator[None]:
    """Every line written inside names this job and who started it (above)."""
    token = _JOB.set((job_id, started_by))
    try:
        yield
    finally:
        _JOB.reset(token)


def current_job() -> tuple[str | None, str]:
    """The job lines are written under now, and who started it: (None, "owner") outside one."""
    return _JOB.get()


# The lines that follow one job step by step. Her diary page shows each run's other lines, and links to these
DETAIL = ("step", "tool_call", "model_call")
JOB_LINES_MAX = 2_000  # the lines one job shows: a run of 10 tasks makes about 300


class Diary:
    def __init__(self, engine: Engine):
        self.engine = engine

    def write(self, line: DiaryLine) -> int:
        with self.engine.begin() as db:
            return db.execute(insert(DiaryRow).values(**line.model_dump())).inserted_primary_key[0]

    def recent(self, limit: int, offset: int = 0, details: bool = True) -> list[DiaryLine]:
        """The newest lines first, after the first `offset`; without the DETAIL lines unless `details`."""
        query = (
            select(DiaryRow.__table__)
            .where(*([] if details else [DiaryRow.event.not_in(DETAIL)]))
            .order_by(DiaryRow.at.desc(), DiaryRow.id.desc())
            .limit(limit)
            .offset(offset)
        )
        with self.engine.connect() as db:
            rows = db.execute(query).mappings().all()
        return [DiaryLine(**{k: v for k, v in row.items() if k != "id"}) for row in rows]

    def count(self, details: bool = True) -> int:
        query = select(func.count()).select_from(DiaryRow)
        if not details:
            query = query.where(DiaryRow.event.not_in(DETAIL))
        with self.engine.connect() as db:
            return int(db.execute(query).scalar_one())

    def of_job(self, job_id: str, limit: int = JOB_LINES_MAX) -> list[DiaryLine]:
        """Every line of one job in the order it was written, at most `limit`."""
        query = select(DiaryRow.__table__).where(DiaryRow.job_id == job_id).order_by(DiaryRow.id).limit(limit)
        with self.engine.connect() as db:
            rows = db.execute(query).mappings().all()
        return [DiaryLine(**{k: v for k, v in row.items() if k != "id"}) for row in rows]

    def jobs_with_details(self, job_ids: Sequence[str]) -> set[str]:
        """Which of these jobs have lines to follow them by."""
        query = select(DiaryRow.job_id).where(DiaryRow.job_id.in_(list(job_ids)), DiaryRow.event.in_(DETAIL))
        with self.engine.connect() as db:
            return set(db.execute(query.distinct()).scalars())

    def runs(self, limit: int) -> list[DiaryLine]:
        """Her latest daily runs' own lines, newest first: the sessions her site lists at its side."""
        query = (
            select(DiaryRow.__table__)
            .where(DiaryRow.event == "wake_up")
            .order_by(DiaryRow.at.desc(), DiaryRow.id.desc())
            .limit(limit)
        )
        with self.engine.connect() as db:
            rows = db.execute(query).mappings().all()
        return [DiaryLine(**{k: v for k, v in row.items() if k != "id"}) for row in rows]

    def stored(self, after: int, limit: int) -> list[dict]:
        """Lines after the ID `after`, in order, each field as SQLite holds it: counts and IDs as their JSON text. For
        the scan (`services/trace.py`), which reads what is stored rather than what our code makes of it."""
        table = DiaryRow.__table__
        columns = [type_coerce(c, Text).label(c.name) if c.name in ("counts", "ids") else c for c in table.c]
        query = select(*columns).where(DiaryRow.id > after).order_by(DiaryRow.id).limit(limit)
        with self.engine.connect() as db:
            return [dict(r) for r in db.execute(query).mappings()]

    def cost_since(self, event: str, since: datetime) -> int:
        """What the lines of one event cost from `since` on, in millionths of a dollar."""
        query = select(func.coalesce(func.sum(DiaryRow.cost), 0)).where(
            DiaryRow.event == event, DiaryRow.at >= since
        )
        with self.engine.connect() as db:
            return int(db.execute(query).scalar_one())

    def tool_calls_since(self, tools: Sequence[str], since: datetime) -> int:
        """How many `tool_call` lines from `since` on name one of these tools, each a GLOB on a count's name such as
        `tool_gmail_*` (services/trace.py writes one for each call, each try included). For her limits on calls
        (services/limits.py). A call her limits held back is a `refusal` line, so it isn't counted as one made."""
        return self.named_since("tool_call", tools, since)

    def named_since(self, event: str, names: Sequence[str], since: datetime) -> int:
        """How many lines of one event from `since` on have a count whose name matches one of these GLOBs."""
        query = (
            select(func.count())
            .select_from(DiaryRow)
            .where(DiaryRow.event == event, DiaryRow.at >= since, _naming(names))
        )
        with self.engine.connect() as db:
            return int(db.execute(query).scalar_one())

    # The proof (build plan, Phase 8, task 6): every line of a yes or a not now, of what the worker did with one, of
    # the switch, and of anything refused or stopped for a reason her site names, steps and calls of a run included

    def proof(
        self, events: Sequence[str], reasons: Sequence[str], limit: int, offset: int = 0
    ) -> list[DiaryLine]:
        """The newest first: lines of these events, refused lines, and lines with a count named by one of `reasons`,
        each a GLOB such as `why_*`."""
        query = (
            select(DiaryRow.__table__)
            .where(_proof(events, reasons))
            .order_by(DiaryRow.at.desc(), DiaryRow.id.desc())
            .limit(limit)
            .offset(offset)
        )
        with self.engine.connect() as db:
            rows = db.execute(query).mappings().all()
        return [DiaryLine(**{k: v for k, v in row.items() if k != "id"}) for row in rows]

    def proof_count(self, events: Sequence[str], reasons: Sequence[str]) -> int:
        query = select(func.count()).select_from(DiaryRow).where(_proof(events, reasons))
        with self.engine.connect() as db:
            return int(db.execute(query).scalar_one())


def _naming(names: Sequence[str]):
    """A line has a count whose name matches one of these GLOBs."""
    each = func.json_each(DiaryRow.counts).table_valued("key")
    return exists(select(literal(1)).select_from(each).where(or_(*(each.c.key.op("GLOB")(n) for n in names))))


def _proof(events: Sequence[str], reasons: Sequence[str]):
    return or_(DiaryRow.event.in_(list(events)), DiaryRow.outcome == "refused", _naming(reasons))


def _owner_line(at: datetime, event: str, counts: dict[str, int], ids: Sequence[str] = (), outcome: str = "done",
                job_id: str | None = None, started_by: str | None = None) -> dict:  # fmt: skip
    """A diary line's values, under the current job and who started it, or under `job_id` and `started_by` when
    given."""
    current, by = current_job()
    line = DiaryLine(at=at, event=event, started_by=started_by or by, job_id=job_id or current, counts=counts,
                     ids=list(ids), outcome=outcome)  # fmt: skip
    return line.model_dump()


def refusal(engine: Engine, at: datetime, what: str, why: str, started_by: str | None = None) -> None:
    """A `refusal` line: something held back before it was done, as `what` (a count's name such as `tool_gmail_...`
    or `form_changes_approve`) and `why` (a word of ours, as `why_...`). Under the current job, if any, and who
    started it, unless `started_by` says (`browser`, for a form sent to her site that it refused)."""
    line = _owner_line(at, "refusal", {what: 1, f"why_{why}"[:40]: 1}, (), "refused", started_by=started_by)
    with engine.begin() as db:
        db.execute(insert(DiaryRow).values(**line))


# The owner's words and secrets that owner.db keeps, by table and column: what the scan looks for in the diary
# (services/trace.py). A receipt's Gmail ID is left out, as the diary may name it
TEXTS = (
    (GoalRow, "title"), (GoalRow, "line"), (ExpenseRow, "shop"), (ExpenseRow, "line"),
    (PlannerEventRow, "title"), (PlannerEventRow, "place"), (PlannerEventRow, "line"),
    (NoteRow, "subject"), (NoteRow, "value"), (CorrectionRow, "subject"), (SheetMapRow, "tab"), (PlanSeenRow, "line"),
    (BudgetLineRow, "line"), (ComingCostRow, "title"), (SuggestionRow, "title"), (SuggestionRow, "line"),
    (MonthEndLineRow, "line"), (ReviewIssueRow, "shop"), (ReviewIssueRow, "line"), (ReviewIssueRow, "was"),
    (ShopRuleRow, "key"), (ShopRuleRow, "shop"), (ShopRuleRow, "line"), (ChangeRow, "tab"), (ChangeRow, "line"),
    (PushSubscriptionRow, "endpoint"), (PushSubscriptionRow, "p256dh"), (PushSubscriptionRow, "auth"),
    (ChatTurnRow, "text"), (ChatStepRow, "tab"),
)  # fmt: skip


def owner_texts(engine: Engine) -> dict[str, set[str]]:
    """Each value of TEXTS, by "table.column"."""
    found: dict[str, set[str]] = {}
    with engine.connect() as db:
        for row, column in TEXTS:
            values = db.execute(
                select(getattr(row, column)).where(getattr(row, column).is_not(None)).distinct()
            )
            found[f"{row.__tablename__}.{column}"] = set(values.scalars())
    return found


# Her log (docs/architecture.md, The daily run, and Approve, apply, undo)

OPEN = ("planned", "sent")  # a write that a crash may have left halfway
_SOURCE = re.compile(r"[A-Za-z0-9_.:!#-]{1,80}")
CHAT_SOURCE = re.compile(
    r"ct_[0-9a-f]{20}:[1-9][0-9]?"
)  # a row of hers from what the owner told her in the chat
LOGGED = ("receipt", "answer")
CHAT_LOG_LASTS = timedelta(
    hours=24
)  # how long the owner's "Log it" works under her reply, as a yes on a change  # where a row of her log comes from: a receipt, or the owner's own words


def logged_from(source_id: str) -> str:
    """Where an expense in her log came from, by its source: the owner's words in the chat, or a receipt."""
    return "answer" if CHAT_SOURCE.fullmatch(source_id) else "receipt"


_ORDER = literal_column("log_writes.rowid")  # the order they were planned in, within the same second


@dataclass(frozen=True)
class LogWrite:
    id: str
    place: str
    first_row: int
    rows: int
    hashes: tuple[str, ...]
    sources: tuple[str, ...]
    state: str
    kept: int
    planned_at: datetime
    sent_at: datetime | None

    @property
    def last_row(self) -> int:
        return self.first_row + self.rows - 1


@dataclass(frozen=True)
class Expense:
    """An expense as she logged it, in fixed fields: amounts in centavos."""

    paid_on: date
    amount: int
    currency: str
    pesos: int | None
    shop: str
    line: str | None
    source_id: str


class LogWrites:
    """Each write to her tab moves planned, then sent, then done or undone, and not_written when a crash left nothing.
    The expenses she logged join `expenses` in the same step that marks their write done."""

    def __init__(self, engine: Engine):
        self.engine = engine

    def plan(self, first_row: int, hashes: Sequence[str], sources: Sequence[str], now: datetime) -> LogWrite:
        if not 1 <= len(hashes) == len(sources) or not all(_SOURCE.fullmatch(s) for s in sources):
            raise ValueError("one receipt ID for each row's hash")
        write_id = f"w_{uuid.uuid4().hex[:20]}"
        place = f"Fleur!A{first_row}:H{first_row + len(hashes) - 1}"
        with self.engine.begin() as db:
            db.execute(
                insert(LogWriteRow).values(
                    id=write_id, place=place, first_row=first_row, rows=len(hashes), hashes="".join(_hash(h) for h in hashes),
                    sources=list(sources), state="planned", kept=0, planned_at=now,
                )
            )  # fmt: skip
        return self.get(write_id)

    def sent(self, write_id: str, now: datetime) -> None:
        self._move(write_id, ("planned",), state="sent", sent_at=now)

    def done(self, write_id: str, expenses: Sequence[Expense], now: datetime) -> None:
        """The write is done and its expenses are logged, together or not at all."""
        with self.engine.begin() as db:
            self._move(write_id, OPEN, db, state="done", done_at=now)
            for e in expenses:
                db.execute(
                    insert(ExpenseRow).values(
                        id=f"e_{uuid.uuid4().hex[:20]}", paid_on=e.paid_on, amount=e.amount, currency=e.currency,
                        pesos=e.pesos, shop=e.shop, line=e.line, source=logged_from(e.source_id),
                        source_id=e.source_id,
                        logged_by="fleur", logged_at=now, state="logged",
                    )
                )  # fmt: skip

    def not_written(self, write_id: str, now: datetime) -> None:
        self._move(write_id, OPEN, state="not_written", undone_at=now)

    def undone(self, write_id: str, sources: Sequence[str], kept: int, now: datetime) -> None:
        """The write is undone. Its expenses for `sources`, the rows it emptied, are marked undone; a row the owner
        changed since stays theirs, and its expense stays logged."""
        with self.engine.begin() as db:
            self._move(write_id, (*OPEN, "done"), db, state="undone", kept=kept, undone_at=now)
            if sources:
                db.execute(
                    update(ExpenseRow)
                    .where(ExpenseRow.source.in_(LOGGED), ExpenseRow.source_id.in_(list(sources)))
                    .values(state="undone")
                )

    def get(self, write_id: str) -> LogWrite:
        with self.engine.connect() as db:
            row = (
                db.execute(select(LogWriteRow.__table__).where(LogWriteRow.id == write_id)).mappings().first()
            )
        if row is None:
            raise KeyError("no such write")
        return _write(row)

    def open(self) -> list[LogWrite]:
        """Writes a crash may have left halfway, oldest first."""
        query = (
            select(LogWriteRow.__table__)
            .where(LogWriteRow.state.in_(OPEN))
            .order_by(LogWriteRow.planned_at, _ORDER)
        )
        with self.engine.connect() as db:
            return [_write(r) for r in db.execute(query).mappings()]

    def recent(self, limit: int) -> list[LogWrite]:
        query = (
            select(LogWriteRow.__table__).order_by(LogWriteRow.planned_at.desc(), _ORDER.desc()).limit(limit)
        )
        with self.engine.connect() as db:
            return [_write(r) for r in db.execute(query).mappings()]

    def of_day(self, day: date) -> list[LogWrite]:
        """Her writes planned on one Manila day that may still hold rows in her tab, the newest first: what undoing
        that day's logging walks through."""
        start = schedule.due_at(day)
        query = (
            select(LogWriteRow.__table__)
            .where(
                LogWriteRow.planned_at >= start, LogWriteRow.planned_at < start + timedelta(days=1),
                LogWriteRow.state.not_in(["undone", "not_written"]),
            )
            .order_by(LogWriteRow.planned_at.desc(), _ORDER.desc())
        )  # fmt: skip
        with self.engine.connect() as db:
            return [_write(r) for r in db.execute(query).mappings()]

    def days(self, limit: int, since: datetime) -> list[tuple[date, int, int]]:
        """The Manila days from `since` on with a write of hers that still holds rows, the newest first, with the
        writes and the rows of each: what her site offers to undo, a day at a time."""
        query = (
            select(LogWriteRow.planned_at, LogWriteRow.rows, LogWriteRow.kept)
            .where(LogWriteRow.planned_at >= since, LogWriteRow.state.not_in(["undone", "not_written"]))
            .order_by(LogWriteRow.planned_at.desc())
        )
        out: dict[date, list[int]] = {}
        with self.engine.connect() as db:
            for at, rows, kept in db.execute(query):
                day = schedule.manila_day(at)
                if day not in out and len(out) >= limit:
                    break
                got = out.setdefault(day, [0, 0])
                got[0] += 1
                got[1] += rows - kept
        return [(d, w, r) for d, (w, r) in out.items()]

    def of_turn(self, turn_id: str) -> list[LogWrite]:
        """Her writes of what the owner told her in one turn of the chat, the newest first."""
        if not re.fullmatch(r"ct_[0-9a-f]{20}", turn_id):
            return []
        query = (
            select(LogWriteRow.__table__)
            .where(type_coerce(LogWriteRow.sources, Text).like(f'["{turn_id}:%'))
            .order_by(LogWriteRow.planned_at.desc(), _ORDER.desc())
        )
        with self.engine.connect() as db:
            return [_write(r) for r in db.execute(query).mappings()]

    def handled(self) -> set[str]:
        """Every receipt she logged, undone or not, and every one in a write that may have reached the sheet: none
        is written again. Only a write that left nothing frees its receipts."""
        with self.engine.connect() as db:
            logged = set(
                db.execute(select(ExpenseRow.source_id).where(ExpenseRow.source.in_(LOGGED))).scalars()
            )
            writes = db.execute(
                select(LogWriteRow.sources).where(LogWriteRow.state != "not_written")
            ).scalars()
            return logged | {s for sources in writes for s in sources}

    def expenses(self, sources: Sequence[str]) -> dict[str, str]:
        """The state of each receipt's expense, by its Gmail ID."""
        query = select(ExpenseRow.source_id, ExpenseRow.state).where(
            ExpenseRow.source == "receipt", ExpenseRow.source_id.in_(list(sources))
        )
        with self.engine.connect() as db:
            return dict(db.execute(query).all())

    def _move(self, write_id: str, before: Sequence[str], db=None, **values) -> None:
        if db is None:
            with self.engine.begin() as connection:
                return self._move(write_id, before, connection, **values)
        moved = db.execute(
            update(LogWriteRow)
            .where(LogWriteRow.id == write_id, LogWriteRow.state.in_(list(before)))
            .values(**values)
        ).rowcount
        if moved != 1:
            raise ValueError("that write isn't in a state that can move this way")


# Her own follow-ups and the questions they become (domain/schedule.py; architecture.md, The daily run, step 6)


@dataclass(frozen=True)
class Booked:
    id: str
    kind: str
    about: str
    about_id: str | None
    due_at: datetime
    booked_at: datetime

    @property
    def day(self) -> date:
        return schedule.manila_day(self.due_at)


NUDGE = "nudge"  # as domain/checkins.NUDGE


class Checkins:
    """Questions for the owner. A question is added once: a second waiting one of the same kind about the same thing
    is refused, and about_id None counts as the same thing as None."""

    def __init__(self, engine: Engine):
        self.engine = engine

    def add(self, kind: str, about: str, about_id: str | None, ask_at: datetime, db=None) -> str | None:
        """The new check-in's ID, or None when the same question already waits. One statement, so two jobs can't both
        add it."""
        if db is None:
            with self.engine.begin() as connection:
                return self.add(kind, about, about_id, ask_at, connection)
        checkin_id = f"c_{uuid.uuid4().hex[:20]}"
        same = (CheckinRow.kind == kind, CheckinRow.about == about, CheckinRow.about_id.is_(about_id),
                CheckinRow.state == "waiting")  # fmt: skip
        values = {"id": checkin_id, "kind": kind, "about": about, "about_id": about_id, "ask_at": ask_at,
                  "state": "waiting"}  # fmt: skip
        added = db.execute(
            insert(CheckinRow).from_select(
                list(values), select(*_literals(CheckinRow, values)).where(~exists().where(*same))
            )
        ).rowcount
        if added != 1:
            return None
        _checkin_line(db, ask_at, kind, checkin_id, "asked")
        return checkin_id

    def waiting(self, by: datetime | None = None) -> list[tuple[str, str, str, str | None]]:
        """(id, kind, about, about_id) of each waiting question, asked by `by` if given, the oldest first, then in the
        order added."""
        query = (
            select(CheckinRow.id, CheckinRow.kind, CheckinRow.about, CheckinRow.about_id)
            .where(CheckinRow.state == "waiting", *([CheckinRow.ask_at <= by] if by is not None else []))
            .order_by(CheckinRow.ask_at, literal_column("checkins.rowid"))
        )
        with self.engine.connect() as db:
            return [tuple(r) for r in db.execute(query)]

    def get(self, checkin_id: str) -> tuple[str, str, str | None, str] | None:
        """(kind, about, about_id, state) of one question, or None."""
        query = select(CheckinRow.kind, CheckinRow.about, CheckinRow.about_id, CheckinRow.state).where(
            CheckinRow.id == checkin_id
        )
        with self.engine.connect() as db:
            row = db.execute(query).first()
        return None if row is None else tuple(row)

    def answer(self, checkin_id: str, became: str, became_id: str | None, now: datetime) -> bool:
        """The owner answered a waiting question: it is cleared everywhere, and says what it became. False when it
        wasn't waiting, so an answer given twice changes nothing more."""
        with self.engine.begin() as db:
            kind = db.execute(select(CheckinRow.kind).where(CheckinRow.id == checkin_id)).scalar()
            answered = (
                db.execute(
                    update(CheckinRow)
                    .where(CheckinRow.id == checkin_id, CheckinRow.state == "waiting")
                    .values(state="answered", answered_at=now, became=became, became_id=became_id)
                ).rowcount
                == 1
            )
            if answered:
                ids = [checkin_id, *([became_id] if became_id else [])]
                _checkin_line(db, now, kind, checkin_id, "answered", {f"became_{became}": 1}, ids)
            return answered

    def waiting_of(self, kinds: Sequence[str]) -> int:
        """Her questions of these kinds still waiting, whenever they are asked."""
        query = (
            select(func.count())
            .select_from(CheckinRow)
            .where(CheckinRow.state == "waiting", CheckinRow.kind.in_(list(kinds)))
        )
        with self.engine.connect() as db:
            return db.execute(query).scalar()

    # What the quiet-days count reads (domain/checkins.py), and her nudge

    def last_answer(self) -> datetime | None:
        """When the owner last answered any of her questions, a nudge included."""
        query = select(func.max(CheckinRow.answered_at)).where(CheckinRow.state == "answered")
        with self.engine.connect() as db:
            return db.execute(query).scalar()

    def last_nudge(self) -> datetime | None:
        """When her last nudge was booked, whether it is waiting, answered or dropped."""
        with self.engine.connect() as db:
            return db.execute(select(func.max(CheckinRow.ask_at)).where(CheckinRow.kind == NUDGE)).scalar()

    def waiting_others(self, now: datetime) -> int:
        """Her questions asked by now and still waiting for the owner, nudges aside."""
        query = (
            select(func.count())
            .select_from(CheckinRow)
            .where(CheckinRow.state == "waiting", CheckinRow.kind != NUDGE, CheckinRow.ask_at <= now)
        )
        with self.engine.connect() as db:
            return db.execute(query).scalar()

    def waiting_nudge(self) -> bool:
        query = (
            select(func.count())
            .select_from(CheckinRow)
            .where(CheckinRow.kind == NUDGE, CheckinRow.state == "waiting")
        )
        with self.engine.connect() as db:
            return bool(db.execute(query).scalar())

    def add_nudge(self, now: datetime) -> str | None:
        """One waiting nudge, about nothing, to ask now; None while another nudge waits."""
        return self.add(NUDGE, "none", None, now)

    def drop_nudges(self, before: datetime, now: datetime | None = None) -> list[str]:
        """Drops each nudge still waiting that was booked before `before`, when the owner was active again. `now` is
        when, for the diary: `before` if not given."""
        where = (CheckinRow.kind == NUDGE, CheckinRow.state == "waiting", CheckinRow.ask_at < before)
        with self.engine.begin() as db:
            ids = list(db.execute(select(CheckinRow.id).where(*where)).scalars())
            if ids:
                db.execute(update(CheckinRow).where(CheckinRow.id.in_(ids)).values(state="dropped"))
            for checkin_id in ids:
                _checkin_line(db, now or before, NUDGE, checkin_id, "dropped")
            return ids


def _checkin_line(db, at: datetime, kind: str, checkin_id: str, outcome: str, counts=None, ids=None) -> None:
    """A check-in's diary line, in the same step as the change to it: its kind, its ID and what became of it."""
    job_id, started_by = current_job()
    line = DiaryLine(at=at, event="checkin", started_by=started_by, job_id=job_id,
                     counts={kind: 1, **(counts or {})}, ids=ids or [checkin_id], outcome=outcome)  # fmt: skip
    db.execute(insert(DiaryRow).values(**line.model_dump()))


class Schedule:
    """Her follow-ups move booked, then done or cancelled. The cap (schedule.A_DAY) is counted here, from the table
    itself, in the one statement that books, so no booking gets past it, whatever her answer said."""

    def __init__(self, engine: Engine):
        self.engine = engine

    def taken(self, now: datetime) -> tuple[int, tuple[date, ...], dict[str, set[str]]]:
        """For her look-ahead: how many more she may book today, the days that already hold their cap, and the
        questions ("before", "after") each entry has, booked or done, by its key."""
        start, end = _manila_day(now)
        asks = {kind: ask for ask, kind in schedule.KINDS.items()}
        with self.engine.connect() as db:
            today = db.execute(
                select(func.count()).where(ScheduleRow.booked_at >= start, ScheduleRow.booked_at < end)
            ).scalar_one()
            days = db.execute(
                select(ScheduleRow.due_at)
                .where(ScheduleRow.state != "cancelled", ScheduleRow.due_at >= start)
                .group_by(ScheduleRow.due_at)
                .having(func.count() >= schedule.A_DAY)
            ).scalars()
            full = tuple(sorted(schedule.manila_day(d) for d in days))
            rows = db.execute(
                select(ScheduleRow.about_id, ScheduleRow.kind).where(
                    ScheduleRow.about == schedule.ABOUT, ScheduleRow.state.in_(["booked", "done"])
                )
            )
            booked: dict[str, set[str]] = {}
            for about_id, kind in rows:
                if kind in asks:
                    booked.setdefault(about_id, set()).add(asks[kind])
        return max(0, schedule.A_DAY - today), full, booked

    def book(self, kind: str, about: str, about_id: str, day: date, now: datetime) -> str | None:
        """The new follow-up's ID, or None, with nothing written, when today already holds A_DAY bookings, its day
        A_DAY follow-ups, or the same question about the same thing is booked or done."""
        start, end = _manila_day(now)
        due = schedule.due_at(day)
        follow_up_id = f"f_{uuid.uuid4().hex[:20]}"
        values = {"id": follow_up_id, "kind": kind, "about": about, "about_id": about_id, "due_at": due,
                  "booked_at": now, "state": "booked"}  # fmt: skip
        other = ScheduleRow.__table__.alias("other")
        booked_today = (
            select(func.count()).select_from(other).where(other.c.booked_at >= start, other.c.booked_at < end)
        )
        due_that_day = (
            select(func.count()).select_from(other).where(other.c.due_at == due, other.c.state != "cancelled")
        )
        same = exists().select_from(other).where(
            other.c.kind == kind, other.c.about == about, other.c.about_id == about_id,
            other.c.state.in_(["booked", "done"]),
        )  # fmt: skip
        with self.engine.begin() as db:
            added = db.execute(
                insert(ScheduleRow).from_select(
                    list(values),
                    select(*_literals(ScheduleRow, values)).where(
                        and_(
                            booked_today.scalar_subquery() < schedule.A_DAY,
                            due_that_day.scalar_subquery() < schedule.A_DAY,
                            ~same,
                        )
                    ),
                )
            ).rowcount
        return follow_up_id if added == 1 else None

    def due(self, now: datetime) -> list[Booked]:
        """Every booked follow-up due by now, the earliest due first."""
        query = (
            select(ScheduleRow.__table__)
            .where(ScheduleRow.state == "booked", ScheduleRow.due_at <= now)
            .order_by(ScheduleRow.due_at, ScheduleRow.booked_at, literal_column("schedule.rowid"))
        )
        with self.engine.connect() as db:
            return [
                Booked(r["id"], r["kind"], r["about"], r["about_id"], r["due_at"], r["booked_at"])
                for r in db.execute(query).mappings()
            ]

    def run_today(self, now: datetime) -> int:
        """How many follow-ups were run today, in Manila."""
        start, end = _manila_day(now)
        query = select(func.count()).where(
            ScheduleRow.state == "done", ScheduleRow.done_at >= start, ScheduleRow.done_at < end
        )
        with self.engine.connect() as db:
            return db.execute(query).scalar_one()

    def done(self, follow_up: Booked, now: datetime) -> str | None:
        """Runs it: its question joins `checkins`, and it is done, together or not at all. The check-in's ID, or None
        when the same question already waited, which is still done."""
        with self.engine.begin() as db:
            self._move(follow_up.id, db, state="done", done_at=now)
            return Checkins(self.engine).add(follow_up.kind, follow_up.about, follow_up.about_id, now, db)

    def cancel(self, follow_up_id: str, now: datetime) -> None:
        with self.engine.begin() as db:
            self._move(follow_up_id, db, state="cancelled", done_at=now)

    def _move(self, follow_up_id: str, db, **values) -> None:
        moved = db.execute(
            update(ScheduleRow)
            .where(ScheduleRow.id == follow_up_id, ScheduleRow.state == "booked")
            .values(**values)
        ).rowcount
        if moved != 1:
            raise ValueError("that follow-up isn't booked")


def _manila_day(now: datetime) -> tuple[datetime, datetime]:
    """Where today, in Manila, starts and ends, as times in UTC."""
    start = schedule.due_at(schedule.manila_day(now))
    return start, start + timedelta(days=1)


def _literals(row, values: dict) -> list:
    """Each value as a bound literal of its column's type, so a time goes through UtcTime like any other."""
    return [literal(v, row.__table__.c[k].type).label(k) for k, v in values.items()]


def _hash(text: str) -> str:
    if len(text) != 64 or text.strip("0123456789abcdef"):
        raise ValueError("a row's hash is 64 hex characters")
    return text


def _write(row) -> LogWrite:
    return LogWrite(
        row["id"], row["place"], row["first_row"], row["rows"], tuple(row["hashes"][i : i + 64] for i in range(0, len(row["hashes"]), 64)), tuple(row["sources"]),
        row["state"], row["kept"], row["planned_at"], row["sent_at"],
    )  # fmt: skip


# What the daily run handled, and where it reads from next (docs/architecture.md, The daily run)


@dataclass(frozen=True)
class Handled:
    """One message a run is done with: Gmail's ID, when it came (None for one that couldn't be read), the hash of its
    sender, subject and text (receipts.fingerprint), and what became of it, as a word of HANDLED."""

    message_id: str
    received_at: datetime | None
    words: str | None
    outcome: str

    def __post_init__(self):
        if not _SOURCE.fullmatch(self.message_id) or self.outcome not in HANDLED:
            raise ValueError("a handled message is an ID and one of the outcomes")
        if self.words is not None and (len(self.words) != 64 or self.words.strip("0123456789abcdef")):
            raise ValueError("its words are a hash")


@dataclass(frozen=True)
class Cursor:
    since: datetime
    set_by: str  # owner: the time they chose to start from; run: the last message a run handled
    job_id: str | None


class MailSeen:
    """Every message a run handled, once, and the cursor. Both change together, in one step, after the run's log write
    is done, so a crash before it leaves the run to be done again, and the log writer skips what it already wrote."""

    def __init__(self, engine: Engine):
        self.engine = engine

    def known(self, message_ids: Sequence[str]) -> set[str]:
        ids, found = list(message_ids), set()
        with self.engine.connect() as db:
            for start in range(0, len(ids), 500):
                query = select(MailSeenRow.message_id).where(
                    MailSeenRow.message_id.in_(ids[start : start + 500])
                )
                found |= set(db.execute(query).scalars())
        return found

    def words_since(self, since: datetime) -> dict[str, datetime]:
        """The hash of each message handled since `since`, with the last time it came."""
        query = (
            select(MailSeenRow.words, func.max(MailSeenRow.received_at))
            .where(MailSeenRow.words.is_not(None), MailSeenRow.received_at >= since)
            .group_by(MailSeenRow.words)
        )
        with self.engine.connect() as db:
            rows = db.execute(query).all()
        return {words: at.replace(tzinfo=UTC) for words, at in rows}

    def outcomes(self, job_id: str) -> dict[str, int]:
        query = (
            select(MailSeenRow.outcome, func.count())
            .where(MailSeenRow.job_id == job_id)
            .group_by(MailSeenRow.outcome)
        )
        with self.engine.connect() as db:
            return dict(db.execute(query).all())

    def cursor(self) -> Cursor | None:
        with self.engine.connect() as db:
            row = db.execute(select(CursorRow.__table__).where(CursorRow.name == "mail")).mappings().first()
        return None if row is None else Cursor(row["since"], row["set_by"], row["job_id"])

    def start(self, since: datetime, now: datetime) -> None:
        """The owner's choice of where her reading starts. Refused once a run has handled mail: the cursor then only
        moves forward, with the mail."""
        with self.engine.begin() as db:
            if db.execute(select(func.count()).select_from(MailSeenRow)).scalar_one():
                raise ValueError("a run has handled mail already, so the start can't be moved")
            values = {"since": since, "set_by": "owner", "job_id": None, "moved_at": now}
            if db.execute(update(CursorRow).where(CursorRow.name == "mail").values(**values)).rowcount == 0:
                db.execute(insert(CursorRow).values(name="mail", **values))

    def record(self, handled: Sequence[Handled], job_id: str, now: datetime) -> None:
        """The run is done with these messages. The cursor moves to the latest of them, never back."""
        times = [h.received_at for h in handled if h.received_at is not None]
        with self.engine.begin() as db:
            for start in range(0, len(handled), 500):
                db.execute(
                    insert(MailSeenRow),
                    [
                        {"message_id": h.message_id, "received_at": h.received_at, "words": h.words,
                         "outcome": h.outcome, "job_id": job_id, "handled_at": now}
                        for h in handled[start : start + 500]
                    ],
                )  # fmt: skip
            if not times:
                return
            latest = max(times)
            row = db.execute(select(CursorRow.since).where(CursorRow.name == "mail")).scalar_one_or_none()
            if row is None:
                raise ValueError("there is no cursor to move: the owner sets where she starts first")
            if latest > row.replace(tzinfo=UTC):
                db.execute(
                    update(CursorRow)
                    .where(CursorRow.name == "mail")
                    .values(since=latest, set_by="run", job_id=job_id, moved_at=now)
                )


# Reaching out first (domain/checkins.py)

_DIGEST = re.compile(r"[0-9a-f]{64}")


@dataclass(frozen=True)
class SheetCopy:
    sheet: str
    hash: str
    tabs: int
    first_read_at: datetime
    read_at: datetime
    changed_at: datetime | None


class SheetCopies:
    """A hash of what each of the owner's spreadsheets held when she last read it, and when that last changed."""

    def __init__(self, engine: Engine):
        self.engine = engine

    def get(self, sheet: str) -> SheetCopy | None:
        with self.engine.connect() as db:
            row = (
                db.execute(select(SheetCopyRow.__table__).where(SheetCopyRow.sheet == sheet))
                .mappings()
                .first()
            )
        return None if row is None else SheetCopy(**row)

    def keep(self, read: dict[str, tuple[str, int]], now: datetime) -> int:
        """Keeps what she read now of each sheet, its hash and how many tabs, all or none. Gives how many differ from
        what she read the time before; the first read of a sheet is the start of the count, never a change."""
        if not all(_DIGEST.fullmatch(digest) for digest, _ in read.values()):
            raise ValueError("a copy's hash is 64 hex characters")
        changed = 0
        with self.engine.begin() as db:
            for sheet, (digest, tabs) in read.items():
                row = (
                    db.execute(select(SheetCopyRow.__table__).where(SheetCopyRow.sheet == sheet))
                    .mappings()
                    .first()
                )
                if row is None:
                    db.execute(
                        insert(SheetCopyRow).values(
                            sheet=sheet,
                            hash=digest,
                            tabs=tabs,
                            first_read_at=now,
                            read_at=now,
                            changed_at=None,
                        )
                    )
                    continue
                if now < row["read_at"]:
                    raise ValueError("a read before the last one: the clock went back")
                differs = row["hash"] != digest
                changed += differs
                db.execute(
                    update(SheetCopyRow)
                    .where(SheetCopyRow.sheet == sheet)
                    .values(hash=digest, tabs=tabs, read_at=now, **({"changed_at": now} if differs else {}))
                )
        return changed

    def first_read(self) -> datetime | None:
        with self.engine.connect() as db:
            return db.execute(select(func.min(SheetCopyRow.first_read_at))).scalar()

    def last_change(self) -> datetime | None:
        with self.engine.connect() as db:
            return db.execute(select(func.max(SheetCopyRow.changed_at))).scalar()


# The 8 AM note (domain/brief.py; docs/architecture.md, Overnight, then the 8 AM note)


@dataclass(frozen=True)
class Since:
    """What the daily runs did since a time, for the note: counted from `expenses` and `mail_seen`."""

    logged: int  # expenses she logged, still logged
    pesos: int  # their pesos, in centavos, where known
    foreign: int  # of them, payments in another currency with no rate, so not in `pesos`
    not_logged: int  # receipts she couldn't be sure of, kept for the owner


class Briefs:
    """One note a Manila day. A run that makes the note again the same day replaces what it says and keeps how far it
    got, so a note is sent once whatever runs again."""

    def __init__(self, engine: Engine):
        self.engine = engine

    def since(self, after: datetime | None, until: datetime) -> Since:
        logged = and_(ExpenseRow.state == "logged", ExpenseRow.logged_at <= until)
        if after is not None:
            logged = and_(logged, ExpenseRow.logged_at > after)
        home = ExpenseRow.currency == "PHP"
        asked = and_(MailSeenRow.outcome == "asked", MailSeenRow.handled_at <= until)
        if after is not None:
            asked = and_(asked, MailSeenRow.handled_at > after)
        with self.engine.connect() as db:
            n, known, foreign = db.execute(
                select(
                    func.count(),
                    func.coalesce(func.sum(case((home, ExpenseRow.amount), else_=ExpenseRow.pesos)), 0),
                    func.coalesce(func.sum(case((and_(~home, ExpenseRow.pesos.is_(None)), 1), else_=0)), 0),
                ).where(logged)
            ).one()
            not_logged = db.execute(select(func.count()).select_from(MailSeenRow).where(asked)).scalar_one()
        return Since(int(n), int(known), int(foreign), int(not_logged))

    def last_made_before(self, day: date) -> datetime | None:
        """When the note before `day` was made, which is where this one's count of what she logged starts."""
        query = select(func.max(BriefRow.made_at)).where(BriefRow.day < day, BriefRow.job_id.is_not(None))
        with self.engine.connect() as db:
            return db.execute(query).scalar()

    def keep(self, day: date, now: datetime, **fields) -> None:
        """Writes the day's note, or replaces what it says. How far it got stays as it was."""
        values = {"made_at": now, **fields}
        with self.engine.begin() as db:
            if db.execute(update(BriefRow).where(BriefRow.day == day).values(**values)).rowcount == 0:
                db.execute(
                    insert(BriefRow).values(
                        day=day, state="made", pushed=0, push_failed=0, sent_at=None, **values
                    )
                )

    def get(self, day: date) -> dict | None:
        with self.engine.connect() as db:
            row = db.execute(select(BriefRow.__table__).where(BriefRow.day == day)).mappings().first()
        return None if row is None else dict(row)

    def between(self, first: date, last: date) -> list[dict]:
        """The notes from `first` to `last`, both kept, oldest first: what her chat shows among its turns."""
        query = (
            select(BriefRow.__table__)
            .where(BriefRow.day >= first, BriefRow.day <= last)
            .order_by(BriefRow.day)
        )
        with self.engine.connect() as db:
            return [dict(row) for row in db.execute(query).mappings().all()]

    def claim(self, day: date) -> bool:
        """Takes the day's note for sending, once: False when it was taken before, by this job or another."""
        with self.engine.begin() as db:
            return (
                db.execute(
                    update(BriefRow)
                    .where(BriefRow.day == day, BriefRow.state == "made")
                    .values(state="sending")
                ).rowcount
                == 1
            )

    def sent(self, day: date, pushed: int, failed: int, now: datetime) -> None:
        with self.engine.begin() as db:
            moved = db.execute(
                update(BriefRow)
                .where(BriefRow.day == day, BriefRow.state == "sending")
                .values(state="sent", sent_at=now, pushed=pushed, push_failed=failed)
            ).rowcount
        if moved != 1:
            raise ValueError("that note wasn't being sent")


@dataclass(frozen=True)
class Subscription:
    id: str
    endpoint: str
    p256dh: str
    auth: str


_B64URL = re.compile(r"[A-Za-z0-9_-]+")


class PushSubscriptions:
    """The phones signed up for her notes. Only Apple's push service, at most SUBSCRIPTIONS_MAX at once: a new one puts
    the oldest aside. Nothing here logs or returns an address but to the one sender."""

    def __init__(self, engine: Engine):
        self.engine = engine

    def add(self, endpoint: str, p256dh: str, auth: str, now: datetime) -> str:
        if not endpoint.startswith(f"https://{PUSH_HOST}/") or not (
            _B64URL.fullmatch(p256dh) and len(p256dh) == 87 and _B64URL.fullmatch(auth) and len(auth) == 22
        ):
            raise ValueError("not a push address of Apple's")
        with self.engine.begin() as db:
            found = db.execute(
                select(PushSubscriptionRow.id).where(PushSubscriptionRow.endpoint == endpoint)
            ).scalar()
            if found is not None:
                db.execute(
                    update(PushSubscriptionRow)
                    .where(PushSubscriptionRow.id == found)
                    .values(p256dh=p256dh, auth=auth, state="active", added_at=now)
                )
                subscription_id = found
            else:
                subscription_id = f"p_{uuid.uuid4().hex[:20]}"
                db.execute(
                    insert(PushSubscriptionRow).values(
                        id=subscription_id, endpoint=endpoint, p256dh=p256dh, auth=auth, added_at=now,
                        state="active", sent_at=None, last_status=None,
                    )
                )  # fmt: skip
            active = list(
                db.execute(
                    select(PushSubscriptionRow.id)
                    .where(PushSubscriptionRow.state == "active")
                    .order_by(
                        PushSubscriptionRow.added_at.desc(), literal_column("push_subscriptions.rowid").desc()
                    )
                ).scalars()
            )
            if len(active) > SUBSCRIPTIONS_MAX:
                db.execute(
                    update(PushSubscriptionRow)
                    .where(PushSubscriptionRow.id.in_(active[SUBSCRIPTIONS_MAX:]))
                    .values(state="replaced")
                )
        return subscription_id

    def active(self) -> list[Subscription]:
        query = (
            select(PushSubscriptionRow.id, PushSubscriptionRow.endpoint, PushSubscriptionRow.p256dh,
                   PushSubscriptionRow.auth)
            .where(PushSubscriptionRow.state == "active")
            .order_by(PushSubscriptionRow.added_at)
        )  # fmt: skip
        with self.engine.connect() as db:
            return [Subscription(*row) for row in db.execute(query)]

    def count(self) -> int:
        query = (
            select(func.count()).select_from(PushSubscriptionRow).where(PushSubscriptionRow.state == "active")
        )
        with self.engine.connect() as db:
            return db.execute(query).scalar_one()

    def remove(self, endpoint: str) -> bool:
        """The owner turned notes off on a phone: its push address and keys are deleted, whatever state they were in,
        so no note can go to it again. Signing up again makes a new row. True when there was one."""
        with self.engine.begin() as db:
            gone = db.execute(
                PushSubscriptionRow.__table__.delete().where(PushSubscriptionRow.endpoint == endpoint)
            )
        return gone.rowcount > 0

    def answered(self, subscription_id: str, status: int, now: datetime) -> None:
        """What the push service said. 404 and 410 mean the phone has gone, so it gets no more notes."""
        values = {"sent_at": now, "last_status": max(0, min(status, 999))}
        if status in (404, 410):
            values["state"] = "gone"
        with self.engine.begin() as db:
            db.execute(
                update(PushSubscriptionRow).where(PushSubscriptionRow.id == subscription_id).values(**values)
            )


@dataclass(frozen=True)
class StoredMap:
    id: str
    tab: str
    body: str  # sheetmap.Map.as_json
    layout: str
    fingerprint: str
    lines: int
    state: str
    job_id: str
    made_at: datetime
    decided_at: datetime | None


class NotConfirmed(ValueError):
    """The owner's yes doesn't match the map waiting: another map, another fingerprint, or none waiting."""


class SheetMaps:
    """Her maps of the budget sheet. A new one waits for the owner's yes and replaces any still waiting; a yes makes
    it the one plain code reads by, and replaces the one before. Places of cells only, never what they hold."""

    def __init__(self, engine: Engine):
        self.engine = engine

    def _one(self, db, **where) -> StoredMap | None:
        query = select(SheetMapRow.__table__)
        for column, value in where.items():
            query = query.where(getattr(SheetMapRow, column) == value)
        row = db.execute(query.order_by(SheetMapRow.made_at.desc()).limit(1)).mappings().first()
        return None if row is None else StoredMap(**{k: v for k, v in row.items() if k != "sheet"})

    def waiting(self) -> StoredMap | None:
        with self.engine.connect() as db:
            return self._one(db, state="waiting")

    def confirmed(self) -> StoredMap | None:
        with self.engine.connect() as db:
            return self._one(db, state="confirmed")

    def propose(self, tab: str, body: str, layout: str, fingerprint: str, lines: int, job_id: str,
                now: datetime) -> StoredMap:  # fmt: skip
        if not (_DIGEST.fullmatch(layout) and _DIGEST.fullmatch(fingerprint)):
            raise ValueError("a layout and a fingerprint are 64 hex characters")
        map_id = f"map_{uuid.uuid4().hex[:20]}"
        with self.engine.begin() as db:
            db.execute(
                update(SheetMapRow)
                .where(SheetMapRow.state == "waiting")
                .values(state="replaced", decided_at=now)
            )
            db.execute(
                insert(SheetMapRow).values(
                    id=map_id, sheet="budget", tab=tab, body=body, layout=layout, fingerprint=fingerprint,
                    lines=lines, state="waiting", job_id=job_id, made_at=now, decided_at=None,
                )
            )  # fmt: skip
            return self._one(db, id=map_id)

    def confirm(self, map_id: str, fingerprint: str, now: datetime) -> StoredMap:
        """The owner's yes to the map waiting, by its ID and fingerprint. Checking it against the sheet as it is now
        is the caller's, before this."""
        with self.engine.begin() as db:
            waiting = self._one(db, state="waiting")
            if waiting is None or waiting.id != map_id or waiting.fingerprint != fingerprint:
                raise NotConfirmed("no map waits with that ID and fingerprint")
            db.execute(
                update(SheetMapRow)
                .where(SheetMapRow.state == "confirmed")
                .values(state="replaced", decided_at=now)
            )
            db.execute(
                update(SheetMapRow).where(SheetMapRow.id == map_id).values(state="confirmed", decided_at=now)
            )
            return self._one(db, id=map_id)

    def decline(self, map_id: str, now: datetime) -> None:
        with self.engine.begin() as db:
            done = db.execute(
                update(SheetMapRow)
                .where(SheetMapRow.id == map_id, SheetMapRow.state == "waiting")
                .values(state="declined", decided_at=now)
            ).rowcount
        if not done:
            raise NotConfirmed("no map waits with that ID")


@dataclass(frozen=True)
class StoredPlannerMap:
    id: str
    body: str  # plannermap.Map.as_json
    layout: str
    fingerprint: str
    months: int
    lists: int
    state: str
    job_id: str
    made_at: datetime
    decided_at: datetime | None


class PlannerMaps:
    """Her maps of the planner, kept as her maps of the budget sheet are (`SheetMaps`): a new one waits for the
    owner's yes and replaces any still waiting; a yes makes it the one plain code reads by, and replaces the one before.
    Places, columns and numbers only, never what the cells hold."""

    def __init__(self, engine: Engine):
        self.engine = engine

    def _one(self, db, **where) -> StoredPlannerMap | None:
        query = select(PlannerMapRow.__table__)
        for column, value in where.items():
            query = query.where(getattr(PlannerMapRow, column) == value)
        row = db.execute(query.order_by(PlannerMapRow.made_at.desc()).limit(1)).mappings().first()
        return None if row is None else StoredPlannerMap(**row)

    def waiting(self) -> StoredPlannerMap | None:
        with self.engine.connect() as db:
            return self._one(db, state="waiting")

    def confirmed(self) -> StoredPlannerMap | None:
        with self.engine.connect() as db:
            return self._one(db, state="confirmed")

    def propose(self, body: str, layout: str, fingerprint: str, months: int, lists: int, job_id: str,
                now: datetime) -> StoredPlannerMap:  # fmt: skip
        if not (_DIGEST.fullmatch(layout) and _DIGEST.fullmatch(fingerprint)):
            raise ValueError("a layout and a fingerprint are 64 hex characters")
        map_id = f"pmap_{uuid.uuid4().hex[:20]}"
        with self.engine.begin() as db:
            db.execute(
                update(PlannerMapRow)
                .where(PlannerMapRow.state == "waiting")
                .values(state="replaced", decided_at=now)
            )
            db.execute(
                insert(PlannerMapRow).values(
                    id=map_id, body=body, layout=layout, fingerprint=fingerprint, months=months, lists=lists,
                    state="waiting", job_id=job_id, made_at=now, decided_at=None,
                )
            )  # fmt: skip
            return self._one(db, id=map_id)

    def confirm(self, map_id: str, fingerprint: str, now: datetime) -> StoredPlannerMap:
        """The owner's yes to the map waiting, by its ID and fingerprint. Checking it against the planner as it is now
        is the caller's, before this."""
        with self.engine.begin() as db:
            waiting = self._one(db, state="waiting")
            if waiting is None or waiting.id != map_id or waiting.fingerprint != fingerprint:
                raise NotConfirmed("no map waits with that ID and fingerprint")
            db.execute(
                update(PlannerMapRow)
                .where(PlannerMapRow.state == "confirmed")
                .values(state="replaced", decided_at=now)
            )
            db.execute(
                update(PlannerMapRow)
                .where(PlannerMapRow.id == map_id)
                .values(state="confirmed", decided_at=now)
            )
            return self._one(db, id=map_id)

    def decline(self, map_id: str, now: datetime) -> None:
        with self.engine.begin() as db:
            done = db.execute(
                update(PlannerMapRow)
                .where(PlannerMapRow.id == map_id, PlannerMapRow.state == "waiting")
                .values(state="declined", decided_at=now)
            ).rowcount
        if not done:
            raise NotConfirmed("no map waits with that ID")


# Her memory (docs/architecture.md, Her memory; domain/notes.py)


class Full(ValueError):
    """She keeps at most notes.NOTES_MAX notes: a new one waits until dreaming or the owner makes room."""


class Notes:
    """Her notes, the source of truth her index is built from, and which of them the index holds.

    A note comes only from `notes.make`. Made again from the same source it is the same note: a kept one takes the
    new fields, and one that was forgotten, merged or marked as clashing stays as it is, so a forgotten note never
    comes back by itself."""

    def __init__(self, engine: Engine):
        self.engine = engine

    def add(self, made: Sequence[Note]) -> tuple[list[str], list[str]]:
        """Keeps new notes and new fields for kept ones, all or none. Gives the IDs added and the IDs changed."""
        if any(not isinstance(n, Note) or n.id != notes.note_id(n.namespace, n.kind, n.source, n.source_id)
               for n in made):  # fmt: skip
            raise ValueError("a note that notes.make didn't make")
        added, changed = [], []
        with self.engine.begin() as db:
            have = {
                r["id"]: r
                for r in db.execute(
                    select(NoteRow.id, NoteRow.value, NoteRow.state).where(
                        NoteRow.id.in_([n.id for n in made])
                    )
                ).mappings()
            }
            kept = db.execute(
                select(func.count()).select_from(NoteRow).where(NoteRow.state == "kept")
            ).scalar_one()
            for n in made:
                row = have.get(n.id)
                if row is None:
                    if kept >= notes.NOTES_MAX:
                        raise Full(f"she keeps at most {notes.NOTES_MAX} notes")
                    db.execute(insert(NoteRow).values(_note_row(n)))
                    have[n.id] = {"id": n.id, "value": n.value, "state": "kept"}
                    added.append(n.id)
                    kept += 1
                elif row["state"] == "kept" and row["value"] != n.value:
                    db.execute(update(NoteRow).where(NoteRow.id == n.id).values(value=n.value))
                    row = have[n.id] = {**row, "value": n.value}
                    changed.append(n.id)
        return added, changed

    def get(self, ids: Sequence[str]) -> dict[str, Note]:
        """The notes with these IDs, in any state."""
        with self.engine.connect() as db:
            rows = db.execute(select(NoteRow.__table__).where(NoteRow.id.in_(list(ids)))).mappings().all()
        return {r["id"]: _note(r) for r in rows}

    def kept(self, namespace: str | None = None, kinds: Sequence[str] | None = None) -> list[Note]:
        query = select(NoteRow.__table__).where(NoteRow.state == "kept")
        if namespace is not None:
            query = query.where(NoteRow.namespace == namespace)
        if kinds is not None:
            query = query.where(NoteRow.kind.in_(list(kinds)))
        with self.engine.connect() as db:
            rows = db.execute(query.order_by(NoteRow.made_at, NoteRow.id)).mappings().all()
        return [_note(r) for r in rows]

    def count(self) -> int:
        """Kept notes."""
        with self.engine.connect() as db:
            return db.execute(
                select(func.count()).select_from(NoteRow).where(NoteRow.state == "kept")
            ).scalar_one()

    def tally(self) -> dict[tuple[str, str, str], int]:
        """How many notes, by namespace, kind and state."""
        query = select(NoteRow.namespace, NoteRow.kind, NoteRow.state, func.count()).group_by(
            NoteRow.namespace, NoteRow.kind, NoteRow.state
        )
        with self.engine.connect() as db:
            return {(r[0], r[1], r[2]): r[3] for r in db.execute(query)}

    def forget(self, ids: Sequence[str]) -> int:
        """Marks notes forgotten. Their records leave the index at the next sync. Gives how many changed."""
        with self.engine.begin() as db:
            return db.execute(
                update(NoteRow)
                .where(NoteRow.id.in_(list(ids)), NoteRow.state != "forgotten")
                .values(state="forgotten")
            ).rowcount

    def used(self, ids: Sequence[str], now: datetime) -> None:
        with self.engine.begin() as db:
            db.execute(update(NoteRow).where(NoteRow.id.in_(list(ids))).values(used_at=now))

    # what the index should hold

    def unsent(self) -> list[Note]:
        """Kept notes the index doesn't hold as they are now: never sent, or sent with other words."""
        sent = self.sent_hashes()
        return [n for n in self.kept() if sent.get(n.id) != notes.record(n).hash]

    def unwanted(self) -> list[tuple[str, str]]:
        """(ID, namespace) of each record in the index whose note isn't kept any more."""
        query = (
            select(MemoryRecordRow.note_id, MemoryRecordRow.namespace)
            .outerjoin(NoteRow, NoteRow.id == MemoryRecordRow.note_id)
            .where((NoteRow.state.is_(None)) | (NoteRow.state != "kept"))
            .order_by(MemoryRecordRow.note_id)
        )
        with self.engine.connect() as db:
            return [(r[0], r[1]) for r in db.execute(query)]

    def not_kept(self) -> list[tuple[str, str]]:
        """(ID, namespace) of every note that isn't kept, sent or not: what a rebuild deletes from the index."""
        query = select(NoteRow.id, NoteRow.namespace).where(NoteRow.state != "kept").order_by(NoteRow.id)
        with self.engine.connect() as db:
            return [(r[0], r[1]) for r in db.execute(query)]

    def sent_hashes(self) -> dict[str, str]:
        with self.engine.connect() as db:
            return {r[0]: r[1] for r in db.execute(select(MemoryRecordRow.note_id, MemoryRecordRow.hash))}

    def mark_sent(self, records: Sequence[Record], now: datetime) -> None:
        """After the index said yes to these records."""
        with self.engine.begin() as db:
            for r in records:
                values = {"namespace": r.namespace, "hash": r.hash, "sent_at": now}
                if (
                    db.execute(
                        update(MemoryRecordRow).where(MemoryRecordRow.note_id == r.id).values(**values)
                    ).rowcount
                    == 0
                ):
                    db.execute(insert(MemoryRecordRow).values(note_id=r.id, **values))

    def mark_deleted(self, ids: Sequence[str]) -> None:
        """After the index said yes to deleting these records."""
        with self.engine.begin() as db:
            db.execute(MemoryRecordRow.__table__.delete().where(MemoryRecordRow.note_id.in_(list(ids))))

    def mark_all_unsent(self) -> None:
        """For a rebuild: as if the index held nothing."""
        with self.engine.begin() as db:
            db.execute(MemoryRecordRow.__table__.delete())

    # dreaming (domain/dreaming.py): each change is kept in note_marks with the state before, so a dream can be undone

    def merge(self, into: str, ids: Sequence[str], dream_id: str, now: datetime) -> int:
        """Marks kept notes `merged` into the kept note `into`, of the same namespace and kind. A note that isn't
        kept, or isn't like `into`, is left as it is. Gives how many were merged."""
        with self.engine.begin() as db:
            top = db.execute(
                select(NoteRow.namespace, NoteRow.kind).where(NoteRow.id == into, NoteRow.state == "kept")
            ).first()
            if top is None:
                return 0
            return self._mark(db, [i for i in ids if i != into], "merged", into, dream_id, now, tuple(top))

    def flag(
        self, ids: Sequence[str], mark: str, dream_id: str, now: datetime, other: str | None = None
    ) -> int:
        """Marks kept notes: `clashing` (out of use until the owner settles it, beside the kept note `other`), `old`
        (only marked, still in use) or `retired` (one of her own lessons, out of use for good unless the dream is
        undone). Gives how many were marked."""
        if mark not in ("clashing", "old", "retired"):
            raise ValueError("a mark that isn't clashing, old or retired")
        with self.engine.begin() as db:
            like = None
            if other is not None:
                top = db.execute(
                    select(NoteRow.namespace, NoteRow.kind).where(
                        NoteRow.id == other, NoteRow.state == "kept"
                    )
                ).first()
                if top is None:
                    return 0
                like = tuple(top)
            return self._mark(db, [i for i in ids if i != other], mark, other, dream_id, now, like)

    def _mark(self, db, ids, mark, other, dream_id, now, like) -> int:
        rows = db.execute(
            select(NoteRow.id, NoteRow.namespace, NoteRow.kind).where(
                NoteRow.id.in_(list(ids)), NoteRow.state == "kept"
            )
        ).all()
        done = set(
            db.execute(
                select(NoteMarkRow.note_id).where(
                    NoteMarkRow.dream_id == dream_id, NoteMarkRow.note_id.in_(list(ids))
                )
            ).scalars()
        )
        state = {"merged": "merged", "clashing": "clashing", "retired": "forgotten", "old": "kept"}[mark]
        n = 0
        for note_id, namespace, kind in sorted(rows):
            if note_id in done or (like is not None and (namespace, kind) != like):
                continue
            if (
                mark == "retired" and namespace != "fleur"
            ):  # the owner's notes are only ever forgotten by the owner
                continue
            db.execute(update(NoteRow).where(NoteRow.id == note_id).values(state=state))
            db.execute(insert(NoteMarkRow).values(
                dream_id=dream_id, note_id=note_id, mark=mark, other=other, was="kept", made_at=now
            ))  # fmt: skip
            n += 1
        return n

    def restore(self, dream_id: str, now: datetime) -> tuple[int, int]:
        """Undoes a dream: each note it marked goes back to its state before, if it still holds the state the dream
        gave it. Gives (put back, left because the note changed since). Undoing it again changes nothing more."""
        restored = left = 0
        with self.engine.begin() as db:
            marks = db.execute(
                select(NoteMarkRow.note_id, NoteMarkRow.mark, NoteMarkRow.was).where(
                    NoteMarkRow.dream_id == dream_id, NoteMarkRow.undone_at.is_(None)
                )
            ).all()
            for note_id, mark, was in marks:
                set_to = {"merged": "merged", "clashing": "clashing", "retired": "forgotten", "old": was}[
                    mark
                ]
                changed = db.execute(
                    update(NoteRow).where(NoteRow.id == note_id, NoteRow.state == set_to).values(state=was)
                ).rowcount
                restored, left = restored + changed, left + (1 - changed)
                db.execute(
                    update(NoteMarkRow)
                    .where(NoteMarkRow.dream_id == dream_id, NoteMarkRow.note_id == note_id)
                    .values(undone_at=now)
                )
            db.execute(update(DreamRow).where(DreamRow.id == dream_id, DreamRow.undone_at.is_(None))
                       .values(undone_at=now))  # fmt: skip
        return restored, left

    def marks(self, dream_id: str) -> list[tuple[str, str, str | None, str | None]]:
        """(note ID, mark, the other note's ID, when it was undone) for each change a dream made."""
        query = (
            select(NoteMarkRow.note_id, NoteMarkRow.mark, NoteMarkRow.other, NoteMarkRow.undone_at)
            .where(NoteMarkRow.dream_id == dream_id)
            .order_by(NoteMarkRow.mark, NoteMarkRow.note_id)
        )
        with self.engine.connect() as db:
            return [tuple(r) for r in db.execute(query)]

    def merged_into(self, ids: Sequence[str]) -> dict[str, str]:
        """For each of these notes that a dream merged, and that is still merged, the kept note it joined, following a
        note merged into one merged again later. A note that isn't merged, or whose chain ends in no kept note, is left
        out."""

        def state(db, note_id):
            return db.execute(select(NoteRow.state).where(NoteRow.id == note_id)).scalar_one_or_none()

        def joined(db, note_id):
            return db.execute(
                select(NoteMarkRow.other)
                .where(NoteMarkRow.note_id == note_id, NoteMarkRow.mark == "merged", NoteMarkRow.undone_at.is_(None))
                .order_by(NoteMarkRow.made_at.desc())
            ).scalar()  # fmt: skip

        out: dict[str, str] = {}
        with self.engine.connect() as db:
            for start in ids:
                at, seen = start, {start}
                while state(db, at) == "merged" and len(seen) <= 10:
                    at = joined(db, at)
                    if at is None or at in seen:
                        break
                    seen.add(at)
                    if state(db, at) == "kept":
                        out[start] = at
                        break
        return out

    def marked_old(self) -> set[str]:
        """Kept notes a dream marked as looking old, not undone."""
        query = (
            select(NoteMarkRow.note_id)
            .join(NoteRow, NoteRow.id == NoteMarkRow.note_id)
            .where(NoteMarkRow.mark == "old", NoteMarkRow.undone_at.is_(None), NoteRow.state == "kept")
        )
        with self.engine.connect() as db:
            return set(db.execute(query).scalars())


class Dreams:
    """Each night's dream, and where the next one starts: after the last new note it looked at."""

    def __init__(self, engine: Engine):
        self.engine = engine

    def since(self) -> tuple[datetime, str] | None:
        """The last new note any dream looked at, as (made at, ID), or None before the first."""
        query = (
            select(DreamRow.through_at, DreamRow.through_id)
            .where(DreamRow.through_at.is_not(None))
            .order_by(DreamRow.through_at.desc(), DreamRow.through_id.desc())
            .limit(1)
        )
        with self.engine.connect() as db:
            row = db.execute(query).first()
        return None if row is None else (row[0], row[1])

    def done(self, dream_id: str, at: datetime, through: tuple[datetime, str] | None) -> None:
        with self.engine.begin() as db:
            db.execute(insert(DreamRow).values(
                id=dream_id, at=at, through_at=None if through is None else through[0],
                through_id=None if through is None else through[1],
            ))  # fmt: skip

    def last(self) -> str | None:
        """The latest dream's ID."""
        with self.engine.connect() as db:
            return db.execute(select(DreamRow.id).order_by(DreamRow.at.desc()).limit(1)).scalar()


def _note_row(n: Note) -> dict:
    return {
        "id": n.id, "namespace": n.namespace, "kind": n.kind, "subject": n.subject, "value": n.value,
        "source": n.source, "source_id": n.source_id, "made_at": n.made_at, "used_at": n.used_at, "state": n.state,
    }  # fmt: skip


def _note(row) -> Note:
    return Note(
        row["id"], row["namespace"], row["kind"], row["subject"], notes.read_value(row["kind"], row["value"]),
        row["source"], row["source_id"], row["made_at"], row["used_at"], row["state"],
    )  # fmt: skip


# The owner's corrections (domain/corrections.py; docs/architecture.md, Corrections)


@dataclass(frozen=True)
class Correction:
    id: str
    about: str  # expense or plan_line
    expense_id: str | None
    subject: str
    what: str
    checkin_id: str | None
    seen_at: datetime


class Corrections:
    """Each change the owner made that she learns from, recorded once, with the question she asked about it; and the
    plan's lines as the last run read them."""

    def __init__(self, engine: Engine):
        self.engine = engine

    def logged(self) -> list[Logged]:
        """Every expense she logged that still has its row in her tab: the rows of each write that is done, or undone
        with rows the owner kept, joined with `expenses`, in the order they were written."""
        writes = select(LogWriteRow.__table__).where(LogWriteRow.state.in_(["done", "undone"]))
        expenses = select(ExpenseRow.__table__).where(
            ExpenseRow.source == "receipt", ExpenseRow.state == "logged"
        )
        with self.engine.connect() as db:
            by_receipt = {r["source_id"]: r for r in db.execute(expenses).mappings()}
            done = [_write(r) for r in db.execute(writes.order_by(LogWriteRow.planned_at, _ORDER)).mappings()]
        out = []
        for w in done:
            for i, receipt in enumerate(w.sources):
                e = by_receipt.get(receipt)
                if e is None:
                    continue
                out.append(
                    Logged(e["id"], receipt, e["paid_on"], e["shop"], e["line"], e["amount"], e["currency"],
                           w.first_row + i, w.hashes[i])
                )  # fmt: skip
        return out

    def seen(self) -> set[tuple[str, str]]:
        """(expense ID, row hash) of every row change already recorded."""
        query = select(CorrectionRow.expense_id, CorrectionRow.row_hash).where(
            CorrectionRow.about == "expense"
        )
        with self.engine.connect() as db:
            return {(r[0], r[1]) for r in db.execute(query)}

    def record(
        self,
        about: str,
        subject: str,
        what: str,
        now: datetime,
        job_id: str | None,
        expense_id: str | None = None,
        row_hash: str | None = None,
        ask: str | None = None,
        correction_id: str | None = None,
    ) -> tuple[str, str | None] | None:
        """Records one change, and books her question about it (a check-in of kind `ask`) in the same step. Gives its
        ID and the question's, or None when this change of this row was recorded before."""
        correction_id = correction_id or f"k_{uuid.uuid4().hex[:20]}"
        with self.engine.begin() as db:
            if (
                expense_id is not None
                and db.execute(
                    select(CorrectionRow.id).where(
                        CorrectionRow.expense_id == expense_id, CorrectionRow.row_hash == row_hash
                    )
                ).first()
            ):
                return None
            checkin_id = None
            if ask is not None:
                checkin_id = Checkins(self.engine).add(ask, "correction", correction_id, now, db)
            db.execute(
                insert(CorrectionRow).values(
                    id=correction_id, about=about, expense_id=expense_id, row_hash=row_hash,
                    subject=subject[:SHORT], what=what, checkin_id=checkin_id, job_id=job_id, seen_at=now,
                )
            )  # fmt: skip
        return correction_id, checkin_id

    def get(self, correction_id: str) -> Correction | None:
        query = select(CorrectionRow.__table__).where(CorrectionRow.id == correction_id)
        with self.engine.connect() as db:
            r = db.execute(query).mappings().first()
        if r is None:
            return None
        return Correction(r["id"], r["about"], r["expense_id"], r["subject"], r["what"], r["checkin_id"],
                          r["seen_at"])  # fmt: skip

    def paid_on(self, expense_id: str) -> date | None:
        with self.engine.connect() as db:
            return db.execute(select(ExpenseRow.paid_on).where(ExpenseRow.id == expense_id)).scalar()

    def asked_about(self, subjects: Sequence[str]) -> set[str]:
        """Which of these shops or lines a question still waits about, in any case of letters."""
        query = (
            select(CorrectionRow.subject)
            .join(CheckinRow, CheckinRow.id == CorrectionRow.checkin_id)
            .where(CheckinRow.state == "waiting")
        )
        with self.engine.connect() as db:
            waiting = {s.casefold() for s in db.execute(query).scalars()}
        return {s for s in subjects if s.casefold() in waiting}

    def plan_seen(self) -> tuple[str | None, dict[str, int]]:
        """The map the plan was last read by, and each line's monthly amount in centavos then."""
        with self.engine.connect() as db:
            rows = db.execute(select(PlanSeenRow.line, PlanSeenRow.basis, PlanSeenRow.centavos)).all()
        bases = {r[1] for r in rows}
        return (bases.pop() if len(bases) == 1 else None), {r[0]: r[2] for r in rows}

    def keep_plan(self, basis: str, amounts: dict[str, int], now: datetime) -> None:
        """The plan as this run read it, in place of the one before, all at once."""
        with self.engine.begin() as db:
            db.execute(PlanSeenRow.__table__.delete())
            if amounts:
                db.execute(
                    insert(PlanSeenRow),
                    [{"line": n, "basis": basis, "centavos": c, "seen_at": now} for n, c in amounts.items()],
                )


# The memory page (services/owner.py, build plan Phase 5, task 4): its one-time form tokens, and the owner's own changes


class FormTokens:
    """One-time form tokens for her site's forms (safety promise 17). Only a token's hash is kept. A token is good
    once, for LIFETIME, for the page it was made for. At most MOST wait at once, and past that the oldest goes."""

    LIFETIME = timedelta(hours=1)
    MOST = 100
    SHAPE = re.compile(r"[A-Za-z0-9_-]{43}")

    def __init__(self, engine: Engine):
        self.engine = engine

    def make(self, purpose: str, now: datetime) -> str:
        token = secrets.token_urlsafe(32)
        with self.engine.begin() as db:
            db.execute(FormTokenRow.__table__.delete().where(
                FormTokenRow.used_at.is_not(None) | (FormTokenRow.made_at <= now - self.LIFETIME)
            ))  # fmt: skip
            waiting = db.execute(
                select(FormTokenRow.hash).order_by(FormTokenRow.made_at, FormTokenRow.hash)
            ).scalars()
            waiting = list(waiting)
            if len(waiting) >= self.MOST:
                gone = waiting[: len(waiting) - self.MOST + 1]
                db.execute(FormTokenRow.__table__.delete().where(FormTokenRow.hash.in_(gone)))
            db.execute(insert(FormTokenRow).values(hash=_token_hash(token), purpose=purpose, made_at=now))
        return token

    def use(self, purpose: str, token: object, now: datetime) -> bool:
        """True once for a token this site made for `purpose` within LIFETIME; False for anything else, and after."""
        if not isinstance(token, str) or not self.SHAPE.fullmatch(token):
            return False
        with self.engine.begin() as db:
            return db.execute(
                update(FormTokenRow)
                .where(
                    FormTokenRow.hash == _token_hash(token), FormTokenRow.purpose == purpose,
                    FormTokenRow.used_at.is_(None), FormTokenRow.made_at > now - self.LIFETIME,
                    FormTokenRow.made_at <= now,
                )
                .values(used_at=now)
            ).rowcount == 1  # fmt: skip


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


@dataclass(frozen=True)
class Clash:
    """A note a dream set aside (`clashing`, out of use), and the kept note it lost to. `current` is None once that
    note isn't kept any more, so only the set-aside note is left to settle."""

    set_aside: Note
    current: Note | None


class MemoryPage:
    """What the memory page shows, and the owner's two changes to her notes: forget one, or settle a clash. Each change
    is written in `memory_choices` with each note's state before, never in a dream's `note_marks`, so undoing a dream
    leaves a note the owner settled as the owner left it (Notes.restore puts back only a note still as the dream left
    it). A note's repeats, merged into it by a dream, go with it, so undoing that dream can't bring its words back."""

    CLASHES_MAX = 50

    def __init__(self, engine: Engine):
        self.engine = engine

    def kept(self, start: int, most: int) -> list[Note]:
        """Kept notes, the owner's first, then by kind, newest first."""
        query = (
            select(NoteRow.__table__).where(NoteRow.state == "kept")
            .order_by(NoteRow.namespace.desc(), NoteRow.kind, NoteRow.made_at.desc(), NoteRow.id)
            .offset(start).limit(most)
        )  # fmt: skip
        with self.engine.connect() as db:
            return [_note(r) for r in db.execute(query).mappings()]

    def states(self) -> dict[str, int]:
        query = select(NoteRow.state, func.count()).group_by(NoteRow.state)
        with self.engine.connect() as db:
            return {state: n for state, n in db.execute(query)}

    def repeats(self, ids: Sequence[str]) -> dict[str, int]:
        """How many repeats a dream merged into each of these notes, and are still merged."""
        query = (
            select(NoteMarkRow.other, func.count(func.distinct(NoteMarkRow.note_id)))
            .join(NoteRow, NoteRow.id == NoteMarkRow.note_id)
            .where(NoteMarkRow.mark == "merged", NoteMarkRow.undone_at.is_(None), NoteRow.state == "merged",
                   NoteMarkRow.other.in_(list(ids)))
            .group_by(NoteMarkRow.other)
        )  # fmt: skip
        with self.engine.connect() as db:
            return {other: n for other, n in db.execute(query)}

    def clashes(self) -> list[Clash]:
        """Each note set aside in a clash, newest first, with the kept note it lost to."""
        with self.engine.connect() as db:
            rows = db.execute(
                select(NoteRow.__table__).where(NoteRow.state == "clashing")
                .order_by(NoteRow.made_at.desc(), NoteRow.id).limit(self.CLASHES_MAX)
            ).mappings().all()  # fmt: skip
            out = []
            for row in rows:
                other = self._current(db, row["id"])
                found = None if other is None else db.execute(
                    select(NoteRow.__table__).where(NoteRow.id == other)
                ).mappings().first()  # fmt: skip
                out.append(Clash(_note(row), None if found is None else _note(found)))
        return out

    def forget(self, note_id: str, now: datetime) -> list[str]:
        """Forgets a note that isn't forgotten yet, with its repeats. Gives the IDs forgotten: none if there was
        nothing to forget. Their records leave the index at the next sync, by ID."""
        with self.engine.begin() as db:
            if self._state(db, note_id) in (None, "forgotten"):
                return []
            return self._set(db, self._with_repeats(db, [note_id]), "forgotten", "forgot", _choice(), now)

    def settle(self, set_aside: str, current: str | None, use_it: bool, now: datetime) -> list[str]:
        """Settles a clash as the owner chose. `use_it`: the set-aside note goes back in use, and the note it lost to,
        if still kept, is forgotten. Otherwise the set-aside note is forgotten. `current` is the note the page showed
        it beside; if that isn't the note it lost to now, or the note isn't set aside any more, nothing changes and
        this gives no IDs. Otherwise the IDs changed."""
        with self.engine.begin() as db:
            if self._state(db, set_aside) != "clashing" or self._current(db, set_aside) != current:
                return []
            choice = _choice()
            if not use_it:
                return self._set(db, self._with_repeats(db, [set_aside]), "forgotten", "settled", choice, now)
            changed = self._set(db, [set_aside], "kept", "settled", choice, now)
            if current is not None:
                changed += self._set(
                    db, self._with_repeats(db, [current]), "forgotten", "settled", choice, now
                )
            return changed

    def choices(self) -> list[tuple[str, str, str, str]]:
        """(note ID, what the owner did, state before, state after), oldest first."""
        query = select(MemoryChoiceRow.note_id, MemoryChoiceRow.act, MemoryChoiceRow.was, MemoryChoiceRow.now)
        with self.engine.connect() as db:
            return [
                tuple(r) for r in db.execute(query.order_by(MemoryChoiceRow.made_at, MemoryChoiceRow.note_id))
            ]

    @staticmethod
    def _state(db, note_id: str) -> str | None:
        return db.execute(select(NoteRow.state).where(NoteRow.id == note_id)).scalar()

    @staticmethod
    def _current(db, set_aside: str) -> str | None:
        """The kept note a clashing note lost to, from the dream that set it aside and wasn't undone."""
        other = db.execute(
            select(NoteMarkRow.other)
            .where(NoteMarkRow.note_id == set_aside, NoteMarkRow.mark == "clashing", NoteMarkRow.undone_at.is_(None))
            .order_by(NoteMarkRow.made_at.desc()).limit(1)
        ).scalar()  # fmt: skip
        if other is None:
            return None
        return (
            other if db.execute(select(NoteRow.state).where(NoteRow.id == other)).scalar() == "kept" else None
        )

    @staticmethod
    def _with_repeats(db, ids: list[str]) -> list[str]:
        """These notes, and every note a dream merged into them that is still merged, and so on."""
        found, frontier = list(ids), list(ids)
        while frontier:
            more = db.execute(
                select(NoteMarkRow.note_id).distinct()
                .join(NoteRow, NoteRow.id == NoteMarkRow.note_id)
                .where(NoteMarkRow.mark == "merged", NoteMarkRow.undone_at.is_(None), NoteRow.state == "merged",
                       NoteMarkRow.other.in_(frontier))
            ).scalars()  # fmt: skip
            frontier = sorted(set(more) - set(found))
            found += frontier
        return found

    @staticmethod
    def _set(db, ids: list[str], state: str, act: str, choice_id: str, now: datetime) -> list[str]:
        changed = []
        for note_id in ids:
            was = db.execute(select(NoteRow.state).where(NoteRow.id == note_id)).scalar()
            if was is None or was == state:
                continue
            db.execute(update(NoteRow).where(NoteRow.id == note_id, NoteRow.state == was).values(state=state))
            db.execute(insert(MemoryChoiceRow).values(
                choice_id=choice_id, note_id=note_id, act=act, was=was, now=state, made_at=now
            ))  # fmt: skip
            changed.append(note_id)
        return changed


def _choice() -> str:
    return f"mc_{uuid.uuid4().hex[:12]}"


# Her site's copy of the month (services/site_copy.py writes it, services/owner.py reads it; build plan Phase 6, task 1)


@dataclass(frozen=True)
class KeptLine:
    name: str
    budget: int  # centavos a month
    spent: int  # centavos this month


@dataclass(frozen=True)
class KeptMonth:
    """A month's standing as the last run counted it: amounts in centavos, its lines in the plan's order."""

    month: date  # its first day
    counted_at: datetime
    job_id: str | None
    verdict: str  # in_budget, over or unsure
    pay: int | None
    no_line: int
    problems: int
    lines: tuple[KeptLine, ...]


class Standings:
    """Each month's standing as the last run in it counted it from the sheet, for her site to show."""

    def __init__(self, engine: Engine):
        self.engine = engine

    def keep(self, month: KeptMonth) -> None:
        """This month's count in place of the one before it, all at once. An unsure month keeps no line."""
        if month.counted_at.tzinfo is None:
            raise ValueError("a time without a time zone")
        lines = () if month.verdict == "unsure" else month.lines
        with self.engine.begin() as db:
            db.execute(BudgetLineRow.__table__.delete().where(BudgetLineRow.month == month.month))
            db.execute(MonthStandingRow.__table__.delete().where(MonthStandingRow.month == month.month))
            db.execute(insert(MonthStandingRow).values(
                month=month.month, job_id=month.job_id, counted_at=month.counted_at, verdict=month.verdict,
                pay=month.pay, no_line=month.no_line, problems=month.problems, lines=len(lines),
            ))  # fmt: skip
            if lines:
                db.execute(insert(BudgetLineRow), [
                    {"month": month.month, "position": n, "line": x.name, "budget": x.budget, "spent": x.spent}
                    for n, x in enumerate(lines, 1)
                ])  # fmt: skip

    def get(self, month: date) -> KeptMonth | None:
        with self.engine.connect() as db:
            row = db.execute(
                select(MonthStandingRow.__table__).where(MonthStandingRow.month == month)
            ).first()
            if row is None:
                return None
            lines = db.execute(
                select(BudgetLineRow.line, BudgetLineRow.budget, BudgetLineRow.spent)
                .where(BudgetLineRow.month == month)
                .order_by(BudgetLineRow.position)
            ).all()
        return KeptMonth(row.month, row.counted_at, row.job_id, row.verdict, row.pay, row.no_line, row.problems,
                         tuple(KeptLine(*x) for x in lines))  # fmt: skip

    def months(self, most: int = 24) -> list[date]:
        """The months counted, the latest first."""
        with self.engine.connect() as db:
            return list(
                db.execute(
                    select(MonthStandingRow.month).order_by(MonthStandingRow.month.desc()).limit(most)
                ).scalars()
            )


@dataclass(frozen=True)
class KeptCost:
    """A coming cost with no line, as her site keeps it: the entry's title, its days, the suggested amount in centavos
    (None when there is nothing to go on) and what that amount rests on: past, typed or none."""

    title: str
    first: date
    last: date
    centavos: int | None
    basis: str


@dataclass(frozen=True)
class KeptLook:
    """Her last look-ahead: the Manila day it read the planner, when, how many costs it found with no line, and the
    ones kept, soonest first."""

    day: date
    read_at: datetime
    job_id: str | None
    coming: int
    costs: tuple[KeptCost, ...]


class Looks:
    """Her last look-ahead for her site to show. Each one replaces the one before, all at once."""

    def __init__(self, engine: Engine):
        self.engine = engine

    def keep(self, look: KeptLook) -> None:
        if look.read_at.tzinfo is None:
            raise ValueError("a time without a time zone")
        with self.engine.begin() as db:
            db.execute(ComingCostRow.__table__.delete())
            db.execute(ComingLookRow.__table__.delete())
            db.execute(insert(ComingLookRow).values(
                day=look.day, job_id=look.job_id, read_at=look.read_at, coming=look.coming, kept=len(look.costs),
            ))  # fmt: skip
            if look.costs:
                db.execute(insert(ComingCostRow), [
                    {"position": n, "title": c.title, "first": c.first, "last": c.last, "centavos": c.centavos,
                     "basis": c.basis}
                    for n, c in enumerate(look.costs, 1)
                ])  # fmt: skip

    def latest(self) -> KeptLook | None:
        with self.engine.connect() as db:
            row = db.execute(select(ComingLookRow.__table__)).first()
            if row is None:
                return None
            costs = db.execute(
                select(ComingCostRow.title, ComingCostRow.first, ComingCostRow.last, ComingCostRow.centavos,
                       ComingCostRow.basis).order_by(ComingCostRow.position)
            ).all()  # fmt: skip
        return KeptLook(row.day, row.read_at, row.job_id, row.coming, tuple(KeptCost(*c) for c in costs))


# How each month ended (services/outcomes.py writes it; build plan, Phase 7, task 5)


@dataclass(frozen=True)
class Suggestion:
    """Her look-ahead's judgement of one coming planner entry she said costs money, as `suggestions` keeps it."""

    key: str
    title: str
    first: date
    last: date
    line: str | None
    centavos: int | None
    basis: str  # line, past, typed or none
    sources: int


class Suggestions:
    """Her look-ahead's last judgement of each planner entry she said costs money, kept until it is in the past."""

    def __init__(self, engine: Engine):
        self.engine = engine

    def keep(
        self, judged: Sequence[Suggestion], on: date, through: date, now: datetime, job_id: str | None
    ) -> dict[str, int]:
        """This look's judgements in place of the last ones for the same entries. An entry still coming that this look
        covered and didn't judge as a cost, from the day after `on` through `through`, is `gone`. An entry whose first
        day has come stays as it was last judged before it."""
        if now.tzinfo is None:
            raise ValueError("a time without a time zone")
        keys = [s.key for s in judged]
        with self.engine.begin() as db:
            have = set(db.execute(select(SuggestionRow.key).where(SuggestionRow.key.in_(keys))).scalars())
            for s in judged:
                values = {"title": s.title, "first": s.first, "last": s.last, "line": s.line, "centavos": s.centavos,
                          "basis": s.basis, "sources": s.sources, "state": "standing", "job_id": job_id,
                          "last_at": now}  # fmt: skip
                if s.key in have:
                    db.execute(update(SuggestionRow).where(SuggestionRow.key == s.key).values(**values))
                else:
                    db.execute(
                        insert(SuggestionRow).values(key=s.key, first_job=job_id, first_at=now, **values)
                    )
            gone = db.execute(
                update(SuggestionRow)
                .where(SuggestionRow.state == "standing", SuggestionRow.first > on, SuggestionRow.first <= through,
                       SuggestionRow.key.not_in(keys))
                .values(state="gone", job_id=job_id, last_at=now)
            ).rowcount  # fmt: skip
        return {
            "judged_new": len(set(keys) - have),
            "judged_again": len(set(keys) & have),
            "judged_gone": gone,
        }

    def standing(self, first: date, end: date) -> list[Suggestion]:
        """The judgements still standing of entries whose first day is from `first` to before `end`."""
        query = (
            select(SuggestionRow.__table__)
            .where(SuggestionRow.state == "standing", SuggestionRow.first >= first, SuggestionRow.first < end)
            .order_by(SuggestionRow.first, SuggestionRow.key)
        )
        with self.engine.connect() as db:
            return [_suggestion(r) for r in db.execute(query).mappings()]

    def get(self, keys: Sequence[str]) -> dict[str, Suggestion]:
        query = select(SuggestionRow.__table__).where(SuggestionRow.key.in_(list(keys)))
        with self.engine.connect() as db:
            return {r["key"]: _suggestion(r) for r in db.execute(query).mappings()}


def _suggestion(r) -> Suggestion:
    return Suggestion(
        r["key"], r["title"], r["first"], r["last"], r["line"], r["centavos"], r["basis"], r["sources"]
    )


@dataclass(frozen=True)
class EndedLine:
    position: int
    line: str | None  # None for the month itself
    planned: int | None
    spent: int
    rows: int
    typed: int
    late: int
    note_id: str | None
    links: dict[str, tuple[str, ...]]  # by kind: logged, corrected, suggested


@dataclass(frozen=True)
class Ended:
    """A month as it was settled: its verdict, pay, what went on no line, its rows, and each line with its links."""

    month: date
    verdict: str
    pay: int | None
    no_line: int
    rows: int
    typed: int
    late: int
    counted_job: str | None
    counted_at: datetime
    job_id: str | None
    settled_at: datetime
    lines: tuple[EndedLine, ...]  # the plan's lines in order, then the month itself


class Outcomes:
    """Each month as it was settled, once, with the decisions that led to it by ID, and what settling one reads."""

    def __init__(self, engine: Engine):
        self.engine = engine

    def settled(self) -> list[date]:
        with self.engine.connect() as db:
            return list(db.execute(select(MonthEndRow.month).order_by(MonthEndRow.month)).scalars())

    def counted(self) -> list[date]:
        """The months a run counted from inside them, for her site (`month_standing`)."""
        with self.engine.connect() as db:
            return list(db.execute(select(MonthStandingRow.month).order_by(MonthStandingRow.month)).scalars())

    def planned(self, month: date) -> outcomes.Planned | None:
        """The month's plan as the last run in it kept it."""
        kept = Standings(self.engine).get(month)
        if kept is None:
            return None
        return outcomes.Planned(kept.month, tuple((x.name, x.budget) for x in kept.lines), kept.pay,
                                kept.verdict == "unsure", kept.counted_at, kept.job_id)  # fmt: skip

    def expenses(self, receipts: Sequence[str]) -> dict[str, outcomes.Logged]:
        """Her expenses still logged, by the receipt each came from."""
        query = select(ExpenseRow.source_id, ExpenseRow.id, ExpenseRow.logged_at).where(
            ExpenseRow.source == "receipt",
            ExpenseRow.state == "logged",
            ExpenseRow.source_id.in_(list(set(receipts))),
        )
        with self.engine.connect() as db:
            return {r[0]: outcomes.Logged(r[1], r[2]) for r in db.execute(query)}

    def corrections(
        self, expense_ids: Sequence[str], since: datetime, until: datetime
    ) -> list[outcomes.Correction]:
        """The owner's changes to these expenses, whenever seen, and to budget lines seen from `since` to `until`."""
        rows = and_(CorrectionRow.about == "expense", CorrectionRow.expense_id.in_(list(set(expense_ids))))
        lines = and_(
            CorrectionRow.about == "plan_line", CorrectionRow.seen_at >= since, CorrectionRow.seen_at <= until
        )
        query = (
            select(CorrectionRow.__table__)
            .where(rows | lines)
            .order_by(CorrectionRow.seen_at, CorrectionRow.id)
        )
        with self.engine.connect() as db:
            return [
                outcomes.Correction(
                    r["id"],
                    r["expense_id"],
                    r["subject"] if r["about"] == "plan_line" else None,
                    r["seen_at"],
                )
                for r in db.execute(query).mappings()
            ]

    def settle(
        self, end: outcomes.MonthEnd, note_ids: dict[int, str], now: datetime, job_id: str | None
    ) -> bool:
        """Keeps the month as settled, its lines and their links, all at once. False when it was settled before."""
        if now.tzinfo is None:
            raise ValueError("a time without a time zone")
        whole = end.no_line
        with self.engine.begin() as db:
            if db.execute(select(MonthEndRow.month).where(MonthEndRow.month == end.month)).first():
                return False
            db.execute(insert(MonthEndRow).values(
                month=end.month, verdict=end.verdict, pay=end.pay, no_line=whole.spent,
                rows=sum(x.rows for x in end.lines), typed=sum(x.typed for x in end.lines),
                late=sum(x.late for x in end.lines), lines=len(end.planned_lines), counted_job=end.counted_job,
                counted_at=end.counted_at, job_id=job_id, settled_at=now,
            ))  # fmt: skip
            if end.planned_lines:
                db.execute(insert(MonthEndLineRow), [
                    {"month": end.month, "position": x.position, "line": x.line, "planned": x.planned,
                     "spent": x.spent, "rows": x.rows, "typed": x.typed, "late": x.late,
                     "note_id": note_ids.get(x.position)}
                    for x in end.planned_lines
                ])  # fmt: skip
            links = [
                {"month": end.month, "position": x.position, "kind": kind, "ref": ref}
                for x in end.lines
                for kind, refs in (
                    ("logged", x.logged),
                    ("corrected", x.corrected),
                    ("suggested", x.suggested),
                )
                for ref in refs
            ]
            if links:
                db.execute(insert(MonthEndLinkRow), links)
        return True

    def get(self, month: date) -> Ended | None:
        with self.engine.connect() as db:
            row = (
                db.execute(select(MonthEndRow.__table__).where(MonthEndRow.month == month)).mappings().first()
            )
            if row is None:
                return None
            lines = (
                db.execute(
                    select(MonthEndLineRow.__table__)
                    .where(MonthEndLineRow.month == month)
                    .order_by(MonthEndLineRow.position)
                )
                .mappings()
                .all()
            )
            links = db.execute(
                select(MonthEndLinkRow.position, MonthEndLinkRow.kind, MonthEndLinkRow.ref)
                .where(MonthEndLinkRow.month == month)
                .order_by(MonthEndLinkRow.position, MonthEndLinkRow.kind, MonthEndLinkRow.ref)
            ).all()  # fmt: skip
        by: dict[int, dict[str, list[str]]] = {}
        for position, kind, ref in links:
            by.setdefault(position, {}).setdefault(kind, []).append(ref)

        def linked(position: int) -> dict[str, tuple[str, ...]]:
            return {k: tuple(by.get(position, {}).get(k, ())) for k in ("logged", "corrected", "suggested")}

        out = [EndedLine(x["position"], x["line"], x["planned"], x["spent"], x["rows"], x["typed"], x["late"],
                         x["note_id"], linked(x["position"])) for x in lines]  # fmt: skip
        rest = (row["rows"] - sum(x.rows for x in out), row["typed"] - sum(x.typed for x in out),
                row["late"] - sum(x.late for x in out))  # fmt: skip
        out.append(EndedLine(0, None, None, row["no_line"], *rest, None, linked(0)))
        return Ended(row["month"], row["verdict"], row["pay"], row["no_line"], row["rows"], row["typed"], row["late"],
                     row["counted_job"], row["counted_at"], row["job_id"], row["settled_at"], tuple(out))  # fmt: skip

    def led_to(self, ref: str) -> list[tuple[date, int, str]]:
        """Each month end a decision led to: the month, the line's position (0 for the month itself) and the kind."""
        query = select(MonthEndLinkRow.month, MonthEndLinkRow.position, MonthEndLinkRow.kind).where(
            MonthEndLinkRow.ref == ref
        )
        with self.engine.connect() as db:
            return [tuple(r) for r in db.execute(query.order_by(MonthEndLinkRow.month))]


# Her weekly self-review (build plan, Phase 7, task 4; domain/review.py, services/review.py)


@dataclass(frozen=True)
class KeptIssue:
    """An issue as owner.db keeps it, with its links."""

    id: str
    week: date
    kind: str
    key: str
    shop: str | None
    line: str | None
    was: str | None
    times: int
    runs: int
    again: int
    links_cut: int
    first_at: datetime
    last_at: datetime
    fix: str
    fingerprint: str
    state: str
    answered_at: datetime | None
    job_id: str | None
    links: tuple[tuple[str, str], ...]

    @property
    def fingerprint_now(self) -> str:
        """The fingerprint of what owner.db holds now: the one kept, unless a row was changed since."""
        return review.fingerprint(self.id, self.kind, self.key, self.shop, self.line, self.times, self.links)


@dataclass(frozen=True)
class Reviewed:
    week: date
    outcome: str
    lines: int
    corrections: int
    issues: int
    issues_cut: int
    answered: int
    job_id: str | None
    reviewed_at: datetime


class NotAnAnswer(ValueError):
    """An answer to an issue that isn't waiting, or whose fingerprint isn't the one kept."""


class Reviews:
    """Each week reviewed, its issues and their links; the owner's answer to each; and the shop rules accepted."""

    def __init__(self, engine: Engine):
        self.engine = engine

    def weeks(self) -> list[date]:
        with self.engine.connect() as db:
            return list(db.execute(select(ReviewRow.week).order_by(ReviewRow.week)).scalars())

    def week(self, week: date) -> Reviewed | None:
        with self.engine.connect() as db:
            row = db.execute(select(ReviewRow.__table__).where(ReviewRow.week == week)).mappings().first()
        return None if row is None else Reviewed(**row)

    def ran_before(self, end: datetime) -> bool:
        """Whether her daily run had run before `end`."""
        query = select(DiaryRow.id).where(DiaryRow.event == "wake_up", DiaryRow.at < end).limit(1)
        with self.engine.connect() as db:
            return db.execute(query).first() is not None

    def lines(self, start: datetime, end: datetime, limit: int) -> list[review.Line]:
        """The trace's lines from `start` to before `end` that a failure can be read from, at most `limit`."""
        query = (
            select(
                DiaryRow.id, DiaryRow.at, DiaryRow.event, DiaryRow.job_id, DiaryRow.counts, DiaryRow.outcome
            )
            .where(
                DiaryRow.at >= start, DiaryRow.at < end, DiaryRow.event.in_(["tool_call", "task", "wake_up"])
            )
            .order_by(DiaryRow.id)
            .limit(limit)
        )
        with self.engine.connect() as db:
            return [review.Line(**r) for r in db.execute(query).mappings()]

    def fixed(self, since: datetime, end: datetime, limit: int) -> list[review.Fixed]:
        """The owner's corrections of a row's line seen from `since` to before `end`, at most `limit`, each with her
        expense and the owner's line as her note of it holds it, merged or not. A correction whose note the owner
        forgot is left out."""
        query = (
            select(CorrectionRow.id, CorrectionRow.expense_id, CorrectionRow.seen_at, ExpenseRow.shop,
                   ExpenseRow.line, ExpenseRow.logged_at)
            .join(ExpenseRow, ExpenseRow.id == CorrectionRow.expense_id)
            .where(CorrectionRow.about == "expense", CorrectionRow.what.in_(["line", "line_and_amount"]),
                   CorrectionRow.seen_at >= since, CorrectionRow.seen_at < end)
            .order_by(CorrectionRow.seen_at, CorrectionRow.id)
            .limit(limit)
        )  # fmt: skip
        with self.engine.connect() as db:
            rows = db.execute(query).mappings().all()
        ids = {r["id"]: notes.note_id("owner", "shop_line", "correction", r["expense_id"]) for r in rows}
        kept = Notes(self.engine).get(list(ids.values()))
        with self.engine.connect() as db:
            states = dict(
                db.execute(select(NoteRow.id, NoteRow.state).where(NoteRow.id.in_(list(ids.values())))).all()
            )
        out = []
        for r in rows:
            note = kept.get(ids[r["id"]])
            if note is None or states.get(note.id) == "forgotten":
                continue
            out.append(
                review.Fixed(r["id"], r["expense_id"], r["shop"], r["line"], note.fields.line, r["logged_at"],
                             r["seen_at"])
            )  # fmt: skip
        return out

    def answered(self, since: datetime) -> dict[tuple[str, str, str], datetime]:
        """(kind, key, line in small letters) of each issue answered from `since` on, with its latest answer."""
        query = select(
            ReviewIssueRow.kind, ReviewIssueRow.key, ReviewIssueRow.line, ReviewIssueRow.answered_at
        ).where(ReviewIssueRow.answered_at >= since)
        out: dict[tuple[str, str, str], datetime] = {}
        with self.engine.connect() as db:
            for kind, key, line, at in db.execute(query):
                k = (kind, key, (line or "").casefold())
                out[k] = max(at, out.get(k, at))
        return out

    def keep(
        self, week: date, outcome: str, lines: int, corrections: int, issues: Sequence[review.Issue], cut: int,
        answered: int, job_id: str | None, now: datetime,
    ) -> list[str] | None:  # fmt: skip
        """Keeps a week reviewed with its issues, all at once. Gives the issues' IDs, or None if the week was kept."""
        with self.engine.begin() as db:
            if db.execute(select(ReviewRow.week).where(ReviewRow.week == week)).first():
                return None
            db.execute(
                insert(ReviewRow).values(week=week, outcome=outcome, lines=lines, corrections=corrections,
                                         issues=len(issues), issues_cut=cut, answered=answered, job_id=job_id,
                                         reviewed_at=now)
            )  # fmt: skip
            ids = []
            for i in issues:
                issue_id = i.id(week)
                db.execute(
                    insert(ReviewIssueRow).values(
                        id=issue_id, week=week, kind=i.kind, key=i.key, shop=i.shop, line=i.line, was=i.was,
                        times=i.times, runs=i.runs, again=i.again, links_cut=i.cut, first_at=i.first_at,
                        last_at=i.last_at, fix=i.fix,
                        fingerprint=review.fingerprint(issue_id, i.kind, i.key, i.shop, i.line, i.times, i.links),
                        state="waiting", answered_at=None, job_id=job_id,
                    )
                )  # fmt: skip
                if i.links:
                    db.execute(
                        insert(ReviewLinkRow),
                        [{"issue_id": issue_id, "kind": k, "ref": ref} for k, ref in i.links],
                    )
                ids.append(issue_id)
        return ids

    def issues(self, week: date | None = None, ids: Sequence[str] | None = None) -> list[KeptIssue]:
        query = select(ReviewIssueRow.__table__)
        if week is not None:
            query = query.where(ReviewIssueRow.week == week)
        if ids is not None:
            query = query.where(ReviewIssueRow.id.in_(list(ids)))
        with self.engine.connect() as db:
            rows = db.execute(query).mappings().all()
            found = [r["id"] for r in rows]
            links: dict[str, list[tuple[str, str]]] = {}
            for issue_id, kind, ref in db.execute(
                select(ReviewLinkRow.issue_id, ReviewLinkRow.kind, ReviewLinkRow.ref)
                .where(ReviewLinkRow.issue_id.in_(found))
                .order_by(ReviewLinkRow.issue_id, ReviewLinkRow.kind, ReviewLinkRow.ref)
            ):
                links.setdefault(issue_id, []).append((kind, ref))
        out = [KeptIssue(**r, links=tuple(links.get(r["id"], ()))) for r in rows]
        out.sort(key=lambda i: (i.week, review.KINDS.index(i.kind) != 0, -i.times, i.kind, i.key, i.id))
        return out

    def answer(self, issue_id: str, yes: bool, now: datetime, fingerprint: str | None = None) -> KeptIssue:
        """The owner's answer to a waiting issue. A yes must give the fingerprint kept, and what owner.db holds must
        still give it, or nothing changes. A yes to a shop's issue keeps its rule, in place of any for that shop."""
        with self.engine.begin() as db:
            (issue,) = self.issues(ids=[issue_id]) or (None,)
            if issue is None or issue.state != "waiting":
                raise NotAnAnswer("no issue waiting with that ID")
            if yes and (fingerprint != issue.fingerprint or issue.fingerprint_now != issue.fingerprint):
                raise NotAnAnswer("that isn't the issue as it was shown: nothing was changed")
            done = db.execute(
                update(ReviewIssueRow)
                .where(ReviewIssueRow.id == issue_id, ReviewIssueRow.state == "waiting")
                .values(state="accepted" if yes else "declined", answered_at=now)
            )
            if done.rowcount != 1:
                raise NotAnAnswer("no issue waiting with that ID")
            if yes and issue.fix == "shop_rule":
                db.execute(delete(ShopRuleRow).where(ShopRuleRow.key == issue.key))
                db.execute(
                    insert(ShopRuleRow).values(key=issue.key, shop=issue.shop, line=issue.line, issue_id=issue_id,
                                               made_at=now)
                )  # fmt: skip
        return self.issues(ids=[issue_id])[0]

    def undo(self, issue_id: str, now: datetime) -> bool:
        """Takes back the rule an accepted shop's issue made, if it is still the one for that shop: one a later yes
        replaced is that yes's to take back."""
        with self.engine.begin() as db:
            if not db.execute(select(ShopRuleRow.key).where(ShopRuleRow.issue_id == issue_id)).first():
                return False
            done = db.execute(
                update(ReviewIssueRow)
                .where(ReviewIssueRow.id == issue_id, ReviewIssueRow.state == "accepted",
                       ReviewIssueRow.fix == "shop_rule")
                .values(state="undone", answered_at=now)
            )  # fmt: skip
            if done.rowcount != 1:
                return False
            db.execute(delete(ShopRuleRow).where(ShopRuleRow.issue_id == issue_id))
        return True

    def rules(self) -> dict[str, str]:
        """Each shop rule accepted: the shop squashed, and its line."""
        with self.engine.connect() as db:
            return dict(db.execute(select(ShopRuleRow.key, ShopRuleRow.line)).all())


# What she may do (build plan, Phase 8, task 3; docs/architecture.md, The proposal, and Approve, apply, undo)

APPLIES = ("approved", "stopped")  # a proposal whose cells the worker may still write
_APPROVAL = re.compile(r"ap_[0-9a-f]{20}")


@dataclass(frozen=True)
class Proposed:
    id: str
    made_at: datetime
    kind: str
    body: str
    fingerprint: str
    cells: int
    state: str
    job_id: str | None
    decided_at: datetime | None

    @property
    def proposal(self) -> proposal.Proposal:
        return proposal.from_json(self.body)


@dataclass(frozen=True)
class Approval:
    id: str
    proposal_id: str
    fingerprint: str
    approved_at: datetime
    used_at: datetime | None
    outcome: str | None


@dataclass(frozen=True)
class CellChange:
    approval_id: str
    position: int
    proposal_id: str
    tab: str
    cell: str
    line: str
    before: str
    was: object
    after: str
    state: str
    kept: int
    planned_at: datetime
    sent_at: datetime | None
    done_at: datetime | None
    undone_at: datetime | None


@dataclass(frozen=True)
class Job:
    id: str
    kind: str
    about: str
    asked_at: datetime
    started_at: datetime | None
    ended_at: datetime | None
    state: str
    outcome: str | None
    total: int
    done: int
    kept: int


class Approvals:
    """Proposals, the owner's yes on each, the cells a yes writes, and the jobs her site asks the worker for. A yes is
    for one fingerprint, given once, and starts a job in the same step; the worker takes the yes in the statement
    that marks it used, so it works once and only within APPROVAL_LASTS."""

    def __init__(self, engine: Engine):
        self.engine = engine

    # Proposals

    def propose(self, p: proposal.Proposal, job_id: str | None, now: datetime) -> Proposed:
        """Keeps a proposal waiting for the owner's yes, in place of any that waited: one waits at a time, so two can
        never be approved for one cell."""
        proposal.shaped(p)
        body = p.as_json()
        with self.engine.begin() as db:
            db.execute(
                update(ProposalRow)
                .where(ProposalRow.state == "waiting")
                .values(state="replaced", decided_at=now)
            )
            db.execute(
                insert(ProposalRow).values(
                    id=p.proposal_id, made_at=now, kind=p.kind, body=body, fingerprint=p.fingerprint(),
                    cells=len(p.items), state="waiting", job_id=job_id, decided_at=None,
                )
            )  # fmt: skip
        return self.get(p.proposal_id)

    def get(self, proposal_id: str) -> Proposed | None:
        with self.engine.connect() as db:
            row = (
                db.execute(select(ProposalRow.__table__).where(ProposalRow.id == proposal_id))
                .mappings()
                .first()
            )
        return None if row is None else Proposed(**row)

    def waiting(self) -> list[Proposed]:
        query = (
            select(ProposalRow.__table__).where(ProposalRow.state == "waiting").order_by(ProposalRow.made_at)
        )
        with self.engine.connect() as db:
            return [Proposed(**r) for r in db.execute(query).mappings()]

    def decided(self, limit: int) -> list[Proposed]:
        """The latest proposals the owner answered, newest first: approved, applied, stopped, undone or declined."""
        query = (
            select(ProposalRow.__table__)
            .where(ProposalRow.state.not_in(["waiting", "replaced"]))
            .order_by(ProposalRow.decided_at.desc(), ProposalRow.made_at.desc())
            .limit(limit)
        )
        with self.engine.connect() as db:
            return [Proposed(**r) for r in db.execute(query).mappings()]

    def approve(self, proposal_id: str, fingerprint: str, now: datetime) -> str | None:
        """The owner's yes on this proposal as they saw it: only while it waits and only for its fingerprint, with
        the job that applies it, in one step. None for anything else, and nothing changes."""
        approval_id, job_id = f"ap_{uuid.uuid4().hex[:20]}", f"jb_{uuid.uuid4().hex[:20]}"
        with self.engine.begin() as db:
            moved = db.execute(
                update(ProposalRow)
                .where(ProposalRow.id == proposal_id, ProposalRow.state == "waiting",
                       ProposalRow.fingerprint == fingerprint)
                .values(state="approved", decided_at=now)
            ).rowcount  # fmt: skip
            if moved != 1:
                db.execute(
                    insert(DiaryRow).values(**_answer_refused(db, "approval", proposal_id, fingerprint, now))
                )
                return None
            db.execute(
                insert(ApprovalRow).values(
                    id=approval_id, proposal_id=proposal_id, fingerprint=fingerprint, approved_at=now, used_at=None,
                    outcome=None,
                )
            )  # fmt: skip
            db.execute(insert(JobRow).values(**_new_job(job_id, "apply", approval_id, now)))
            cells = db.execute(select(ProposalRow.cells).where(ProposalRow.id == proposal_id)).scalar_one()
            db.execute(
                insert(DiaryRow).values(
                    **_owner_line(now, "approval", {"cells": cells}, [proposal_id, approval_id, fingerprint],
                                  job_id=job_id)
                )
            )  # fmt: skip
        return approval_id

    def decline(self, proposal_id: str, fingerprint: str, now: datetime) -> bool:
        """The owner's not now, with its diary line, in one step: only while it waits and only for its fingerprint."""
        with self.engine.begin() as db:
            moved = db.execute(
                update(ProposalRow)
                .where(ProposalRow.id == proposal_id, ProposalRow.state == "waiting",
                       ProposalRow.fingerprint == fingerprint)
                .values(state="declined", decided_at=now)
            ).rowcount  # fmt: skip
            if moved != 1:
                db.execute(
                    insert(DiaryRow).values(**_answer_refused(db, "decline", proposal_id, fingerprint, now))
                )
                return False
            cells = db.execute(select(ProposalRow.cells).where(ProposalRow.id == proposal_id)).scalar_one()
            db.execute(
                insert(DiaryRow).values(**_owner_line(now, "decline", {"cells": cells}, [proposal_id]))
            )
        return True

    def move(self, proposal_id: str, before: Sequence[str], state: str, now: datetime) -> bool:
        with self.engine.begin() as db:
            return db.execute(
                update(ProposalRow)
                .where(ProposalRow.id == proposal_id, ProposalRow.state.in_(list(before)))
                .values(state=state, decided_at=now)
            ).rowcount == 1  # fmt: skip

    # Approvals

    def approval(self, approval_id: str) -> Approval | None:
        with self.engine.connect() as db:
            row = (
                db.execute(select(ApprovalRow.__table__).where(ApprovalRow.id == approval_id))
                .mappings()
                .first()
            )
        return None if row is None else Approval(**row)

    def approval_of(self, proposal_id: str) -> Approval | None:
        """Its latest yes."""
        query = (
            select(ApprovalRow.__table__)
            .where(ApprovalRow.proposal_id == proposal_id)
            .order_by(ApprovalRow.approved_at.desc(), literal_column("approvals.rowid").desc())
        )
        with self.engine.connect() as db:
            row = db.execute(query).mappings().first()
        return None if row is None else Approval(**row)

    def take(self, approval_id: str, fingerprint: str, now: datetime) -> bool:
        """True once for a yes on this fingerprint given less than a day ago; False for anything else, and after."""
        with self.engine.begin() as db:
            return db.execute(
                update(ApprovalRow)
                .where(
                    ApprovalRow.id == approval_id, ApprovalRow.fingerprint == fingerprint,
                    ApprovalRow.used_at.is_(None), ApprovalRow.outcome.is_(None),
                    ApprovalRow.approved_at > now - proposal.APPROVAL_LASTS, ApprovalRow.approved_at <= now,
                )
                .values(used_at=now)
            ).rowcount == 1  # fmt: skip

    def ended(self, approval_id: str, outcome: str) -> None:
        """How a yes ended. One refused before it was used ends it too, so it can't be used later."""
        with self.engine.begin() as db:
            db.execute(update(ApprovalRow).where(ApprovalRow.id == approval_id).values(outcome=outcome))

    # The cells a yes writes

    def plan(self, approval_id: str, proposal_id: str, items: Sequence[tuple[str, str, str, str, object, str]],
             now: datetime) -> list[CellChange]:  # fmt: skip
        """Saves each cell before it is touched: (tab, cell, line, its text as shown, its value as typed, the amount
        to write). Once only for a yes."""
        with self.engine.begin() as db:
            for n, (tab, cell, line, before, was, after) in enumerate(items, 1):
                db.execute(
                    insert(ChangeRow).values(
                        approval_id=approval_id, position=n, proposal_id=proposal_id, tab=tab, cell=cell, line=line,
                        before=before, was=was, after=after, state="planned", kept=0, planned_at=now,
                    )
                )  # fmt: skip
        return self.changes(approval_id)

    def changes(self, approval_id: str) -> list[CellChange]:
        query = (
            select(ChangeRow.__table__)
            .where(ChangeRow.approval_id == approval_id)
            .order_by(ChangeRow.position)
        )
        with self.engine.connect() as db:
            return [CellChange(**r) for r in db.execute(query).mappings()]

    def cell(self, approval_id: str, position: int, before: Sequence[str], **values) -> None:
        with self.engine.begin() as db:
            moved = db.execute(
                update(ChangeRow)
                .where(ChangeRow.approval_id == approval_id, ChangeRow.position == position,
                       ChangeRow.state.in_(list(before)))
                .values(**values)
            ).rowcount  # fmt: skip
        if moved != 1:
            raise ValueError("that cell isn't in a state that can move this way")

    # Jobs

    def ask(self, kind: str, about: str, now: datetime) -> str | None:
        """A job from her site, or None when it can't be asked now: a job for the same thing already waits or runs,
        a change to finish isn't stopped halfway, or a change to undo was never applied."""
        job_id = f"jb_{uuid.uuid4().hex[:20]}"
        with self.engine.begin() as db:
            busy = db.execute(
                select(JobRow.id).where(JobRow.about == about, JobRow.state.in_(["waiting", "running"]))
            ).first()
            if busy is not None:
                return None
            if kind in ("finish", "undo_change"):
                if not _APPROVAL.fullmatch(about):
                    return None
                state = db.execute(
                    select(ProposalRow.state)
                    .join(ApprovalRow, ApprovalRow.proposal_id == ProposalRow.id)
                    .where(ApprovalRow.id == about)
                ).scalar()
                if state not in ({"finish": ("stopped",), "undo_change": ("applied", "stopped")}[kind]):
                    return None
            elif kind == "chat_log":
                # the owner's "Log it" under her reply: a reply holding expenses, within a day, logged at most once
                # (a try that stopped may be asked again; its rows are written once all the same)
                turn = db.execute(
                    select(ChatTurnRow.state, ChatTurnRow.reply, ChatTurnRow.ended_at).where(
                        ChatTurnRow.id == about
                    )
                ).first()
                if turn is None or turn.state != "answered" or not json.loads(turn.reply).get("log"):
                    return None
                if not now - CHAT_LOG_LASTS <= turn.ended_at <= now:
                    return None
                before = db.execute(
                    select(JobRow.state).where(JobRow.kind == "chat_log", JobRow.about == about)
                ).scalars()
                if any(state not in ("stopped", "refused") for state in before):
                    return None
            elif kind == "undo_log":
                # only a write of what the owner told her in the chat, done: a day of receipts is undone by its day
                w = db.execute(
                    select(LogWriteRow.state, LogWriteRow.sources).where(LogWriteRow.id == about)
                ).first()
                if (w is None or w.state != "done" or not w.sources
                        or not all(CHAT_SOURCE.fullmatch(x) for x in w.sources)):  # fmt: skip
                    return None
            elif kind == "undo_edit":
                # only an edit card the worker wrote, whole or partway
                state = db.execute(select(SheetEditRow.state).where(SheetEditRow.id == about)).scalar()
                if state not in ("applied", "stopped"):
                    return None
            elif kind != "undo_day":
                return None
            db.execute(insert(JobRow).values(**_new_job(job_id, kind, about, now)))
        return job_id

    def job(self, job_id: str) -> Job | None:
        with self.engine.connect() as db:
            row = db.execute(select(JobRow.__table__).where(JobRow.id == job_id)).mappings().first()
        return None if row is None else Job(**row)

    def next_job(self) -> Job | None:
        query = select(JobRow.__table__).where(JobRow.state == "waiting").order_by(JobRow.asked_at, JobRow.id)
        with self.engine.connect() as db:
            row = db.execute(query.limit(1)).mappings().first()
        return None if row is None else Job(**row)

    def running(self) -> list[Job]:
        query = select(JobRow.__table__).where(JobRow.state == "running").order_by(JobRow.asked_at)
        with self.engine.connect() as db:
            return [Job(**r) for r in db.execute(query).mappings()]

    def jobs(self, limit: int) -> list[Job]:
        query = select(JobRow.__table__).order_by(JobRow.asked_at.desc(), JobRow.id).limit(limit)
        with self.engine.connect() as db:
            return [Job(**r) for r in db.execute(query).mappings()]

    def latest_about(self, kind: str, about: str) -> Job | None:
        """The latest job of a kind for one thing: how a chat's log, or its undo, is going."""
        query = (
            select(JobRow.__table__)
            .where(JobRow.kind == kind, JobRow.about == about)
            .order_by(JobRow.asked_at.desc(), JobRow.id.desc())
        )
        with self.engine.connect() as db:
            row = db.execute(query.limit(1)).mappings().first()
        return None if row is None else Job(**row)

    def waiting_about(self) -> set[str]:
        """What a job waits or runs for: an approval's ID or a day, so her site shows it as on its way."""
        query = select(JobRow.about).where(JobRow.state.in_(["waiting", "running"]))
        with self.engine.connect() as db:
            return set(db.execute(query).scalars())

    def start(self, job_id: str, now: datetime) -> bool:
        with self.engine.begin() as db:
            return db.execute(
                update(JobRow).where(JobRow.id == job_id, JobRow.state == "waiting").values(state="running",
                                                                                          started_at=now)
            ).rowcount == 1  # fmt: skip

    def again(self, job_id: str) -> None:
        """A job a crash left running goes back to wait, for one that is safe to run twice."""
        with self.engine.begin() as db:
            db.execute(
                update(JobRow).where(JobRow.id == job_id, JobRow.state == "running").values(state="waiting")
            )

    def end(self, job_id: str, state: str, outcome: str, now: datetime, total: int = 0, done: int = 0,
            kept: int = 0) -> None:  # fmt: skip
        with self.engine.begin() as db:
            moved = db.execute(
                update(JobRow)
                .where(JobRow.id == job_id, JobRow.state == "running")
                .values(state=state, outcome=outcome, ended_at=now, total=total, done=done, kept=kept)
            ).rowcount
        if moved != 1:
            raise ValueError("that job isn't running")


def _answer_refused(db, event: str, proposal_id: str, fingerprint: str, now: datetime) -> dict:
    """The diary line of a yes or a not now that was refused, as nothing waited with that fingerprint: `used` for a yes
    on a proposal already answered with it (a yes sent twice), `answered` for such a not now, `changed` for anything
    else (another fingerprint, or a proposal replaced or declined since the page was shown). It names the proposal
    only when owner.db has it."""
    row = db.execute(
        select(ProposalRow.state, ProposalRow.fingerprint).where(ProposalRow.id == proposal_id)
    ).first()
    answered = row is not None and row.fingerprint == fingerprint and row.state not in ("waiting", "replaced")
    why = ("used" if event == "approval" else "answered") if answered else "changed"
    return _owner_line(now, event, {f"why_{why}": 1}, [proposal_id] if row is not None else [], "refused")


def _new_job(job_id: str, kind: str, about: str, now: datetime) -> dict:
    return {"id": job_id, "kind": kind, "about": about, "asked_at": now, "started_at": None, "ended_at": None,
            "state": "waiting", "outcome": None, "total": 0, "done": 0, "kept": 0}  # fmt: skip


# Her limits and the pause (build plan, Phase 8, task 4; services/limits.py)


@dataclass(frozen=True)
class Pause:
    """How the owner's switch stands: paused or not, since when, and turned from where. None `at`: never turned."""

    paused: bool
    at: datetime | None = None
    by: str | None = None


class Pauses:
    """The owner's switch. Each turn is a row and a diary line, written in one step; turning it to where it already
    stands writes nothing."""

    def __init__(self, engine: Engine):
        self.engine = engine

    def now(self) -> Pause:
        query = select(PauseRow.paused, PauseRow.at, PauseRow.by).order_by(PauseRow.id.desc()).limit(1)
        with self.engine.connect() as db:
            row = db.execute(query).first()
        return Pause(False) if row is None else Pause(bool(row.paused), row.at, row.by)

    def turn(self, paused: bool, by: str, at: datetime) -> bool:
        """Pauses her, or sets her working again. False when it already stood so."""
        with self.engine.begin() as db:
            last = db.execute(select(PauseRow.paused).order_by(PauseRow.id.desc()).limit(1)).scalar()
            if bool(last) == paused:
                return False
            db.execute(insert(PauseRow).values(at=at, paused=int(paused), by=by))
            job_id, started_by = current_job()
            line = DiaryLine(at=at, event="pause" if paused else "resume", started_by=started_by, job_id=job_id,
                             counts={f"from_{by}": 1}, outcome="done")  # fmt: skip
            db.execute(insert(DiaryRow).values(**line.model_dump()))
        return True


# The chat (services/chat.py)


@dataclass(frozen=True)
class ChatTurn:
    id: str
    asked_at: datetime
    text: str
    state: str
    started_at: datetime | None
    ended_at: datetime | None
    reply: str | None
    why: str | None
    tries: int
    steps: int
    cost: int

    def shown(self) -> dict | None:
        """Her reply as plain code rendered it, `{"parts": [...], "sources": [...]}`, or None before it is answered."""
        return None if self.reply is None else json.loads(self.reply)


class Chats:
    """The chat's turns. The owner's site asks (`ask`), and only while no other turn is open; the chat's service takes
    the one waiting (`start`), and ends it with her checked reply or our word for why there is none."""

    def __init__(self, engine: Engine):
        self.engine = engine

    def _where(self, db, query) -> list[ChatTurn]:
        return [ChatTurn(**row) for row in db.execute(query).mappings()]

    def get(self, turn_id: str) -> ChatTurn | None:
        with self.engine.connect() as db:
            got = self._where(db, select(ChatTurnRow.__table__).where(ChatTurnRow.id == turn_id))
        return got[0] if got else None

    def open(self) -> ChatTurn | None:
        """The turn waiting or being worked on, if there is one."""
        with self.engine.connect() as db:
            got = self._where(
                db, select(ChatTurnRow.__table__).where(ChatTurnRow.state.in_(("waiting", "working")))
            )
        return got[0] if got else None

    def ask(self, text: str, now: datetime) -> ChatTurn | None:
        """A new turn waiting, or None while another is still open."""
        turn_id = f"ct_{uuid.uuid4().hex[:20]}"
        try:
            with self.engine.begin() as db:
                if self._where(
                    db, select(ChatTurnRow.__table__).where(ChatTurnRow.state.in_(("waiting", "working")))
                ):
                    return None
                db.execute(
                    insert(ChatTurnRow).values(
                        id=turn_id, asked_at=now, text=text, state="waiting", tries=0, steps=0, cost=0
                    )
                )
        except IntegrityError:
            return None
        return self.get(turn_id)

    def start(self, turn_id: str, now: datetime) -> bool:
        with self.engine.begin() as db:
            done = db.execute(
                update(ChatTurnRow)
                .where(ChatTurnRow.id == turn_id, ChatTurnRow.state == "waiting")
                .values(state="working", started_at=now)
            )
        return done.rowcount == 1

    def again(self, turn_id: str) -> None:
        """Back to waiting, once more tried: no fork could be made, so nothing was spent. Its steps go, as it starts
        afresh: the page shows the line of the try it is on."""
        with self.engine.begin() as db:
            back = db.execute(
                update(ChatTurnRow)
                .where(ChatTurnRow.id == turn_id, ChatTurnRow.state == "working")
                .values(state="waiting", started_at=None, tries=ChatTurnRow.tries + 1)
            )
            if back.rowcount == 1:
                db.execute(delete(ChatStepRow).where(ChatStepRow.turn_id == turn_id))

    def answer(self, turn_id: str, shown: dict, steps: int, cost: int, now: datetime) -> None:
        body = json.dumps(shown, ensure_ascii=False, separators=(",", ":"))
        with self.engine.begin() as db:
            db.execute(
                update(ChatTurnRow)
                .where(ChatTurnRow.id == turn_id, ChatTurnRow.state == "working")
                .values(state="answered", reply=body, ended_at=now, steps=steps, cost=cost)
            )

    def fail(self, turn_id: str, why: str, now: datetime, steps: int = 0, cost: int = 0) -> None:
        with self.engine.begin() as db:
            db.execute(
                update(ChatTurnRow)
                .where(ChatTurnRow.id == turn_id, ChatTurnRow.state.in_(("waiting", "working")))
                .values(state="failed", why=why, ended_at=now, steps=steps, cost=cost)
            )

    def next_waiting(self) -> ChatTurn | None:
        with self.engine.connect() as db:
            got = self._where(
                db,
                select(ChatTurnRow.__table__)
                .where(ChatTurnRow.state == "waiting")
                .order_by(ChatTurnRow.asked_at),
            )
        return got[0] if got else None

    def working(self) -> list[ChatTurn]:
        with self.engine.connect() as db:
            return self._where(db, select(ChatTurnRow.__table__).where(ChatTurnRow.state == "working"))

    def step(self, turn_id: str, tool: str, file: str | None, tab: str | None, at: datetime) -> bool:
        """One step she started for a turn still being worked on, numbered in order, at most CHAT_STEPS a turn."""
        with self.engine.begin() as db:
            if not db.execute(
                select(ChatTurnRow.id).where(ChatTurnRow.id == turn_id, ChatTurnRow.state == "working")
            ).first():
                return False
            n = db.execute(select(func.count()).where(ChatStepRow.turn_id == turn_id)).scalar() or 0
            if n >= CHAT_STEPS:
                return False
            db.execute(
                insert(ChatStepRow).values(turn_id=turn_id, n=n + 1, tool=tool, file=file, tab=tab, at=at)
            )
        return True

    def steps(self, turn_id: str) -> list[tuple[str, str | None, str | None]]:
        """A turn's steps, in order: (tool, file, tab)."""
        with self.engine.connect() as db:
            rows = db.execute(
                select(ChatStepRow.tool, ChatStepRow.file, ChatStepRow.tab)
                .where(ChatStepRow.turn_id == turn_id)
                .order_by(ChatStepRow.n)
            ).all()
        return [tuple(r) for r in rows]

    def latest(self, most: int) -> list[ChatTurn]:
        """The last turns, oldest first."""
        with self.engine.connect() as db:
            got = self._where(
                db, select(ChatTurnRow.__table__).order_by(ChatTurnRow.asked_at.desc()).limit(most)
            )
        return got[::-1]


# Her edits to the sheets from the chat (domain/sheet_edit.py, services/sheet_edit.py)

EDIT_ID = re.compile(r"ed_[0-9a-f]{20}")


@dataclass(frozen=True)
class StoredEdit:
    id: str
    made_at: datetime
    turn_id: str
    body: str
    fingerprint: str
    cells: int
    state: str
    outcome: str | None
    decided_at: datetime | None
    approved_at: datetime | None
    used_at: datetime | None

    @property
    def card(self) -> sheet_edit.Card:
        return sheet_edit.from_json(self.body)


@dataclass(frozen=True)
class EditStep:
    edit_id: str
    position: int
    state: str
    saved: dict
    kept: int
    sent_at: datetime
    done_at: datetime | None
    undone_at: datetime | None


class Edits:
    """Edit cards from the chat, the owner's yes or not now on each, and each edit as the worker wrote it. A yes is for
    one fingerprint, given once while the card waits, and starts the worker's job in the same step; the worker takes it
    in the statement that marks it used, so it works once and only within a day (proposal.APPROVAL_LASTS)."""

    def __init__(self, engine: Engine):
        self.engine = engine

    def propose(self, card: sheet_edit.Card, turn_id: str, now: datetime) -> StoredEdit:
        """Keeps a card waiting for the owner's yes, in place of any that waited: one waits at a time."""
        sheet_edit.shaped(card)
        with self.engine.begin() as db:
            db.execute(
                update(SheetEditRow)
                .where(SheetEditRow.state == "waiting")
                .values(state="replaced", decided_at=now)
            )
            db.execute(
                insert(SheetEditRow).values(
                    id=card.card_id, made_at=now, turn_id=turn_id, body=card.as_json(),
                    fingerprint=card.fingerprint(), cells=max(card.cells, 1), state="waiting", outcome=None,
                    decided_at=None, approved_at=None, used_at=None,
                )
            )  # fmt: skip
        return self.get(card.card_id)

    def get(self, edit_id: str) -> StoredEdit | None:
        with self.engine.connect() as db:
            row = (
                db.execute(select(SheetEditRow.__table__).where(SheetEditRow.id == edit_id))
                .mappings()
                .first()
            )
        return None if row is None else StoredEdit(**row)

    def _answer(self, edit_id: str, fingerprint: str, now: datetime, state: str, event: str) -> str | None:
        with self.engine.begin() as db:
            values = {"state": state, "decided_at": now} | (
                {"approved_at": now} if state == "approved" else {}
            )
            moved = db.execute(
                update(SheetEditRow)
                .where(SheetEditRow.id == edit_id, SheetEditRow.state == "waiting",
                       SheetEditRow.fingerprint == fingerprint)
                .values(**values)
            ).rowcount  # fmt: skip
            row = db.execute(
                select(SheetEditRow.state, SheetEditRow.fingerprint, SheetEditRow.cells).where(
                    SheetEditRow.id == edit_id
                )
            ).first()
            if moved != 1:
                answered = row is not None and row.fingerprint == fingerprint and row.state not in ("waiting",
                                                                                                    "replaced")  # fmt: skip
                why = ("used" if event == "approval" else "answered") if answered else "changed"
                db.execute(
                    insert(DiaryRow).values(
                        **_owner_line(
                            now, event, {f"why_{why}": 1}, [edit_id] if row is not None else [], "refused"
                        )
                    )
                )
                return None
            job_id = None
            if state == "approved":
                job_id = f"jb_{uuid.uuid4().hex[:20]}"
                db.execute(insert(JobRow).values(**_new_job(job_id, "edit", edit_id, now)))
            db.execute(
                insert(DiaryRow).values(
                    **_owner_line(now, event, {"cells": row.cells}, [edit_id, fingerprint], job_id=job_id)
                )
            )
            return job_id or edit_id

    def approve(self, edit_id: str, fingerprint: str, now: datetime) -> str | None:
        """The owner's yes on this card as they saw it, with the worker's job that writes it, in one step: only while it
        waits and only for its fingerprint. The job's ID, or None, and nothing changes."""
        return self._answer(edit_id, fingerprint, now, "approved", "approval")

    def decline(self, edit_id: str, fingerprint: str, now: datetime) -> bool:
        return self._answer(edit_id, fingerprint, now, "declined", "decline") is not None

    def take(self, edit_id: str, fingerprint: str, now: datetime) -> bool:
        """True once for a yes on this fingerprint given less than a day ago; False for anything else, and after."""
        with self.engine.begin() as db:
            return db.execute(
                update(SheetEditRow)
                .where(
                    SheetEditRow.id == edit_id, SheetEditRow.fingerprint == fingerprint,
                    SheetEditRow.state == "approved", SheetEditRow.used_at.is_(None),
                    SheetEditRow.approved_at > now - proposal.APPROVAL_LASTS, SheetEditRow.approved_at <= now,
                )
                .values(used_at=now)
            ).rowcount == 1  # fmt: skip

    def move(
        self, edit_id: str, before: Sequence[str], state: str, now: datetime, outcome: str | None = None
    ) -> bool:
        with self.engine.begin() as db:
            return db.execute(
                update(SheetEditRow)
                .where(SheetEditRow.id == edit_id, SheetEditRow.state.in_(list(before)))
                .values(state=state, decided_at=now, outcome=outcome)
            ).rowcount == 1  # fmt: skip

    def sent(self, edit_id: str, position: int, saved: dict, now: datetime) -> None:
        """An edit about to be written, with what it changes saved first. Once only for an edit."""
        with self.engine.begin() as db:
            db.execute(
                insert(EditStepRow).values(
                    edit_id=edit_id, position=position, state="sent", kept=0, sent_at=now, done_at=None,
                    undone_at=None, saved=json.dumps(saved, ensure_ascii=False, separators=(",", ":")),
                )
            )  # fmt: skip

    def step(self, edit_id: str, position: int, before: Sequence[str], state: str, now: datetime,
             saved: dict | None = None, kept: int = 0) -> None:  # fmt: skip
        values: dict = {"state": state, "kept": kept}
        values |= (
            {"done_at": now} if state == "done" else {"undone_at": now} if state in ("undone", "kept") else {}
        )
        if saved is not None:
            values["saved"] = json.dumps(saved, ensure_ascii=False, separators=(",", ":"))
        with self.engine.begin() as db:
            moved = db.execute(
                update(EditStepRow)
                .where(EditStepRow.edit_id == edit_id, EditStepRow.position == position,
                       EditStepRow.state.in_(list(before)))
                .values(**values)
            ).rowcount  # fmt: skip
        if moved != 1:
            raise ValueError("that edit isn't in a state that can move this way")

    def steps(self, edit_id: str) -> list[EditStep]:
        query = (
            select(EditStepRow.__table__).where(EditStepRow.edit_id == edit_id).order_by(EditStepRow.position)
        )
        with self.engine.connect() as db:
            return [
                EditStep(**(dict(r) | {"saved": json.loads(r["saved"])}))
                for r in db.execute(query).mappings()
            ]

    def running(self) -> list[StoredEdit]:
        query = select(SheetEditRow.__table__).where(SheetEditRow.state == "approved",
                                                     SheetEditRow.used_at.is_not(None))  # fmt: skip
        with self.engine.connect() as db:
            return [StoredEdit(**r) for r in db.execute(query).mappings()]
