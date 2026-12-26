"""The public site: its pages and its API. It reads practice.db and nothing else, and it can't change anything.

Run it from backend/: `uvicorn hindsent.services.public:app --factory --port 8000`
"""

from typing import Annotated

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Query, Request
from pydantic import AwareDatetime, BaseModel

from hindsent.core.settings import Settings, settings
from hindsent.domain.mailbox import Attachment, Category, MessageLine, Person
from hindsent.infrastructure.db.engine import open_db
from hindsent.infrastructure.db.practice.repository import PracticeMail
from hindsent.services.pages import serve_pages

MAILBOX = "a"
NOT_LOADED = "The practice mailbox isn't loaded yet."
router = APIRouter(prefix="/api/v1")


class InboxPage(BaseModel):
    owner: str
    sha256: str
    total: int
    messages: list[MessageLine]


class MessagePage(BaseModel):
    id: str
    received_at: AwareDatetime
    sender: Person
    to: tuple[Person, ...]
    subject: str
    text: str  # written by strangers: the page shows it as plain text
    category: str
    attachments: tuple[Attachment, ...]


def practice_mail(request: Request) -> PracticeMail:
    if not request.app.state.practice_db.is_file():
        raise HTTPException(503, NOT_LOADED)
    return request.app.state.practice_mail


Mail = Annotated[PracticeMail, Depends(practice_mail)]


@router.get("/practice/messages")
def inbox(
    mail: Mail,
    request: Request,
    category: Category | None = None,
    limit: Annotated[int, Query(ge=1)] = 50,
    offset: Annotated[int, Query(ge=0, le=100_000)] = 0,
) -> InboxPage:
    mailbox = mail.mailbox(MAILBOX)
    if mailbox is None:
        raise HTTPException(503, NOT_LOADED)
    limit = min(limit, request.app.state.page_size_max)
    messages, total = mail.inbox(MAILBOX, category=category, limit=limit, offset=offset)
    return InboxPage(owner=mailbox.owner, sha256=mailbox.sha256, total=total, messages=messages)


@router.get("/practice/messages/{message_id}")
def message(message_id: str, mail: Mail) -> MessagePage:
    found = mail.message(MAILBOX, message_id)
    if found is None:
        raise HTTPException(404, "There is no such message.")
    return MessagePage.model_validate(found.model_dump())


def app(config: Settings | None = None) -> FastAPI:
    config = config or settings()
    # The built-in docs pages load scripts from another site, so they stay off.
    api = FastAPI(title="Hindsent", docs_url=None, redoc_url=None, openapi_url=None)
    api.state.practice_db = config.practice_db
    api.state.practice_mail = PracticeMail(open_db(config.practice_db, read_only=True))
    api.state.page_size_max = config.page_size_max
    api.include_router(router)
    serve_pages(api, config.site_dir)
    return api
