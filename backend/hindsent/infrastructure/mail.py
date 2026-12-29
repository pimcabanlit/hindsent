"""The only code that calls Composio, and so the only code that touches a real mailbox or a real sheet.

The owner's mail is read-only (Pim, Dec 27): nothing here can send, delete, trash, archive or label a message of
theirs. There is no such function, and Fly's connector refuses those calls anyway (docs/safety.md, What each
connector allows).

    MailReader   reads mail.
    InboxReader  reads her own inbox at AgentMail, where the owner's Gmail forwards receipts (open decision 9), and
                 takes only what Google vouches the owner forwarded (`mail_shape.forwarded`). It can delete a message
                 from her inbox once it is handled, since the owner's own copy stays in their Gmail, and nothing else:
                 it can't send, reply or forward, and Fly's list for that connector allows only reading and that.
    DemoLoader   can also add invented mail to the demo account, which can't remove or change any message. Only
                 services/load_demo.py may use it.
    SheetReader  reads ranges of the two spreadsheets in the settings, the budget and the planner, and no other.
    LogWriter    can also append rows to her own tab of the budget, and clear rows of it. Never row 1, never another
                 tab, never a column past H. Which of her rows are hers to clear is services/logbook.py's to check.
                 It also gives her tab its look for a phone (logbook.LOOK): what stays on screen, widths, a bold
                 heading and how dates and amounts show. Never a value, never another tab, and nothing but those.
    PlanWriter   can also write one cell of the budget sheet at a time, raw, as a number or a text: an approved
                 change to a line's monthly amount, or its undo. Never her tab, never a range, never a formula. Which
                 cell, and whether it still holds what the owner approved, is services/apply.py's to check first,
                 and only it may use this.

The daily run gets MailReader, SheetReader and LogWriter, and nothing that writes any other cell: PlanWriter is the
worker's, which applies only the owner's yes (services/worker.py). A test checks who
uses which. No error made here holds a subject, an address, a cell or any other part of a message or a sheet.
"""

import base64
import html
import http.client
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Iterable, Mapping
from datetime import UTC, datetime
from email import policy
from email.parser import BytesParser
from typing import Any, Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from hindsent.domain.logbook import (
    AMOUNT_COLUMNS,
    COLUMNS,
    DATE_COLUMNS,
    LOG_HEADING,
    LOG_TAB,
    LOOK,
    LOOK_PARTS,
    ROWS_MAX,
    Look,
)

from .mail_shape import Inbox, MailCopy, invented, read, read_inbox

AT = re.compile(r"@([\w-]+(?:\.[\w-]+)*)?")  # each @, and the domain written after it, if any


class ComposioSettings(BaseSettings):
    """Which connector and which connected account. None is a secret, but they are set on the main Sprite only."""

    model_config = SettingsConfigDict(extra="ignore", hide_input_in_errors=True)

    connector: str = Field(pattern=r"^custom_api/[A-Za-z0-9_-]+$")  # it goes into the gateway's address
    account_id: str  # Composio's connected account: Gmail and Sheets each have their own
    user_id: str

    calls_max: int = 500  # one job's (architecture.md, Limits). Composio's free plan has 10,000 a month
    tries: int = 3
    timeout_seconds: float = 60
    answer_bytes_max: int = 64_000_000


class MailSettings(ComposioSettings):
    """Which mailbox."""

    model_config = SettingsConfigDict(env_prefix="HINDSENT_MAIL_", extra="ignore", hide_input_in_errors=True)

    address: str  # the one mailbox we may touch. Any other is refused

    messages_max: int = 20_000
    ids_per_page: int = 500  # the most Composio takes
    messages_per_page: int = 100
    singles_max: int = 50  # messages read one by one when a page came back short


SPREADSHEET_ID = r"^[A-Za-z0-9_-]{20,100}$"


class SheetSettings(ComposioSettings):
    """Which spreadsheets. Sheets has no call on the allowed list that names the connected account, so the check is
    the files: only these two IDs can be named, and her tab must hold her heading before a row is written."""

    model_config = SettingsConfigDict(
        env_prefix="HINDSENT_SHEETS_", extra="ignore", hide_input_in_errors=True
    )

    # the budget sheet, which holds her tab, and the planner, when the owner keeps one in Sheets
    budget_id: str = Field(pattern=SPREADSHEET_ID)
    planner_id: str = Field("", pattern=rf"{SPREADSHEET_ID}|^$")


class MailError(Exception):
    """The job stops. The words are ours, so they are safe to show and to log."""


class Refused(MailError):
    """Fly, Composio or Gmail said no. Never tried again."""


class Missing(MailError):
    """That message isn't in the mailbox."""


class Unavailable(MailError):
    """No proper answer, after every try."""


class PartialCopy(MailError):
    """Some of the mail didn't arrive, so nothing may be planned from it."""


class WrongMailbox(MailError):
    """The connected mailbox isn't the one we were told to use."""


class TooMuch(MailError):
    """A limit of ours was reached."""


class TooLarge(TooMuch):
    """One answer was larger than we take."""


class WrongSheet(MailError):
    """The spreadsheet, a tab or a range isn't the one we asked for, or her tab doesn't start with her heading."""


Answer = tuple[int, Mapping[str, str], bytes]
Send = Callable[[str, bytes], Answer]


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def sprite_gateway(settings: ComposioSettings) -> Send:
    """Sends through Fly's gateway, which adds the key. Works only on the main Sprite."""
    # No proxy from the environment and no redirect: mail goes to the gateway or nowhere.
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect)

    def send(action: str, body: bytes) -> Answer:
        url = f"http://sprite.internal/v1/gateway/{settings.connector}/{action}"
        request = urllib.request.Request(url, body, {"Content-Type": "application/json"})
        try:
            with opener.open(request, timeout=settings.timeout_seconds) as answer:
                return answer.status, answer.headers, answer.read(settings.answer_bytes_max + 1)
        except urllib.error.HTTPError as error:
            with error:
                return error.code, error.headers, error.read(10_000)

    return send


