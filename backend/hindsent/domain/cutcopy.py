"""Makes a cut copy: the mailbox as it stood on a past date (docs/history-test.md, The cut copy).

The copy is byte for byte the same whether or not any later mail exists. That is how a test proves that the agent
can't see the future. `Cut.originals` ties the copy back to the mailbox, and stays on the main Sprite.
"""

import hashlib
import hmac
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Literal

from pydantic import AwareDatetime, Field

from .codes import is_code
from .mailbox import Attachment, Category, Message, Person, Strict
from .threads import threads

HOME = timezone(timedelta(hours=8))  # Manila. It has no summer time
TEXT_MAX = 20_000
SHORT_MAX = 500  # a subject, a name, an address
PEOPLE_MAX = FILES_MAX = 50


class CutMessage(Strict):
    """Everything a rehearsal may know about one message. A field is added here only if arrival fixed it."""

    id: str
    thread: int = Field(ge=1)
    direction: Literal["received", "sent"]
    received_at: AwareDatetime
    sender: Person = Field(alias="from")
    to: tuple[Person, ...]
    subject: str
    text: str
    category: Category | Literal[""]
    is_bulk: bool
    attachments: tuple[Attachment, ...]


class Copy(Strict):
    """What is sent to a rehearsal Sprite, and all that is sent."""

    cutoff: AwareDatetime
    messages: tuple[CutMessage, ...]

    def data(self) -> bytes:
        return self.model_dump_json(by_alias=True).encode()

    def sha256(self) -> str:
        return hashlib.sha256(self.data()).hexdigest()


@dataclass(frozen=True)
class Cut:
    copy: Copy
    originals: dict[str, str]  # an ID in the copy to the mailbox's own
    codes: tuple[str, ...]  # the mailbox's own IDs of received codes and resets, for the owner to handle


def is_bulk(headers: dict[str, str]) -> bool:
    """Whether its own headers mark it as list, bulk or automatic mail."""
    return (
        "list_unsubscribe" in headers
        or headers.get("precedence", "").strip().lower() in ("bulk", "list", "junk")
        or headers.get("auto_submitted", "no").strip().lower() != "no"
    )


def cut(messages: Iterable[Message], cutoff: datetime, key: bytes) -> Cut:
    """`key` is a secret of the main Sprite. The same key gives the same copy, and without it no ID can be traced."""
    if cutoff.tzinfo is None:
        raise ValueError("a cutoff without a time zone")
    if len(key) < 32:
        raise ValueError("the key is too short")
    # Nothing below this line sees a later message.
    before = [m for m in messages if m.received_at < cutoff]
    if len({m.id for m in before}) != len(before):
        raise ValueError("two messages share an ID")
    codes = {m.id for m in before if is_code(m.subject, m.text)}
    kept = [m for m in before if m.id not in codes]
    thread = threads(kept)
    rows = [(_one(m, thread[m.id], cutoff, key), m.id) for m in kept]
    rows.sort(key=lambda row: (row[0].received_at, row[0].id))
    return Cut(
        copy=Copy(cutoff=cutoff.astimezone(HOME), messages=tuple(row for row, _ in rows)),
        originals={row.id: original for row, original in rows},
        codes=tuple(sorted(m.id for m in before if m.id in codes and m.direction == "received")),
    )


def _one(message: Message, thread: int, cutoff: datetime, key: bytes) -> CutMessage:
    name = f"{cutoff.astimezone(HOME).isoformat()}\n{message.id}".encode()
    return CutMessage(
        id="m_" + hmac.new(key, name, hashlib.sha256).hexdigest()[:16],
        thread=thread,
        direction=message.direction,
        received_at=message.received_at.astimezone(HOME),
        sender=_short(message.sender),
        to=tuple(_short(p) for p in message.to[:PEOPLE_MAX]),
        subject=message.subject[:SHORT_MAX],
        text=message.text[:TEXT_MAX],
        category=message.category,
        is_bulk=is_bulk(message.headers),
        attachments=tuple(
            Attachment(name=a.name[:SHORT_MAX], type=a.type[:SHORT_MAX])
            for a in message.attachments[:FILES_MAX]
        ),
    )


def _short(person: Person) -> Person:
    return Person(name=person.name[:SHORT_MAX], address=person.address[:SHORT_MAX])
