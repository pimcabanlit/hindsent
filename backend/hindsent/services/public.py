"""The public site: its pages and its API. It reads practice.db and nothing else, and the one thing it keeps is an
email given to its waitlist, in a file of its own (infrastructure/db/waitlist.py).

Run it from backend/: `uvicorn hindsent.services.public:app --factory --port 8000`
"""

import time
from collections import deque
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from hindsent.core.settings import Settings, settings
from hindsent.domain.mailbox import Attachment, Category, MessageLine, Person
from hindsent.infrastructure.db.engine import open_db
from hindsent.infrastructure.db.practice.repository import PracticeMail
from hindsent.infrastructure.db.waitlist import EMAIL_MAX, Waitlist, open_waitlist, shaped, waitlist_db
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


# The waitlist (services/public_copy.py, its dialog). One answer for an email it keeps and one it already has
WAIT_MOST = 5_000  # emails the list holds at most; past it, the dialog says the list is full
WAIT_A_VISITOR = 5  # tries from one address in an hour
WAIT_AN_HOUR = 300  # tries from everyone in an hour, so a flood can't fill the list at once
HOUR = 3_600.0


class WaitIn(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

    email: str = Field(max_length=EMAIL_MAX + 20)
    website: str = Field(
        "", max_length=200
    )  # the field no person sees: a program that fills it is kept nowhere


class Tries:
    """How often the waitlist was tried in the last hour, by everyone and by each address, kept in memory only and
    never written down: the addresses are forgotten as their hour passes, and all of it when the site restarts."""

    def __init__(self, clock=time.monotonic):
        self.clock, self.all, self.by = clock, deque(), {}

    def allow(self, who: str) -> bool:
        now = self.clock()
        while self.all and now - self.all[0][0] > HOUR:
            _, gone = self.all.popleft()
            left = self.by.get(gone, 0) - 1
            if left > 0:
                self.by[gone] = left
            else:
                self.by.pop(gone, None)
        if len(self.all) >= WAIT_AN_HOUR or self.by.get(who, 0) >= WAIT_A_VISITOR:
            return False
        self.all.append((now, who))
        self.by[who] = self.by.get(who, 0) + 1
        return True


def _visitor(request: Request) -> str:
    """The visitor's address as Fly's proxy passes it on, or the connection's: only to count tries, never kept."""
    forwarded = (
        request.headers.get("fly-client-ip") or request.headers.get("x-forwarded-for", "").split(",")[0]
    )
    return forwarded.strip()[:64] or (request.client.host if request.client else "")


@router.post("/waitlist")
def join(request: Request, given: WaitIn) -> JSONResponse:
    if not request.headers.get("content-type", "").startswith("application/json"):
        raise HTTPException(415, "Send it as JSON.")
    if request.headers.get("sec-fetch-site", "same-origin") not in ("same-origin", "none"):
        raise HTTPException(403, "Only its own page may send this.")
    if not request.app.state.tries.allow(_visitor(request)):
        raise HTTPException(429, "Too many tries. Please wait a while.")
    if given.website:  # sent by a program: the same answer as a person's, and nothing kept
        return JSONResponse({"joined": True})
    email = shaped(given.email)
    if email is None:
        raise HTTPException(400, "That doesn't look like an email address.")
    if request.app.state.waitlist.join(email, datetime.now(UTC), WAIT_MOST) == "full":
        raise HTTPException(507, "The list is full for now.")
    return JSONResponse({"joined": True})


def app(config: Settings | None = None) -> FastAPI:
    config = config or settings()
    # The built-in docs pages load scripts from another site, so they stay off.
    api = FastAPI(title="Hindsent", docs_url=None, redoc_url=None, openapi_url=None)
    api.state.practice_db = config.practice_db
    api.state.practice_mail = PracticeMail(open_db(config.practice_db, read_only=True))
    api.state.page_size_max = config.page_size_max
    api.state.waitlist = Waitlist(open_waitlist(waitlist_db(config.data_dir)))
    api.state.tries = Tries()
    api.include_router(router)
    # Its public copy, made again each morning on the main Sprite (public_copy.py), in place of the one built in
    if config.public_copy is not None and (config.public_copy / "index.html").is_file():
        api.mount("/try", StaticFiles(directory=config.public_copy, html=True))
    serve_pages(api, config.site_dir)
    return api
