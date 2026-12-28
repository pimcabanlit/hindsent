"""Her memory as notes: fixed fields, and the one sentence each is shown and searched by (build plan, Phase 5, task 1;
docs/architecture.md, Her memory).

A note is a kind, a subject, the kind's own fields, where it came from, when it was made and last used, and its state.
`notes` in her own database is the source of truth; Pinecone is only the search over it, and holds each note as
`record(n)`: its ID, its sentence and a few fields to filter by. A search gives back IDs, and the notes themselves are
read from that database, so what she uses is always what the owner can read on the memory page. (The rehearsal loads
this module through dreaming, so it never names that database's file.)

Where a note may come from is fixed by its kind (`KINDS`), and no kind comes from an email:

    planner_entry  owner   planner               an entry of the owner's planner: what, on which days, and its price
    shop_line      owner   correction, answer    the owner put a shop's payments on a line, and perhaps said why
    shop_amount    owner   correction            the owner changed the amount she logged for a payment to a shop
    line_amount    owner   correction            the owner changed what a budget line gets a month, added or removed one
    month_end      fleur   outcome               how a month ended on a line, as plain code counted it
    owner_said     owner   chat                  what the owner told her in the chat to remember, in their own words

The owner's notes (`owner`) and her own lessons (`fleur`) are kept apart, in two namespaces of the index. "Things she
finds" are counted outcomes: plain code's counts, never her own words. What the owner told her in the chat is their own
words only, quoted from their message, and kept only on their "Remember it" under her reply (domain/chat.py). `make` is the only way to a note, and it
refuses a source its kind doesn't allow, so a receipt, an email or a sheet cell that isn't the planner can't become one
(safety promise 12). SQLite refuses any other source too (tables.py).

Text in a note was typed by the owner, or by anyone who can edit the planner. It is cut to length, a note that holds
a code, a password or a long number is never made (safety promise 14), and the sentence quotes it as data, so it is
never read as an instruction (S15, S16).
"""

import hashlib
import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError

from . import codes, receipts, sheetmap
from .planner import Event
from .receipts import FULL_NUMBER
from .schedule import entry_key

NAMESPACES = ("owner", "fleur")
SOURCES = ("answer", "chat", "correction", "outcome", "planner")
STATES = ("kept", "merged", "clashing", "forgotten")
SUBJECT_MAX = 80  # characters, as owner.db holds it
VALUE_MAX = 200  # characters of the fields, written as JSON
WHY_MAX = 100  # characters of the owner's own reason
SAID_MAX = 160  # characters of the owner's own words from the chat
NOTES_MAX = 2_000  # kept notes in all (architecture.md, Limits)
TEXT_MAX = 400  # characters of one note's sentence
_SPACE = re.compile(r"\s+")

Namespace = Literal["owner", "fleur"]
Source = Literal["answer", "chat", "correction", "outcome", "planner"]
Short = Annotated[str, StringConstraints(min_length=1, max_length=SUBJECT_MAX)]
Why = Annotated[str, StringConstraints(max_length=WHY_MAX)]
Centavos = Annotated[int, Field(ge=0, le=10**15, strict=True)]


class Fields(BaseModel):
    """A kind's own fields. Stored as JSON with sorted keys and no spaces, at most VALUE_MAX characters."""

    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    def day(self, made: datetime) -> date:
        """The day the note is about, for a search that wants only the past."""
        return made.astimezone(UTC).date()


class PlannerEntry(Fields):
    """Subject: the entry's title, cut to SUBJECT_MAX. Prices are whole pesos as the owner typed them."""

    first: date
    last: date
    low: Centavos | None = None
    high: Centavos | None = None
    guess: bool = False

    def day(self, made: datetime) -> date:
        return self.first


class ShopLine(Fields):
    """Subject: the shop as she logged it. `was` is the line she had put it on, if any."""

    line: Short
    was: Short | None = None
    why: Why = ""


class ShopAmount(Fields):
    """Subject: the shop as she logged it. Amounts in centavos of `currency`."""

    was: Centavos
    now: Centavos
    currency: Annotated[str, StringConstraints(pattern=r"^[A-Z]{3}$")]
    why: Why = ""


class LineAmount(Fields):
    """Subject: the budget line, as the plan names it. Monthly amounts in centavos of pesos, as plain code read them:
    `was` None for a line the owner added, `now` None for one they removed."""

    was: Centavos | None
    now: Centavos | None
    why: Why = ""


class MonthEnd(Fields):
    """Subject: the budget line. Amounts in centavos of pesos, as plain code counted them."""

    month: Annotated[str, StringConstraints(pattern=r"^(19|20)\d\d-(0[1-9]|1[0-2])$")]
    planned: Centavos
    spent: Centavos

    def day(self, made: datetime) -> date:
        year, month = map(int, self.month.split("-"))
        return date(year, month, 1)