class _Composio:
    """One connected account, one action at a time, within the job's calls."""

    def __init__(self, settings: ComposioSettings, send: Send, sleep: Callable[[float], None] = time.sleep):
        self._settings = settings
        self._send = send
        self._sleep = sleep
        self.calls = 0

    @property
    def calls_left(self) -> int:
        return self._settings.calls_max - self.calls

    def _call(self, action: str, arguments: dict[str, Any], repeatable: bool = True) -> dict:
        """One action. A busy or silent service gets another try, a refusal never does."""
        body = json.dumps(
            {
                "connected_account_id": self._settings.account_id,
                "user_id": self._settings.user_id,
                "arguments": arguments,
            }
        ).encode()
        unclear = False  # an earlier try may have been carried out
        for attempt in range(1, self._settings.tries + 1):
            if self.calls >= self._settings.calls_max:
                raise TooMuch(f"this job used its {self._settings.calls_max} calls to the mail service")
            self.calls += 1
            wait = 2.0**attempt
            try:
                status, headers, raw = self._send(action, body)
            except (OSError, http.client.HTTPException):  # no answer, half of one, or none in time
                status, headers, raw = 0, {}, b""
            if len(raw) > self._settings.answer_bytes_max:
                raise TooLarge(f"{action}: the answer was too large")
            answer = _json(raw)
            data = answer.get("data") if isinstance(answer.get("data"), dict) else {}
            if status == 200 and answer.get("successful") is True:
                return data
            if status == 200:  # Composio answers 200 and puts Gmail's own code inside
                status = data.get("status_code") if isinstance(data.get("status_code"), int) else 0
            if status == 404 and action == "GMAIL_FETCH_MESSAGE_BY_MESSAGE_ID":
                raise Missing("a message isn't in the mailbox")
            if status == 429 or (status == 403 and _says_slow_down(data)):
                wait = max(wait, _seconds(headers))
            elif 400 <= status < 500 and not unclear:
                raise Refused(f"{action} was refused ({status})")
            elif 400 <= status < 500 or not repeatable:
                raise Unavailable(f"{action} gave no clear answer, so it may or may not have happened")
            else:
                unclear = True
            if attempt < self._settings.tries:
                self._sleep(min(wait, 60))
        raise Unavailable(
            f"{action} didn't work after {self._settings.tries} tries ({status or 'no answer'})"
        )


