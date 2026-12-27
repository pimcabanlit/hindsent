"""The only code that reads or writes owner.db. The other tables get their classes with the tasks that first use them.

A diary line is names, counts and IDs. It is checked here, before SQLite's own rules see it: a name is small letters
and _, a count a whole number of 0 or more, and an ID letters, digits and _.:!#- with no space and no @, so no sentence
or address fits (docs/safety.md, promise 23). A pattern can't tell an ID from a number shaped like one, so callers pass
only IDs from our own records and Gmail's, never a value read from an email.

A line is made by calling DiaryLine(...), whose refusal names only the fields it refused: never their values, never a
key of `counts`, never an unknown field's name, and with no error chained to it that could.
"""

import re
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime
from typing import Annotated

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints, ValidationError
from sqlalchemy import Engine, func, insert, literal_column, select, update

from .tables import CheckinRow, DiaryRow, ExpenseRow, LogWriteRow, SheetCopyRow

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
    counts: dict[Name, Count] = Field(default_factory=dict, max_length=30)
    ids: list[Id] = Field(default_factory=list, max_length=100)
    tokens_in: Count = 0
    tokens_out: Count = 0
    cost: Count = 0  # in millionths of a dollar
    outcome: Name  # done, nothing_to_do, refused, couldnt_finish


class Diary:
    def __init__(self, engine: Engine):
        self.engine = engine

    def write(self, line: DiaryLine) -> int:
        with self.engine.begin() as db:
            return db.execute(insert(DiaryRow).values(**line.model_dump())).inserted_primary_key[0]

    def recent(self, limit: int) -> list[DiaryLine]:
        """The newest lines first."""
        query = select(DiaryRow.__table__).order_by(DiaryRow.at.desc(), DiaryRow.id.desc()).limit(limit)
        with self.engine.connect() as db:
            rows = db.execute(query).mappings().all()
        return [DiaryLine(**{k: v for k, v in row.items() if k != "id"}) for row in rows]


# Her log (docs/architecture.md, The daily run, and Approve, apply, undo)

OPEN = ("planned", "sent")  # a write that a crash may have left halfway
_SOURCE = re.compile(r"[A-Za-z0-9_.:!#-]{1,80}")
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
                        pesos=e.pesos, shop=e.shop, line=e.line, source="receipt", source_id=e.source_id,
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
                    .where(ExpenseRow.source == "receipt", ExpenseRow.source_id.in_(list(sources)))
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

    def handled(self) -> set[str]:
        """Every receipt she logged, undone or not, and every one in a write that may have reached the sheet: none
        is written again. Only a write that left nothing frees its receipts."""
        with self.engine.connect() as db:
            logged = set(
                db.execute(select(ExpenseRow.source_id).where(ExpenseRow.source == "receipt")).scalars()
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


def _hash(text: str) -> str:
    if len(text) != 64 or text.strip("0123456789abcdef"):
        raise ValueError("a row's hash is 64 hex characters")
    return text


def _write(row) -> LogWrite:
    return LogWrite(
        row["id"], row["place"], row["first_row"], row["rows"], tuple(row["hashes"][i : i + 64] for i in range(0, len(row["hashes"]), 64)), tuple(row["sources"]),
        row["state"], row["kept"], row["planned_at"], row["sent_at"],
    )  # fmt: skip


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


NUDGE = "nudge"  # as domain/checkins.NUDGE


class Quiet:
    """What the quiet-days count reads from `checkins`, and her nudge. The follow-ups' Checkins class is written at
    the same time; whichever merges second folds these into it."""

    def __init__(self, engine: Engine):
        self.engine = engine

    def last_answer(self) -> datetime | None:
        """When the owner last answered any of her questions, a nudge included."""
        query = select(func.max(CheckinRow.answered_at)).where(CheckinRow.state == "answered")
        with self.engine.connect() as db:
            return db.execute(query).scalar()

    def last_nudge(self) -> datetime | None:
        """When her last nudge was booked, whether it is waiting, answered or dropped."""
        with self.engine.connect() as db:
            return db.execute(select(func.max(CheckinRow.ask_at)).where(CheckinRow.kind == NUDGE)).scalar()

    def waiting(self) -> int:
        """Her other questions still waiting for the owner."""
        query = (
            select(func.count())
            .select_from(CheckinRow)
            .where(CheckinRow.state == "waiting", CheckinRow.kind != NUDGE)
        )
        with self.engine.connect() as db:
            return db.execute(query).scalar()

    def waiting_nudge(self, db=None) -> bool:
        if db is None:
            with self.engine.connect() as connection:
                return self.waiting_nudge(connection)
        query = (
            select(func.count())
            .select_from(CheckinRow)
            .where(CheckinRow.kind == NUDGE, CheckinRow.state == "waiting")
        )
        return bool(db.execute(query).scalar())

    def add_nudge(self, now: datetime) -> str:
        """One waiting nudge, to ask now. Refused while another nudge waits."""
        checkin_id = f"c_{uuid.uuid4().hex[:20]}"
        with self.engine.begin() as db:
            if self.waiting_nudge(db):
                raise ValueError("a nudge is already waiting")
            db.execute(
                insert(CheckinRow).values(
                    id=checkin_id, kind=NUDGE, about="none", about_id=None, ask_at=now, state="waiting",
                    answered_at=None, became=None, became_id=None,
                )
            )  # fmt: skip
        return checkin_id

    def drop_nudges(self, before: datetime) -> list[str]:
        """Drops each nudge still waiting that was booked before `before`, when the owner was active again."""
        where = (CheckinRow.kind == NUDGE, CheckinRow.state == "waiting", CheckinRow.ask_at < before)
        with self.engine.begin() as db:
            ids = list(db.execute(select(CheckinRow.id).where(*where)).scalars())
            if ids:
                db.execute(update(CheckinRow).where(CheckinRow.id.in_(ids)).values(state="dropped"))
            return ids