class OwnerSaid(Fields):
    """Subject: what it is about, in the owner's words. `said`: their words to remember, quoted from their message."""

    said: Annotated[str, StringConstraints(min_length=1, max_length=SAID_MAX)]


@dataclass(frozen=True)
class Kind:
    name: str
    namespace: Namespace
    sources: tuple[Source, ...]
    fields: type[Fields]


KINDS: Mapping[str, Kind] = {
    k.name: k
    for k in (
        Kind("planner_entry", "owner", ("planner",), PlannerEntry),
        Kind("shop_line", "owner", ("correction", "answer"), ShopLine),
        Kind("shop_amount", "owner", ("correction",), ShopAmount),
        Kind("line_amount", "owner", ("correction",), LineAmount),
        Kind("month_end", "fleur", ("outcome",), MonthEnd),
        Kind("owner_said", "owner", ("chat",), OwnerSaid),
    )
}


class NotANote(ValueError):
    """The words are ours: never the note's text."""


class Held(NotANote):
    """It holds a code, a password or a long number, so it is never made (safety promise 14)."""


@dataclass(frozen=True)
class Note:
    id: str
    namespace: Namespace
    kind: str
    subject: str
    fields: Fields
    source: Source
    source_id: str
    made_at: datetime
    used_at: datetime | None = None
    state: str = "kept"

    @property
    def value(self) -> str:
        return value_of(self.fields)

    @property
    def day(self) -> date:
        return self.fields.day(self.made_at)


