"""The only code that reads or writes the practice mailboxes."""

from collections.abc import Sequence

from pydantic import BaseModel
from sqlalchemy import Engine, delete, func, insert, select

from hindsent.domain.mailbox import Message, MessageLine, Person

from .tables import MailboxRow, MessageRow

PREVIEW = 140


class Mailbox(BaseModel):
    id: str
    owner: str
    sha256: str
    messages: int


class PracticeMail:
    def __init__(self, engine: Engine):
        self.engine = engine

    def replace(self, mailbox: Mailbox, messages: Sequence[Message]) -> None:
        """Loads a mailbox in one step: if any message is refused, the old one stays."""
        rows = [
            {
                **m.model_dump(mode="json", exclude={"sender", "received_at"}),
                "mailbox_id": mailbox.id,
                "received_at": m.received_at,
                "from_name": m.sender.name,
                "from_address": m.sender.address,
            }
            for m in messages
        ]
        with self.engine.begin() as db:
            db.execute(delete(MessageRow).where(MessageRow.mailbox_id == mailbox.id))
            db.execute(delete(MailboxRow).where(MailboxRow.id == mailbox.id))
            db.execute(insert(MailboxRow).values(**mailbox.model_dump()))
            db.execute(insert(MessageRow), rows)

    def mailbox(self, mailbox_id: str) -> Mailbox | None:
        with self.engine.connect() as db:
            row = (
                db.execute(select(MailboxRow.__table__).where(MailboxRow.id == mailbox_id)).mappings().first()
            )
        return Mailbox(**row) if row else None

    def inbox(
        self, mailbox_id: str, *, category: str | None, limit: int, offset: int
    ) -> tuple[list[MessageLine], int]:
        """Received mail, newest first, and how many there are in all."""
        wanted = [MessageRow.mailbox_id == mailbox_id, MessageRow.direction == "received"]
        if category:
            wanted.append(MessageRow.category == category)
        query = (
            select(
                MessageRow.id,
                MessageRow.received_at,
                MessageRow.from_name,
                MessageRow.from_address,
                MessageRow.subject,
                func.substr(MessageRow.text, 1, PREVIEW * 2).label("start"),
                MessageRow.category,
            )
            .where(*wanted)
            .order_by(MessageRow.received_at.desc(), MessageRow.id)
            .limit(limit)
            .offset(offset)
        )
        with self.engine.connect() as db:
            total = db.scalar(select(func.count()).select_from(MessageRow).where(*wanted)) or 0
            rows = db.execute(query).all()
        return [
            MessageLine(
                id=r.id,
                received_at=r.received_at,
                sender=Person(name=r.from_name, address=r.from_address),
                subject=r.subject,
                preview=" ".join(r.start.split())[:PREVIEW],
                category=r.category,
            )
            for r in rows
        ], total

    def message(self, mailbox_id: str, message_id: str) -> Message | None:
        query = select(MessageRow.__table__).where(
            MessageRow.mailbox_id == mailbox_id, MessageRow.id == message_id
        )
        with self.engine.connect() as db:
            row = db.execute(query).mappings().first()
        if row is None:
            return None
        fields = {k: v for k, v in row.items() if k not in ("mailbox_id", "from_name", "from_address")}
        return Message(**fields, sender=Person(name=row["from_name"], address=row["from_address"]))
