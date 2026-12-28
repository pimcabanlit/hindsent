"""Her mail in the chat (build plan, Phase 9, task 4, part 3): what she may ask of the mailbox in a turn, and what the
turn says of it. She never holds the mailbox. She asks for up to SEARCHES_MAX searches (`MailAsk`), which ends that
part of her turn on its fork; the main Sprite searches with the mail module, by a query plain code writes
(`gmail_query`), screens and masks what it found, and starts her again on a fresh fork with it as a tab of her
records (`chat_records.mail_tab`). A turn searches once.

Her words reach Gmail only as runs of letters and digits (`terms`), so nothing she writes can be one of Gmail's
operators, and the days are Manila's midnights, written by plain code. Gmail reads only: the mail module has no call
that changes an email.
"""

import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .receipts import MANILA

SEARCHES_MAX = 5  # searches of the mailbox in one turn
FOUND_A_SEARCH = 10  # emails one search gives her
WORDS_MAX = 60
TERMS_MAX = 6  # words of one search sent to Gmail
_TERM = re.compile(r"[^\W_]+")
_OPERATORS = ("OR", "AND", "AROUND")  # Gmail's operators that are words
FIRST_DAY, LAST_DAY = date(2000, 1, 1), date(2099, 12, 31)  # the days she may look between


def terms(words: str) -> list[str]:
    """The words Gmail is asked for: runs of letters and digits only, so nothing she writes can be one of Gmail's
    operators (from:, in:, has:, OR, a minus or quotes), at most TERMS_MAX. Gmail's own OR, AND and AROUND, as words,
    are left out too."""
    return [t for t in _TERM.findall(words) if t not in _OPERATORS][:TERMS_MAX]


class _Fixed(BaseModel):
    model_config = ConfigDict(extra="forbid")


class MailSearch(_Fixed):
    """One search of the mailbox: words to look for, such as a shop's name or a product, and the days to look between,
    each end included."""

    words: str = Field(min_length=1, max_length=WORDS_MAX)
    since: date | None = None
    until: date | None = None

    @model_validator(mode="after")
    def _days(self):
        if not terms(self.words):
            raise ValueError("words: give at least one word of letters or digits")
        if any(d is not None and not FIRST_DAY <= d <= LAST_DAY for d in (self.since, self.until)):
            raise ValueError("since, until: a day between 2000 and 2099")
        if self.since and self.until and self.since > self.until:
            raise ValueError("since: it is the first day, so it comes before until")
        return self


class MailAsk(_Fixed):
    """Her searches for one turn. Asking ends that part of her turn."""

    searches: list[MailSearch] = Field(min_length=1, max_length=SEARCHES_MAX)


def _midnight(d: date) -> int:
    return int(datetime(d.year, d.month, d.day, tzinfo=MANILA).timestamp())


def gmail_query(search: MailSearch) -> str:
    """The Gmail search for one of hers, written by plain code: never a draft, spam or trash, the days as Manila's
    midnights, then her words."""
    parts = ["-in:drafts", "-in:spam", "-in:trash"]
    if search.since:
        parts.append(f"after:{_midnight(search.since)}")
    if search.until:
        parts.append(f"before:{_midnight(search.until + timedelta(days=1))}")
    return " ".join(parts + terms(search.words))


@dataclass(frozen=True)
class Mail:
    """What she knows of the mailbox in a turn: whether she may search it, the searches done, and how many emails were
    found and how many held back. A turn that searched has the Mail found tab among her records."""

    ready: bool = False
    searched: tuple[MailSearch, ...] = ()
    found: int = 0
    held: int = 0


NO_MAIL = Mail()


def to_json(mail: Mail) -> dict:
    return {"ready": mail.ready, "searched": [s.model_dump(mode="json") for s in mail.searched],
            "found": mail.found, "held": mail.held}  # fmt: skip


def from_json(j: dict | None) -> Mail:
    if not j:
        return NO_MAIL
    searched = tuple(MailSearch.model_validate(s) for s in j["searched"])
    if len(searched) > SEARCHES_MAX:
        raise ValueError("more searches than a turn has")
    found, held = int(j["found"]), int(j["held"])
    if not 0 <= found <= SEARCHES_MAX * FOUND_A_SEARCH or not 0 <= held <= SEARCHES_MAX * FOUND_A_SEARCH:
        raise ValueError("more emails than a turn has")
    return Mail(bool(j["ready"]), searched, found, held)
