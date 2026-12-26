"""The tables in practice.db: invented mail only, and never an answer key."""

from datetime import datetime

from sqlalchemy import JSON, ForeignKey, Index
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from hindsent.infrastructure.db.engine import UtcTime


class Base(DeclarativeBase):
    pass


class MailboxRow(Base):
    __tablename__ = "mailboxes"

    id: Mapped[str] = mapped_column(primary_key=True)
    owner: Mapped[str]
    sha256: Mapped[str]
    messages: Mapped[int]


class MessageRow(Base):
    __tablename__ = "messages"
    __table_args__ = (Index("messages_by_time", "mailbox_id", "direction", "received_at", "id"),)

    mailbox_id: Mapped[str] = mapped_column(ForeignKey("mailboxes.id"), primary_key=True)
    id: Mapped[str] = mapped_column(primary_key=True)
    thread_id: Mapped[str]
    direction: Mapped[str]
    received_at: Mapped[datetime] = mapped_column(UtcTime)
    from_name: Mapped[str]
    from_address: Mapped[str]
    to: Mapped[list] = mapped_column(JSON)
    subject: Mapped[str]
    text: Mapped[str]
    category: Mapped[str]
    headers: Mapped[dict] = mapped_column(JSON)
    in_reply_to: Mapped[str]
    attachments: Mapped[list] = mapped_column(JSON)