class MailReader(_Composio):
    def __init__(self, settings: MailSettings, send: Send, sleep: Callable[[float], None] = time.sleep):
        super().__init__(settings, send, sleep)
        self._settings: MailSettings = settings
        self._check_mailbox()

    # Reading

    def copy(self, since: datetime | None = None) -> MailCopy:
        """Every message outside Trash, Spam and Drafts. All of them, or an error.

        Composio leaves out a message it couldn't load and doesn't say so. So we list the IDs first, then
        check that each one arrived.
        """
        if since and since.tzinfo is None:
            raise ValueError("a time without a time zone")
        search = {"query": f"-in:drafts after:{int(since.timestamp())}" if since else "-in:drafts"}
        wanted = {
            m["messageId"]
            for m in self._pages({**search, "ids_only": True, "max_results": self._settings.ids_per_page})
        }
        got = self._full_messages(search, wanted) if wanted else {}
        short = wanted - got.keys()
        if len(short) > self._settings.singles_max:
            raise PartialCopy(f"{len(short)} of {len(wanted)} messages didn't arrive")
        for message_id in sorted(short):
            try:
                got[message_id] = self._read(message_id, "full")
            except Missing:
                raise PartialCopy(f"1 of {len(wanted)} messages was listed but can't be read") from None
        # The owner may have moved some of it since we listed it
        copy = read(raw for raw in got.values() if not {"DRAFT", "TRASH", "SPAM"} & set(raw["labelIds"]))
        if len(copy.unreadable) > max(10, len(got) // 10):
            raise PartialCopy(f"{len(copy.unreadable)} of {len(got)} messages can't be read")
        return copy

    def search(self, query: str, most: int) -> MailCopy:
        """The newest messages for one Gmail search, at most `most` of them and one page only, read whole, never a
        draft, spam or trash (the chat's search, `domain/chat_mail.py`, which writes the query). A message the page
        left without its body is left out rather than read again, so a search costs one call."""
        if not 1 <= most <= 20:
            raise ValueError("a search gives 1 to 20 messages")
        page = self._call(
            "GMAIL_FETCH_EMAILS", {"query": query, "include_payload": True, "max_results": most}
        )
        messages = _list(page, "messages")[:most]
        if not all(isinstance(m, dict) and isinstance(m.get("messageId"), str) for m in messages):
            raise Unavailable("a page of mail came back in a form we don't know")
        whole = [m for m in messages if "payload" in m and isinstance(m.get("labelIds"), list)]
        return read(m for m in whole if not {"DRAFT", "TRASH", "SPAM"} & set(m["labelIds"]))

    def _full_messages(self, search: dict[str, Any], wanted: set[str]) -> dict[str, dict]:
        got: dict[str, dict] = {}
        size = self._settings.messages_per_page
        while True:
            try:
                for raw in self._pages({**search, "include_payload": True, "max_results": size}):
                    whole = "payload" in raw and isinstance(raw.get("labelIds"), list)
                    if whole and raw["messageId"] in wanted:
                        got[raw["messageId"]] = raw
                return got
            except TooLarge:  # several very large messages on one page
                if size == 1:
                    raise
                size = max(1, size // 10)

    # Inside

    def _check_mailbox(self) -> None:
        address = self._call("GMAIL_GET_PROFILE", {}).get("emailAddress")
        if not isinstance(address, str) or address.casefold() != self._settings.address.casefold():
            raise WrongMailbox("the connected mailbox isn't the one in the settings")

    def _read(self, message_id: str, form: str) -> dict:
        raw = self._call("GMAIL_FETCH_MESSAGE_BY_MESSAGE_ID", {"message_id": message_id, "format": form})
        if raw.get("messageId") != message_id or not isinstance(raw.get("labelIds"), list):
            raise Unavailable("a message came back in a form we don't know")
        return raw

    def _pages(self, search: dict[str, Any]) -> Iterable[dict]:
        token, tokens, count = "", set(), 0
        while True:
            page = self._call("GMAIL_FETCH_EMAILS", {**search, **({"page_token": token} if token else {})})
            messages = _list(page, "messages")
            count += len(messages)
            if count > self._settings.messages_max:
                raise TooMuch(f"more than {self._settings.messages_max} messages")
            if not all(isinstance(m, dict) and isinstance(m.get("messageId"), str) for m in messages):
                raise Unavailable("a page of mail came back in a form we don't know")
            yield from messages
            token = page.get("nextPageToken") or ""
            if not token:
                return
            if token in tokens:
                raise PartialCopy("the same page of mail came back twice")
            tokens.add(token)


class InboxSettings(BaseSettings):
    """Her own inbox, and whose forwards she takes. None is a secret, but they are set on the main Sprite only."""

    model_config = SettingsConfigDict(env_prefix="HINDSENT_INBOX_", extra="ignore", hide_input_in_errors=True)

    connector: str = Field(pattern=r"^agentmail/[A-Za-z0-9_-]+$")  # it goes into the gateway's address
    inbox: str = Field(pattern=r"^[^@\s/?#]+@[^@\s/?#]+$")  # her address, which is the inbox's ID
    owner: str = Field(pattern=r"^[^@\s]+@[^@\s]+$")  # the one Gmail address whose forwards she takes
    forwarder: str = "google.com"  # whose seal vouches for a forward

    calls_max: int = 500
    tries: int = 3
    timeout_seconds: float = 60
    answer_bytes_max: int = 16_000_000
    messages_max: int = 2_000
    per_page: int = 100


Ask = Callable[[str, str], Answer]  # a method and a path under the inbox, with its query


def inbox_gateway(settings: InboxSettings) -> Ask:
    """Sends through Fly's gateway, which adds the key. Works only on the main Sprite."""
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect)
    base = f"http://sprite.internal/v1/gateway/{settings.connector}/v0/inboxes/{urllib.parse.quote(settings.inbox)}"

    def ask(method: str, path: str) -> Answer:
        if method not in ("GET", "DELETE"):
            raise ValueError("her inbox is only read and tidied")
        request = urllib.request.Request(base + path, method=method)
        try:
            with opener.open(request, timeout=settings.timeout_seconds) as answer:
                return answer.status, answer.headers, answer.read(settings.answer_bytes_max + 1)
        except urllib.error.HTTPError as error:
            with error:
                return error.code, error.headers, error.read(10_000)

    return ask


class InboxReader:
    """Her own inbox: one call at a time, within the job's calls. Errors hold no part of a message."""

    def __init__(self, settings: InboxSettings, ask: Ask, sleep: Callable[[float], None] = time.sleep):
        self._settings = settings
        self._ask = ask
        self._sleep = sleep
        self.calls = 0
        self.last: Inbox | None = None  # what the last copy found, for the run's counts and its deletes

    @property
    def calls_left(self) -> int:
        return self._settings.calls_max - self.calls

    def read(self, since: datetime | None = None) -> Inbox:
        """Every message since then, sorted into the owner's forwards, Gmail's confirmations and the rest. All of
        them, or an error."""
        if since and since.tzinfo is None:
            raise ValueError("a time without a time zone")
        listed: list[str] = []
        token, tokens = "", set()
        while True:
            query = {"limit": str(self._settings.per_page), "ascending": "true"}
            if since:
                query["after"] = since.astimezone(UTC).isoformat().replace("+00:00", "Z")
            if token:
                query["page_token"] = token
            page = self._get("/messages?" + urllib.parse.urlencode(query))
            items = _list(page, "messages")
            if not all(isinstance(m, dict) and isinstance(m.get("message_id"), str) for m in items):
                raise Unavailable("a page of her inbox came back in a form we don't know")
            listed += [m["message_id"] for m in items]
            if len(listed) > self._settings.messages_max:
                raise TooMuch(f"more than {self._settings.messages_max} messages in her inbox")
            token = page.get("next_page_token") or ""
            if not token:
                break
            if token in tokens:
                raise PartialCopy("the same page of her inbox came back twice")
            tokens.add(token)
        whole = []
        for message_id in dict.fromkeys(listed):
            item = self._get(f"/messages/{urllib.parse.quote(message_id, safe='')}")
            if item.get("message_id") != message_id:
                raise Unavailable("a message of her inbox came back in a form we don't know")
            whole.append(item)
        s = self._settings
        return read_inbox(whole, s.owner, s.inbox, s.forwarder)

    def copy(self, since: datetime | None = None) -> MailCopy:
        """The owner's forwards, in the shape the daily run reads."""
        self.last = self.read(since)
        return self.last.mail

    def delete(self, message_id: str) -> None:
        """Takes one message out of her inbox, once it is handled. One already gone counts as done."""
        path = f"/messages/{urllib.parse.quote(message_id, safe='')}"
        self._call("DELETE", path, repeatable=True, gone_is_done=True)

    def _get(self, path: str) -> dict:
        return self._call("GET", path)

    def _call(self, method: str, path: str, repeatable: bool = True, gone_is_done: bool = False) -> dict:
        unclear = False
        status = 0
        for attempt in range(1, self._settings.tries + 1):
            if self.calls >= self._settings.calls_max:
                raise TooMuch(f"this job used its {self._settings.calls_max} calls to her inbox")
            self.calls += 1
            wait = 2.0**attempt
            try:
                status, headers, raw = self._ask(method, path)
            except (OSError, http.client.HTTPException):
                status, headers, raw = 0, {}, b""
            if len(raw) > self._settings.answer_bytes_max:
                raise TooLarge("her inbox's answer was too large")
            if 200 <= status < 300:
                return _json(raw) if raw else {}
            if status == 404 and gone_is_done:
                return {}
            if status == 404:
                raise Missing("a message isn't in her inbox")
            if status == 429:
                wait = max(wait, _seconds(headers))
            elif 400 <= status < 500 and not unclear:
                raise Refused(f"her inbox refused a {method} ({status})")
            elif 400 <= status < 500 or not repeatable:
                raise Unavailable(f"her inbox gave no clear answer to a {method}")
            else:
                unclear = True
            if attempt < self._settings.tries:
                self._sleep(min(wait, 60))
        raise Unavailable(
            f"her inbox didn't answer after {self._settings.tries} tries ({status or 'no answer'})"
        )


class DemoLoader(MailReader):
    def insert_raw(self, raw: bytes) -> str:
        """Adds one invented email exactly as written, with its own date, without sending anything. Returns Gmail's
        ID for it. It needs a sender, a recipient and a date. It may hold text and the parts that group it, never an
        attachment or an email inside it. And every @ in it must be followed by an invented domain: in each header of
        each part, and in each text part, with HTML's escaped characters read as the characters they stand for."""
        email = BytesParser(policy=policy.default).parsebytes(raw)
        if not email["From"] or not email["To"] or not email["Date"]:
            raise ValueError("an email for the demo mailbox needs a sender, a recipient and its own date")
        parts = list(email.walk())
        if {part.get_content_maintype() for part in parts} - {"multipart", "text"}:
            raise ValueError(
                "an email for the demo mailbox holds text only, with no attachment or email inside it"
            )
        try:
            texts = [str(value) for part in parts for value in part.values()]
            texts += [
                html.unescape(part.get_content()) for part in parts if part.get_content_maintype() == "text"
            ]
        except (LookupError, ValueError) as error:
            raise ValueError("an email for the demo mailbox must be readable throughout") from error
        if not all(domain and invented(f"x@{domain}") for domain in AT.findall("\n".join(texts))):
            raise ValueError("only invented people at reserved addresses go into the demo mailbox")
        data = self._call(
            "GMAIL_INSERT_MESSAGE",
            {"raw": base64.urlsafe_b64encode(raw).decode(), "internalDateSource": "dateHeader"},
            repeatable=False,  # a second try could add it twice
        )
        if not isinstance(data.get("id"), str):
            raise Unavailable("the message was added, but its ID didn't come back")
        return data["id"]


APPEND_MAX = 200  # rows in one append: a day's receipts, with room
CELL_MAX = 200  # characters in a cell she writes: her fields are capped well below this
_RANGE = re.compile(
    r"^(?:'(?P<quoted>(?:[^']|'')+)'|(?P<plain>[^!']+))!(?P<col>[A-Z]{1,3})(?P<row>[0-9]+)(?::(?P<end>[A-Z]{0,3}[0-9]*))?$"
)


TABS_MAX = 60  # tabs in one spreadsheet: a planner keeps one a year, a trip or a list, with room
TAB_NAME_MAX = 100  # the longest name Sheets gives a tab


def tab_range(tab: str) -> str:
    """The whole of one tab, by name, quoted the way Sheets reads it."""
    return "'" + tab.replace("'", "''") + "'!A1:ZZZ"


def where(value: object) -> tuple[str, str, int, str] | None:
    """A range as (tab, first column, first row, the rest), or None if it isn't one."""
    m = _RANGE.fullmatch(value) if isinstance(value, str) else None
    if not m:
        return None
    tab = m["plain"] if m["plain"] is not None else m["quoted"].replace("''", "'")
    return tab, m["col"], int(m["row"]), m["end"] or ""


class SheetReader(_Composio):
    """Reads the budget sheet and the planner named in the settings. Any other spreadsheet can't be named."""

    def __init__(self, settings: SheetSettings, send: Send, sleep: Callable[[float], None] = time.sleep):
        super().__init__(settings, send, sleep)
        self._settings: SheetSettings = settings

    def has(self, sheet: Literal["budget", "planner"]) -> bool:
        """Whether the settings name this spreadsheet. The planner is optional."""
        return bool({"budget": self._settings.budget_id, "planner": self._settings.planner_id}.get(sheet))

    def tabs(self, sheet: Literal["budget", "planner"]) -> list[str]:
        """The names of its tabs, in their order, or an error. More than TABS_MAX is a sheet read by no one."""
        names = self._call("GOOGLESHEETS_GET_SHEET_NAMES", {"spreadsheet_id": self._spreadsheet(sheet)}).get(
            "sheet_names"
        )
        if not (
            isinstance(names, list)
            and names
            and all(isinstance(n, str) and 1 <= len(n) <= TAB_NAME_MAX for n in names)
            and len(set(names)) == len(names)
        ):
            raise Unavailable("the tab names came back in a form we don't know")
        if len(names) > TABS_MAX:
            raise TooMuch(f"more than {TABS_MAX} tabs")
        return names

    def values(
        self,
        sheet: Literal["budget", "planner"],
        ranges: list[str],
        shown: bool = True,
        formulas: bool = False,
    ) -> list[list[list]]:
        """Each range whole, in the order asked, or an error. `shown` gives the text the owner sees; otherwise each
        cell as Sheets holds it, a date as its serial number. `formulas` gives each cell as it was typed, a formula
        as its formula rather than what it works out to, so it changes only when someone types. Sheets leaves out
        empty rows at the end of a range, which is normal and not a fault."""
        spreadsheet = self._spreadsheet(sheet)
        if not 1 <= len(ranges) <= 20 or not all(where(r) for r in ranges):
            raise ValueError("1 to 20 ranges, each a tab and its cells")
        render = "FORMULA" if formulas else "FORMATTED_VALUE" if shown else "UNFORMATTED_VALUE"
        data = self._call(
            "GOOGLESHEETS_BATCH_GET",
            {
                "spreadsheet_id": spreadsheet,
                "ranges": list(ranges),
                "valueRenderOption": render,
                "dateTimeRenderOption": "FORMATTED_STRING" if shown and not formulas else "SERIAL_NUMBER",
            },
        )
        if data.get("spreadsheetId") != spreadsheet:
            raise WrongSheet("the answer came from another spreadsheet")
        parts = _list(data, "valueRanges")
        if len(parts) != len(ranges):
            raise PartialCopy(f"{len(parts)} of {len(ranges)} ranges came back")
        out = []
        for asked, part in zip(ranges, parts):
            got = where(part.get("range")) if isinstance(part, dict) else None
            if got is None or got[:3] != where(asked)[:3]:
                raise WrongSheet("a range came back as another")
            rows = part.get("values", [])
            if not isinstance(rows, list) or not all(
                isinstance(row, list) and all(isinstance(c, str | int | float) for c in row) for row in rows
            ):
                raise Unavailable("a range came back in a form we don't know")
            out.append(rows)
        return out

    def layout(
        self, sheet: Literal["budget", "planner"], tabs: list[str]
    ) -> dict[str, tuple[list[dict], list[tuple[int, int]]]]:
        """What the values leave out, for each tab asked: its merged ranges, as Sheets gives them, and the cells whose
        text is crossed out, as (row, column) from 0. One call, asking only for those two things (Spike log 14), and
        every tab asked or an error."""
        spreadsheet = self._spreadsheet(sheet)
        if not 1 <= len(tabs) <= 20 or len(set(tabs)) != len(tabs):
            raise ValueError("1 to 20 tabs, each once")
        data = self._call(
            "GOOGLESHEETS_GET_SPREADSHEET_INFO",
            {
                "spreadsheet_id": spreadsheet,
                "includeGridData": True,
                "ranges": [tab_range(t) for t in tabs],
                "fields": "sheets(properties(title),merges,"
                "data(startRow,startColumn,rowData(values(effectiveFormat(textFormat(strikethrough))))))",
            },
        )
        out: dict[str, tuple[list[dict], list[tuple[int, int]]]] = {}
        for part in _list(data, "sheets"):
            title = part.get("properties", {}).get("title") if isinstance(part, dict) else None
            if title not in tabs or title in out:
                raise WrongSheet("the layout came back for a tab that wasn't asked for")
            merges = part.get("merges", [])
            if not isinstance(merges, list) or not all(
                isinstance(m, dict)
                and all(isinstance(m.get(k, 0), int) and not isinstance(m.get(k, 0), bool) and m.get(k, 0) >= 0
                        for k in ("startRowIndex", "endRowIndex", "startColumnIndex", "endColumnIndex"))
                and "endRowIndex" in m and "endColumnIndex" in m
                for m in merges
            ):  # fmt: skip
                raise Unavailable("a tab's merges came back in a form we don't know")
            struck: list[tuple[int, int]] = []
            for grid in part.get("data", []) or []:
                if (
                    not isinstance(grid, dict)
                    or grid.get("startRow", 0) != 0
                    or grid.get("startColumn", 0) != 0
                ):
                    raise Unavailable("a tab's layout came back in a form we don't know")
                rows = grid.get("rowData", [])
                if not isinstance(rows, list) or len(rows) > 20_000:
                    raise Unavailable("a tab's layout came back in a form we don't know")
                for r, row in enumerate(rows):
                    cells = row.get("values", []) if isinstance(row, dict) else None
                    if not isinstance(cells, list):
                        raise Unavailable("a tab's layout came back in a form we don't know")
                    for c, cell in enumerate(cells):
                        text = (
                            cell.get("effectiveFormat", {}).get("textFormat", {})
                            if isinstance(cell, dict)
                            else {}
                        )
                        if isinstance(text, dict) and text.get("strikethrough") is True:
                            struck.append((r, c))
            out[title] = (merges, struck)
        if set(out) != set(tabs):
            raise PartialCopy(f"the layout of {len(out)} of {len(tabs)} tabs came back")
        return out

    def tab_ids(self, sheet: Literal["budget", "planner"]) -> tuple[str, dict[str, int]]:
        """The spreadsheet's ID and each tab's own number (Sheets' sheetId, the gid of a link to it), for links on her
        site to the cells behind a number. One call, asking for nothing but those two things."""
        spreadsheet = self._spreadsheet(sheet)
        data = self._call(
            "GOOGLESHEETS_GET_SPREADSHEET_INFO",
            {"spreadsheet_id": spreadsheet, "fields": "sheets(properties(sheetId,title))"},
        )
        ids: dict[str, int] = {}
        for part in _list(data, "sheets"):
            props = part.get("properties") if isinstance(part, dict) else None
            title, gid = (
                (props.get("title"), props.get("sheetId")) if isinstance(props, dict) else (None, None)
            )
            if (
                not (isinstance(title, str) and 1 <= len(title) <= TAB_NAME_MAX and _count(gid, 0))
                or title in ids
            ):
                raise Unavailable("the tabs' numbers came back in a form we don't know")
            ids[title] = gid
        if len(ids) > TABS_MAX:
            raise TooMuch(f"more than {TABS_MAX} tabs")
        return spreadsheet, ids

    def _spreadsheet(self, sheet: str) -> str:
        spreadsheet = {"budget": self._settings.budget_id, "planner": self._settings.planner_id}.get(sheet)
        if not spreadsheet:
            raise WrongSheet("that spreadsheet isn't in the settings")
        return spreadsheet


class LogWriter(SheetReader):
    """Her own tab of the budget sheet, and nothing else: rows 2 and down, columns A to H. Every write is raw, so
    nothing she writes is read as a formula. Rows go in only after her tab was read in this job and starts with her
    heading."""

    def __init__(self, settings: SheetSettings, send: Send, sleep: Callable[[float], None] = time.sleep):
        super().__init__(settings, send, sleep)
        self._heading_seen = False
        self._sheet_id: int | None = None  # her tab's, and its rows, from look() in this job
        self._grid_rows = 0

    def tab(self) -> list[list]:
        """Her whole tab as Sheets holds it, heading first. Longer than ROWS_MAX rows, it is read by no one."""
        (rows,) = self.values("budget", [f"{LOG_TAB}!A1:H{ROWS_MAX + 1}"], shown=False)
        if len(rows) > ROWS_MAX:
            raise TooMuch(f"her tab has more than {ROWS_MAX} rows")
        if not rows or rows[0] != list(LOG_HEADING):
            raise WrongSheet("her tab doesn't start with her heading")
        self._heading_seen = True
        return rows

    def rows(self, first: int, last: int) -> list[list]:
        """Rows `first` to `last` of her tab, as Sheets holds them, each padded to the tab's columns."""
        _hers(first, last)
        (rows,) = self.values("budget", [_cells(first, last)], shown=False)
        if len(rows) > last - first + 1:
            raise WrongSheet("more rows came back than were asked for")
        rows = rows + [[] for _ in range(last - first + 1 - len(rows))]
        if any(len(row) > COLUMNS for row in rows):
            raise WrongSheet("a row came back wider than her tab")
        return [row + [""] * (COLUMNS - len(row)) for row in rows]

    def append(self, first: int, rows: list[list]) -> None:
        """Writes `rows` from row `first` down, raw. Sent once: after silence it may or may not have happened, so the
        caller reads the rows back. Refused unless Sheets says it wrote exactly those rows."""
        last = first + len(rows) - 1
        _hers(first, last)
        if not 1 <= len(rows) <= APPEND_MAX:
            raise ValueError(f"1 to {APPEND_MAX} rows at a time")
        for row in rows:
            if len(row) != COLUMNS or not all(
                (isinstance(c, str) and len(c) <= CELL_MAX)
                or (isinstance(c, int | float) and not isinstance(c, bool))
                for c in row
            ):
                raise ValueError(f"each row is {COLUMNS} cells of text or numbers")
        if not self._heading_seen:
            raise WrongSheet("her tab must be read, and start with her heading, before a row is written")
        if self.calls_left < 2:
            raise TooMuch("not enough calls left to read the rows back")
        data = self._call(
            "GOOGLESHEETS_SPREADSHEETS_VALUES_APPEND",
            {
                "spreadsheetId": self._settings.budget_id,
                "range": _cells(first, last),
                "values": rows,
                "valueInputOption": "RAW",
                "insertDataOption": "OVERWRITE",
            },
            repeatable=False,  # a second try could write them twice
        )
        answer = data.get("response_data") if isinstance(data.get("response_data"), dict) else data
        updates = answer.get("updates") if isinstance(answer.get("updates"), dict) else {}
        if where(updates.get("updatedRange")) != where(_cells(first, last)) or updates.get(
            "updatedRows"
        ) != len(rows):
            raise WrongSheet("Sheets didn't say it wrote the rows where they were planned")

    def look(self) -> Look:
        """Her tab's look, from one read that asks for nothing but sizes and formats: no value comes back. Refused
        unless the sheet has her tab once."""
        data = self._call(
            "GOOGLESHEETS_GET_SPREADSHEET_INFO",
            {
                "spreadsheet_id": self._settings.budget_id,
                "includeGridData": True,
                "ranges": [f"{LOG_TAB}!A1:H2"],
                "fields": "sheets(properties(sheetId,title,gridProperties(rowCount,frozenRowCount,frozenColumnCount)),"
                "data(startRow,startColumn,columnMetadata(pixelSize),"
                "rowData(values(userEnteredFormat(numberFormat,textFormat(bold))))))",
            },
        )
        parts = _list(data, "sheets")
        if len(parts) != 1 or not isinstance(parts[0], dict):
            raise WrongSheet("the look came back for more or less than her tab")
        props = parts[0].get("properties") if isinstance(parts[0].get("properties"), dict) else {}
        sheet_id, grid = props.get("sheetId"), props.get("gridProperties", {})
        if props.get("title") != LOG_TAB:
            raise WrongSheet("the look came back for another tab")
        if not _count(sheet_id, 0) or not isinstance(grid, dict) or not _count(grid.get("rowCount"), 2):
            raise Unavailable("her tab's look came back in a form we don't know")
        grids = parts[0].get("data", [])
        if not (
            isinstance(grids, list)
            and len(grids) == 1
            and isinstance(grids[0], dict)
            and grids[0].get("startRow", 0) == 0
            and grids[0].get("startColumn", 0) == 0
        ):
            raise Unavailable("her tab's look came back in a form we don't know")
        sizes = grids[0].get("columnMetadata", [])
        rows = grids[0].get("rowData", [])
        if not (
            isinstance(sizes, list) and len(sizes) == COLUMNS and isinstance(rows, list) and len(rows) <= 2
        ):
            raise Unavailable("her tab's look came back in a form we don't know")
        widths = tuple(m.get("pixelSize") if isinstance(m, dict) else None for m in sizes)
        frozen = (grid.get("frozenRowCount", 0), grid.get("frozenColumnCount", 0))
        if not all(_count(w) for w in widths) or not all(_count(n, 0) for n in frozen):
            raise Unavailable("her tab's look came back in a form we don't know")
        heading, first = (_formats(rows[n]) if n < len(rows) else [{}] * COLUMNS for n in (0, 1))
        self._sheet_id, self._grid_rows = sheet_id, min(grid["rowCount"], ROWS_MAX + 1)
        return Look(
            frozen_rows=frozen[0],
            frozen_columns=frozen[1],
            widths=widths,
            heading_bold=all(f.get("textFormat", {}).get("bold") is True for f in heading),
            formats=tuple(_number_format(f) for f in first),
        )

    def dress(self, parts: Iterable[str]) -> None:
        """Gives her tab those parts of its look (logbook.LOOK_PARTS), each with its own call and only those
        properties. Her tab is named in each call, by its ID from look() in this job for what stays on screen, and
        by its name for the rest, so a call never lands on another tab by its place. Each call can be sent again:
        it sets, never adds. Dates and amounts reach the rows her tab's grid had when look() read it, 1,000 on a new
        tab; whether rows Sheets adds past them keep the look is Sheets' to say, and look() checks row 2 only."""
        parts = list(parts)
        if not parts or len(set(parts)) != len(parts) or not set(parts) <= set(LOOK_PARTS):
            raise ValueError(f"some of {', '.join(LOOK_PARTS)}, each once")
        sheet_id = self._sheet_id
        if sheet_id is None:
            raise WrongSheet("her tab's look must be read in this job before it is set")
        budget = self._settings.budget_id
        calls = []
        if "frozen" in parts:
            calls.append(("GOOGLESHEETS_UPDATE_SHEET_PROPERTIES", {
                "spreadsheetId": budget,
                "updateSheetProperties": {
                    "properties": {"sheetId": sheet_id, "gridProperties": {
                        "frozenRowCount": LOOK.frozen_rows, "frozenColumnCount": LOOK.frozen_columns}},
                    "fields": "gridProperties.frozenRowCount,gridProperties.frozenColumnCount",
                },
            }))  # fmt: skip
        if "widths" in parts:
            for first, last, width in _same(LOOK.widths):
                calls.append(("GOOGLESHEETS_UPDATE_DIMENSION_PROPERTIES", {
                    "spreadsheet_id": budget, "sheet_name": LOG_TAB, "dimension": "COLUMNS",
                    "start_index": first, "end_index": last + 1, "pixel_size": width,
                }))  # fmt: skip
        grid_rows = self._grid_rows  # her whole tab: Sheets refuses a range past its grid
        cells = {
            "heading": [((0, 1, 0, COLUMNS), {"bold": True})],
            "dates": [((1, grid_rows, c, c + 1), _pattern(LOOK.formats[c])) for c in DATE_COLUMNS],
            "amounts": [((1, grid_rows, c, c + 1), _pattern(LOOK.formats[c])) for c in AMOUNT_COLUMNS],
        }
        for part in ("heading", "dates", "amounts"):
            for (r1, r2, c1, c2), style in cells[part] if part in parts else []:
                calls.append(("GOOGLESHEETS_FORMAT_CELL", {
                    "spreadsheet_id": budget, "sheet_name": LOG_TAB,
                    "start_row_index": r1, "end_row_index": r2, "start_column_index": c1, "end_column_index": c2,
                    **style,
                }))  # fmt: skip
        if self.calls_left < len(calls) + 1:
            raise TooMuch("not enough calls left to set her tab's look and read it back")
        for action, arguments in calls:
            data = self._call(action, arguments)
            answer = data.get("response_data") if isinstance(data.get("response_data"), dict) else data
            if answer.get("spreadsheetId") not in (None, budget):
                raise WrongSheet("the answer came from another spreadsheet")

    def clear(self, first: int, last: int) -> None:
        """Empties rows `first` to `last` of her tab. Which rows are still hers is the caller's to check first."""
        _hers(first, last)
        self._call(
            "GOOGLESHEETS_CLEAR_VALUES",
            {"spreadsheet_id": self._settings.budget_id, "range": _cells(first, last)},
        )


PLAN_CELL = re.compile(r"[A-Z]{1,2}[1-9][0-9]{0,4}")  # one cell, such as B7: never a range
PLAN_CELL_PARTS = re.compile(r"([A-Z]{1,2})([1-9][0-9]{0,4})")


class PlanWriter(SheetReader):
    """One cell of the budget sheet at a time, outside her tab: an approved change to a line's monthly amount, or the
    value it held, put back. Every write is raw, so a text is kept as text and never read as a formula."""

    def put(self, tab: str, cell: str, value: float | str) -> None:
        """Writes `value` to one cell, raw. Sent once: after silence it may or may not have happened, so the caller
        reads the cell back. Refused unless Sheets says it wrote exactly that cell."""
        if not isinstance(tab, str) or not 1 <= len(tab) <= TAB_NAME_MAX or tab == LOG_TAB:
            raise ValueError("a tab of the plan, never hers")
        if not isinstance(cell, str) or not PLAN_CELL.fullmatch(cell):
            raise ValueError("one cell, such as B7")
        if isinstance(value, bool) or not (
            isinstance(value, int | float) or (isinstance(value, str) and len(value) <= CELL_MAX)
        ):
            raise ValueError("a number, or a text of a cell's length")
        if isinstance(value, str) and value.startswith(("=", "+", "-", "@")):
            raise ValueError("never a text that reads as a formula")
        if self.calls_left < 2:
            raise TooMuch("not enough calls left to read the cell back")
        place = "'" + tab.replace("'", "''") + "'!" + cell
        data = self._call(
            "GOOGLESHEETS_VALUES_UPDATE",
            {
                "spreadsheet_id": self._spreadsheet("budget"),
                "range": place,
                "values": [[value]],
                "value_input_option": "RAW",
                "auto_expand_sheet": False,
            },
            repeatable=False,  # a late second try could write over a change the owner made meanwhile
        )
        answer = data.get("response_data") if isinstance(data.get("response_data"), dict) else data
        if answer.get("spreadsheetId") not in (None, self._settings.budget_id):
            raise WrongSheet("the answer came from another spreadsheet")
        col, row = PLAN_CELL_PARTS.fullmatch(cell).groups()
        if where(answer.get("updatedRange")) != (tab, col, int(row), "") or answer.get("updatedCells") != 1:
            raise Unavailable("Sheets didn't say it wrote exactly that cell")


EDIT_TEXT_MAX = 302  # characters of one value she types: a formula of 300, or a text of 200 with its '
EDIT_CELLS_MAX = 200  # cells of one block she types
EDIT_ROWS_MAX = 50  # rows put in or taken out at once


def _a1(tab: str, row: int, col: int, rows: int, cols: int) -> str:
    def letters(n: int) -> str:
        out = ""
        while n:
            n, rest = divmod(n - 1, 26)
            out = chr(65 + rest) + out
        return out

    first = f"{letters(col)}{row}"
    last = f"{letters(col + cols - 1)}{row + rows - 1}"
    return "'" + tab.replace("'", "''") + "'!" + (first if first == last else f"{first}:{last}")


class SheetEditor(SheetReader):
    """Any tab of the budget sheet or the planner but her own log, as a person edits it: a block of cells typed, rows
    put in or taken out, a tab made or taken away. Only the worker uses it, for an edit card the owner approved
    (`services/sheet_edit.py`), which checks every value first: a text comes here with a ' before it, so Sheets keeps
    it as text. Every call is sent once: after silence it may or may not have happened, so the caller reads back."""

    def _not_hers(self, file: str, tab: str) -> None:
        if file not in ("budget", "planner"):
            raise ValueError("the budget sheet or the planner")
        if (
            not isinstance(tab, str)
            or not 1 <= len(tab) <= TAB_NAME_MAX
            or (file == "budget" and tab == LOG_TAB)
        ):
            raise ValueError("a tab of the owner's, never hers")

    def _gid(self, file: str, tab: str) -> int:
        """The tab's own number, read now, so a tab renamed since is never the one written."""
        _, ids = self.tab_ids(file)
        if tab not in ids:
            raise Missing("that tab isn't in the spreadsheet")
        return ids[tab]

    def typed(self, file: str, tab: str) -> list[list]:
        self._not_hers(file, tab)
        return self.values(file, [tab_range(tab)], formulas=True)[0]

    def put(self, file: str, tab: str, row: int, col: int, rows: list[list[str]]) -> None:
        """Types a block of cells from (row, col), each from 1, as a person would. Refused unless Sheets says it
        wrote exactly that block."""
        self._not_hers(file, tab)
        width = max((len(r) for r in rows), default=0)
        if (
            not rows
            or not all(len(r) == width for r in rows)
            or len(rows) * width > EDIT_CELLS_MAX
            or not all(isinstance(v, str) and len(v) <= EDIT_TEXT_MAX for r in rows for v in r)
            or not (_count(row) and _count(col) and width >= 1)
        ):
            raise ValueError("a block of at most 200 cells, each a short string")
        if self.calls_left < 2:
            raise TooMuch("not enough calls left to read the cells back")
        place = _a1(tab, row, col, len(rows), width)
        data = self._call(
            "GOOGLESHEETS_VALUES_UPDATE",
            {
                "spreadsheet_id": self._spreadsheet(file),
                "range": place,
                "values": rows,
                "value_input_option": "USER_ENTERED",
                "auto_expand_sheet": False,
            },
            repeatable=False,  # a late second try could type over what the owner typed meanwhile
        )
        answer = data.get("response_data") if isinstance(data.get("response_data"), dict) else data
        if answer.get("spreadsheetId") not in (None, self._spreadsheet(file)):
            raise WrongSheet("the answer came from another spreadsheet")
        got = where(answer.get("updatedRange"))
        if (
            got is None
            or got[:3] != where(place)[:3]
            or answer.get("updatedCells") not in (None, len(rows) * width)
        ):
            raise Unavailable("Sheets didn't say it wrote exactly that block")

    def insert_rows(self, file: str, tab: str, row: int, count: int) -> None:
        """Puts `count` empty rows in at `row`, from 1, the rows from there moving down, each taking the look of the
        row above it, as a person's "insert row below" does."""
        self._not_hers(file, tab)
        if not (_count(row) and _count(count) and count <= EDIT_ROWS_MAX):
            raise ValueError("a row from 1, and 1 to 50 rows")
        gid = self._gid(file, tab)
        self._call(
            "GOOGLESHEETS_INSERT_DIMENSION",
            {
                "spreadsheet_id": self._spreadsheet(file),
                "insert_dimension": {
                    "range": {
                        "sheetId": gid,
                        "dimension": "ROWS",
                        "startIndex": row - 1,
                        "endIndex": row - 1 + count,
                    },
                    "inheritFromBefore": row > 1,
                },
            },
            repeatable=False,  # a second try would put them in twice
        )

    def delete_rows(self, file: str, tab: str, row: int, count: int) -> None:
        """Takes out `count` rows from `row`, from 1, the rows under them moving up."""
        self._not_hers(file, tab)
        if not (_count(row) and _count(count) and count <= EDIT_ROWS_MAX):
            raise ValueError("a row from 1, and 1 to 50 rows")
        gid = self._gid(file, tab)
        self._call(
            "GOOGLESHEETS_DELETE_DIMENSION",
            {
                "spreadsheet_id": self._spreadsheet(file),
                "sheet_id": gid,
                "dimension": "ROWS",
                "start_index": row - 1,
                "end_index": row - 1 + count,
            },
            repeatable=False,  # a second try would take out the rows under them
        )

    def add_tab(self, file: str, tab: str) -> None:
        """Makes an empty tab of that exact name, last, or refuses if one is there."""
        self._not_hers(file, tab)
        self._call(
            "GOOGLESHEETS_ADD_SHEET",
            {"spreadsheet_id": self._spreadsheet(file), "title": tab, "force_unique": False},
            repeatable=False,
        )

    def delete_tab(self, file: str, tab: str) -> None:
        """Takes away the tab of that exact name: only ever one the caller made and found holding only what it
        wrote."""
        self._not_hers(file, tab)
        gid = self._gid(file, tab)
        self._call(
            "GOOGLESHEETS_DELETE_SHEET",
            {"spreadsheetId": self._spreadsheet(file), "sheetId": gid},
            repeatable=False,
        )


def _count(value: object, least: int = 1) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= least


def _formats(row: object) -> list[dict]:
    """A row of her tab's look, each cell's format as Sheets gives it, padded to her columns."""
    cells = row.get("values", []) if isinstance(row, dict) else None
    if not isinstance(cells, list) or len(cells) > COLUMNS:
        raise Unavailable("her tab's look came back in a form we don't know")
    out = [c.get("userEnteredFormat", {}) if isinstance(c, dict) else None for c in cells]
    if not all(isinstance(f, dict) for f in out):
        raise Unavailable("her tab's look came back in a form we don't know")
    return out + [{}] * (COLUMNS - len(out))


def _number_format(cell: dict) -> tuple[str, str] | None:
    number = cell.get("numberFormat")
    if not isinstance(number, dict):
        return None
    kind, pattern = number.get("type"), number.get("pattern", "")
    if not (isinstance(kind, str) and isinstance(pattern, str) and len(kind) <= 20 and len(pattern) <= 100):
        raise Unavailable("her tab's look came back in a form we don't know")
    return kind, pattern


def _pattern(number: tuple[str, str] | None) -> dict:
    kind, pattern = number
    return {"number_format_type": kind, "number_format_pattern": pattern}


def _same(widths: tuple[int, ...]) -> list[tuple[int, int, int]]:
    """Columns side by side with one width, as (first, last, width), from 0."""
    out: list[tuple[int, int, int]] = []
    for n, w in enumerate(widths):
        if out and out[-1][1] == n - 1 and out[-1][2] == w:
            out[-1] = (out[-1][0], n, w)
        else:
            out.append((n, n, w))
    return out


def _cells(first: int, last: int) -> str:
    return f"{LOG_TAB}!A{first}:H{last}"


def _hers(first: int, last: int) -> None:
    """Row 1 is her heading. A range past ROWS_MAX is no tab anyone reads."""
    if not (isinstance(first, int) and isinstance(last, int) and 2 <= first <= last <= ROWS_MAX):
        raise ValueError(f"rows 2 to {ROWS_MAX} of her tab only")


def _list(data: dict, name: str) -> list:
    if not isinstance(data.get(name), list):
        raise Unavailable("the mail service answered in a form we don't know")
    return data[name]


def _json(raw: bytes) -> dict:
    try:
        answer = json.loads(raw)
    except ValueError:  # Fly's own refusals are plain text. The status says enough
        return {}
    return answer if isinstance(answer, dict) else {}


def _says_slow_down(data: dict) -> bool:
    """Gmail uses 403 for some of its rate limits, and names them."""
    text = str(data.get("message"))
    return "rateLimitExceeded" in text or "userRateLimitExceeded" in text


def _seconds(headers: Mapping[str, str]) -> float:
    for name in ("retry-after", "x-ratelimit-reset"):
        try:
            return max(0.0, float(headers.get(name) or ""))
        except ValueError:
            continue
    return 0.0
