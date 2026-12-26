"""The shape of one message, the same wherever it came from (docs/history-test.md, Files)."""

from datetime import datetime
from typing import Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

Category = Literal["primary", "promotions", "social", "updates", "forums"]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, populate_by_name=True)


class Person(Strict):
    name: str
    address: str


class Attachment(Strict):
    name: str
    type: str


class Message(Strict):
    id: str = Field(min_length=1)
    thread_id: str = Field(min_length=1)
    direction: Literal["received", "sent"]
    received_at: AwareDatetime
    sender: Person = Field(alias="from")
    to: tuple[Person, ...]
    subject: str
    text: str
    category: Category | Literal[""]
    headers: dict[Literal["list_unsubscribe", "precedence", "auto_submitted"], str]
    in_reply_to: str
    attachments: tuple[Attachment, ...]


class MessageLine(Strict):
    """What a list of messages shows: no body, only its first words."""

    id: str
    received_at: datetime
    sender: Person
    subject: str
    preview: str
    category: str