@dataclass(frozen=True)
class Record:
    """One note as the index holds it: its sentence, searched by meaning, and its subject, searched by words.
    `metadata` is what a search may filter by: never text."""

    id: str
    namespace: Namespace
    text: str
    subject: str
    metadata: Mapping[str, str | int]

    @property
    def hash(self) -> str:
        body = {
            "id": self.id,
            "namespace": self.namespace,
            "text": self.text,
            "subject": self.subject,
            "metadata": dict(self.metadata),
        }
        return hashlib.sha256(json.dumps(body, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def note_id(namespace: str, kind: str, source: str, source_id: str) -> str:
    """The same source gives the same note, so a note made again is the same note, and a forgotten one stays
    forgotten. Nothing of its text can be read from it."""
    digest = hashlib.sha256(f"{namespace}\0{kind}\0{source}\0{source_id}".encode()).hexdigest()
    return f"n_{digest[:24]}"


def sensitive(text: str) -> bool:
    """A one-time code, a password or PIN, a login typed with what follows it, or a number of 9 digits or more."""
    return sheetmap.secret(text) or codes.is_code("", text) or bool(FULL_NUMBER.search(text))


def shown(text: str) -> str:
    """Typed text as it may go to her task when it isn't a receipt (a planner entry, a row of her tab): each number of
    9 digits or more masked to its last four (`receipts.mask`), and the whole text held back as `[held back]` when it
    still holds a code, a password or a PIN, which no mask can find the end of."""
    masked = receipts.mask(text)
    return sheetmap.HELD if sensitive(masked) else masked


def plain(text: str, most: int) -> str:
    """One line, spaces made single, cut to `most` characters."""
    return _SPACE.sub(" ", text).strip()[:most].strip()


def make(
    kind: str, subject: str, fields: Mapping[str, object], source: str, source_id: str, now: datetime
) -> Note:
    """The one way to a note. Refuses a kind we don't have, a source its kind doesn't allow, fields out of shape and
    text that holds a secret (`Held`)."""
    if kind not in KINDS:
        raise NotANote("a note of a kind we don't have")
    k = KINDS[kind]
    if source not in k.sources:
        raise NotANote(f"a {kind} note can't come from {source if source in SOURCES else 'there'}")
    if now.tzinfo is None:
        raise NotANote("a time without a time zone")
    subject = plain(subject, SUBJECT_MAX)
    if not subject:
        raise NotANote("a note with no subject")
    if not re.fullmatch(r"[A-Za-z0-9_.:!#-]{1,80}", source_id):
        raise NotANote("a note's source isn't one of our IDs")
    try:
        typed = k.fields.model_validate(dict(fields))
    except ValidationError:
        raise NotANote(f"a {kind} note with its fields out of shape") from None
    if any(sensitive(t) for t in (subject, *(v for v in typed.model_dump().values() if isinstance(v, str)))):
        raise Held(f"a {kind} note that holds a code, a password or a long number")
    if len(value_of(typed)) > VALUE_MAX:
        raise NotANote(f"a {kind} note whose fields are too long")
    note = Note(
        note_id(k.namespace, kind, source, source_id),
        k.namespace,
        kind,
        subject,
        typed,
        source,
        source_id,
        now,
    )
    if sensitive(
        text_of(note)
    ):  # a number in the fields, such as an account typed as a price, is in the sentence too
        raise Held(f"a {kind} note that holds a code, a password or a long number")
    return note


def value_of(fields: Fields) -> str:
    return json.dumps(
        fields.model_dump(mode="json"), sort_keys=True, separators=(",", ":"), ensure_ascii=False
    )


def read_value(kind: str, value: str) -> Fields:
    """A stored note's fields, checked again on the way out."""
    if kind not in KINDS:
        raise NotANote("a stored note of a kind we don't have")
    try:
        return KINDS[kind].fields.model_validate_json(value)
    except ValidationError:
        raise NotANote(f"a stored {kind} note with its fields out of shape") from None


# The planner (seed)


def from_planner(event: Event, now: datetime) -> Note:
    """An entry of the owner's planner, keyed by where it sits and what it says. Raises Held or NotANote."""
    fields: dict[str, object] = {"first": event.day, "last": event.last_day}
    if event.price is not None:
        fields |= {
            "low": _centavos(event.price.low),
            "high": _centavos(event.price.high),
            "guess": event.price.guess,
        }
    return make(
        "planner_entry", event.title, fields, "planner", entry_key(event.tab, event.cell, event.title), now
    )


def _centavos(pesos: Decimal) -> int:
    return int((pesos * 100).to_integral_value())


# The sentence each note is searched by and shown as. Text from outside is quoted, never followed.


def quoted(text: str, most: int = SUBJECT_MAX) -> str:
    return '"' + plain(text, most).replace('"', "'") + '"'


def _pesos(centavos: int, currency: str = "PHP") -> str:
    amount = Decimal(centavos) / 100
    shown = f"{amount:,.2f}".removesuffix(".00")
    return f"₱{shown}" if currency == "PHP" else f"{currency} {shown}"


def _day(d: date) -> str:
    return f"{d.day} {d:%B %Y}"


def _why(why: str) -> str:
    return f", and said why: {quoted(why)}" if why else ""


def text_of(note: Note) -> str:
    f, subject = note.fields, quoted(note.subject)
    match f:
        case PlannerEntry():
            when = _day(f.first) if f.last == f.first else f"from {_day(f.first)} to {_day(f.last)}"
            said = f"A planner entry, {subject}, {when}"
            if f.low is not None and f.high is not None:
                about = "about " if f.guess else ""
                cost = _pesos(f.low) if f.low == f.high else f"{_pesos(f.low)} to {_pesos(f.high)}"
                said += f", priced at {about}{cost}"
        case ShopLine():
            said = f"The owner puts payments to {subject} on the line {quoted(f.line)}"
            said += (f", not {quoted(f.was)}" if f.was else "") + _why(f.why)
        case ShopAmount():
            said = (
                f"The owner changed a payment to {subject} that was logged as {_pesos(f.was, f.currency)} "
                f"to {_pesos(f.now, f.currency)}{_why(f.why)}"
            )
        case LineAmount():
            if f.was is None and f.now is not None:
                said = f"The owner added the budget line {subject}, with {_pesos(f.now)} a month"
            elif f.now is None and f.was is not None:
                said = f"The owner removed the budget line {subject}, which had {_pesos(f.was)} a month"
            elif f.was is not None and f.now is not None:
                said = f"The owner changed the budget line {subject} from {_pesos(f.was)} a month to {_pesos(f.now)}"
            else:
                raise NotANote("a line_amount note with no amount")
            said += _why(f.why)
        case MonthEnd():
            year, month = map(int, f.month.split("-"))
            said = (
                f"In {date(year, month, 1):%B %Y} the line {subject} had {_pesos(f.planned)} planned "
                f"and {_pesos(f.spent)} spent"
            )
        case OwnerSaid():
            said = f"About {subject}, the owner told me in our chat: {quoted(f.said, SAID_MAX)}"
        case _:
            raise NotANote("a note of a kind we don't have")
    return (said + ".")[:TEXT_MAX]


def record(note: Note) -> Record:
    """The note as the index holds it: its sentence, its subject, and its kind, source and day to filter by. The last
    check before Pinecone: `make` never makes a note that holds a secret, so this refuses one that got into her
    database some other way (`Held`), and the sync stops before sending anything of it."""
    text, subject = text_of(note), plain(note.subject, SUBJECT_MAX)
    if sensitive(text) or sensitive(subject):
        raise Held(f"a {note.kind} note that holds a code, a password or a long number, kept from the index")
    return Record(
        note.id,
        note.namespace,
        text,
        subject,
        {"kind": note.kind, "source": note.source, "day": day_number(note.day)},
    )


def day_number(d: date) -> int:
    """A day as the index's `day` field holds it."""
    return d.year * 10_000 + d.month * 100 + d.day
