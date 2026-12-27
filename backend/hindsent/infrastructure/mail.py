"""The only code that calls Composio, and so the only code that touches a real mailbox.

Three classes, each able to do what its job needs and no more (docs/safety.md). Nothing here can send or delete:
there is no such function, and Fly's connector refuses the calls anyway.

    MailReader   reads, and can put a trashed or archived message back. All that the hourly wake-up is ever given.
    MailApplier  can also move mail to Trash or out of the inbox. Only services/apply.py may use it.
    DemoLoader   can also add invented mail. Only services/load_demo.py may use it.

A test checks who uses which. No error made here holds a subject, an address or any other part of a message.
"""

import base64
import html
import http.client
import json
import re
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime
from email import policy
from email.parser import BytesParser
from typing import Any

from pydantic_settings import BaseSettings, SettingsConfigDict

from hindsent.domain.mailbox import Message

from .mail_shape import MailCopy, as_email, invented, read

SYSTEM_LABELS_WE_CANNOT_SET = {"SENT", "DRAFT", "CHAT"}
AT = re.compile(r"@([\w-]+(?:\.[\w-]+)*)?")  # each @, and the domain written after it, if any


class MailSettings(BaseSettings):
    """Which connector and which mailbox. None is a secret, but they are set on the main Sprite only."""

    model_config = SettingsConfigDict(env_prefix="HINDSENT_MAIL_", extra="ignore", hide_input_in_errors=True)

    connector: str  # custom_api/<id>
    account_id: str
    user_id: str
    address: str  # the one mailbox we may touch. Any other is refused

    calls_max: int = 500  # one job's (architecture.md, Limits). Composio's free plan has 10,000 a month
    messages_max: int = 20_000
    ids_per_page: int = 500  # the most Composio takes
    messages_per_page: int = 100
    singles_max: int = 50  # messages read one by one when a page came back short
    batch: int = 100
    tries: int = 3
    timeout_seconds: float = 60
    answer_bytes_max: int = 64_000_000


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


@dataclass(frozen=True)
class Changed:
    """What Gmail shows after a change, read back. `not_done` never means "probably fine"."""

    done: frozenset[str]
    not_done: frozenset[str]
    left_alone: frozenset[str] = (
        frozenset()
    )  # already moved by the owner, or by an earlier run, so not touched
    lost_labels: frozenset[str] = frozenset()  # deleted by the owner since, so they can't be put back


Answer = tuple[int, Mapping[str, str], bytes]
Send = Callable[[str, bytes], Answer]


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def sprite_gateway(settings: MailSettings) -> Send:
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


class MailReader:
    def __init__(self, settings: MailSettings, send: Send, sleep: Callable[[float], None] = time.sleep):
        self._settings = settings
        self._send = send
        self._sleep = sleep
        self.calls = 0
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

    def labels_now(self, ids: Iterable[str]) -> dict[str, frozenset[str]]:
        """The labels each message has at this moment. A message that is gone is left out."""
        wanted, found = set(ids), {}
        if len(wanted) > self._settings.singles_max:
            # A page holds many messages for one call. Stop when reading one by one would have been cheaper.
            per_page = self._settings.messages_per_page
            most = min(len(wanted) * per_page // 2, self._settings.messages_max - per_page)
            search = {"include_payload": False, "include_spam_trash": True, "max_results": per_page}
            for count, raw in enumerate(self._pages(search), 1):
                if raw["messageId"] in wanted and isinstance(raw.get("labelIds"), list):
                    found[raw["messageId"]] = frozenset(raw["labelIds"])
                if len(found) == len(wanted) or count >= most:
                    break
        for message_id in sorted(wanted - found.keys()):
            try:
                found[message_id] = frozenset(self._read(message_id, "minimal")["labelIds"])
            except Missing:
                continue  # the caller sees that it isn't in the answer
        return found

    def label_names(self) -> dict[str, str]:
        return {label["id"]: label["name"] for label in _list(self._call("GMAIL_LIST_LABELS", {}), "labels")}

    def label(self, name: str) -> str:
        """The ID of a label, made if it isn't there."""
        return self._call("GMAIL_CREATE_LABEL", {"label_name": name})["id"]

    # The changes the wake-up may make: only ever back to where a message was

    def put_back(self, saved: Mapping[str, frozenset[str]]) -> Changed:
        """Takes messages out of Trash and gives each the labels it had. One that isn't in Trash is left alone.

        A message leaves Trash last, so after a crash halfway the same call finishes the job. Adding INBOX takes a
        message out of Trash by itself, so INBOX waits for that last step too.
        """
        now = self.labels_now(saved)
        ids = sorted(i for i in saved if "TRASH" in now.get(i, ()))
        moved = frozenset(i for i in now if "TRASH" not in now[i])
        gone = frozenset(saved.keys() - now.keys())
        if not ids:
            return Changed(frozenset(), gone, left_alone=moved)
        back = {i: saved[i] - SYSTEM_LABELS_WE_CANNOT_SET - {"TRASH", "SPAM"} for i in ids}
        per_label: dict[str, list[str]] = {}
        for i in ids:
            for label in back[i] - now[i] - {"INBOX"}:
                per_label.setdefault(label, []).append(i)
        inbox = [i for i in ids if "INBOX" in back[i]]
        rest = [i for i in ids if "INBOX" not in back[i]]
        self._room_for(
            sum(map(self._batches, (*per_label.values(), inbox, rest))) + 2 * len(per_label),
            read_back=len(ids),
        )
        lost = set()
        for label, those in sorted(per_label.items()):
            try:
                self._modify(those, add={label})
            except Refused:
                if label in self.label_names():
                    raise
                lost.add(label)  # deleted by the owner. It mustn't keep the message in Trash
        self._modify(inbox, add={"INBOX"}, remove={"TRASH"})
        self._modify(rest, remove={"TRASH"})
        return self._read_back(
            ids,
            lambda i, labels: "TRASH" not in labels and back[i] - lost <= labels,
            gone,
            moved,
            frozenset(lost),
        )

    def put_back_in_inbox(self, ids: Iterable[str]) -> Changed:
        """Undoes an archive. A message the owner has put in Trash or Spam since stays there."""
        now = self.labels_now(ids := set(ids))
        archived = sorted(i for i in now if not {"INBOX", "TRASH", "SPAM"} & now[i])
        self._room_for(self._batches(archived), read_back=len(archived))
        self._modify(archived, add={"INBOX"})
        return self._read_back(
            archived,
            lambda _, labels: "INBOX" in labels,
            frozenset(ids - now.keys()),
            frozenset(now.keys() - set(archived)),
        )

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

    def _modify(self, ids: list[str], add: set[str] = frozenset(), remove: set[str] = frozenset()) -> None:
        for start in range(0, len(ids), self._settings.batch):
            change = {"messageIds": ids[start : start + self._settings.batch]}
            if add:
                change["addLabelIds"] = sorted(add)
            if remove:
                change["removeLabelIds"] = sorted(remove)
            self._call("GMAIL_BATCH_MODIFY_MESSAGES", change)

    def _batches(self, ids: list[str]) -> int:
        return -(-len(ids) // self._settings.batch)

    def _room_for(self, changes: int, *, read_back: int) -> None:
        """Refuses before the first change if the calls left might not cover reading it all back."""
        pages = self._settings.messages_max // self._settings.messages_per_page
        worst = read_back + (pages if read_back > self._settings.singles_max else 0)
        if self.calls + changes + worst > self._settings.calls_max:
            raise TooMuch("this change needs more calls to the mail service than one job may make")

    def _read_back(
        self,
        ids: list[str],
        as_asked: Callable[[str, frozenset[str]], bool],
        gone: frozenset[str] = frozenset(),
        left_alone: frozenset[str] = frozenset(),
        lost: frozenset[str] = frozenset(),
    ) -> Changed:
        done = frozenset(i for i, labels in self.labels_now(ids).items() if as_asked(i, labels))
        return Changed(done, frozenset(ids) - done | gone, left_alone, lost)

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


class MailApplier(MailReader):
    """Moves an approved list. The caller has checked the approval and saved every label first."""

    def trash(self, ids: Iterable[str]) -> Changed:
        ids = sorted(set(ids))
        self._room_for(self._batches(ids), read_back=len(ids))
        self._modify(ids, add={"TRASH"})
        return self._read_back(ids, lambda _, labels: "TRASH" in labels)

    def archive(self, ids: Iterable[str]) -> Changed:
        ids = sorted(set(ids))
        self._room_for(self._batches(ids), read_back=len(ids))
        self._modify(ids, remove={"INBOX"})
        return self._read_back(ids, lambda _, labels: not {"INBOX", "TRASH"} & labels)


class DemoLoader(MailReader):
    def insert(self, message: Message) -> str:
        """Adds one invented message with its own date, without sending anything. Returns Gmail's ID for it."""
        people = [message.sender, *message.to]
        if not all(invented(p.address) for p in people):
            raise ValueError("only invented people at reserved addresses go into the demo mailbox")
        data = self._call(
            "GMAIL_INSERT_MESSAGE",
            {"raw": as_email(message), "internalDateSource": "dateHeader"},
            repeatable=False,  # a second try could add it twice
        )
        if not isinstance(data.get("id"), str):
            raise Unavailable("the message was added, but its ID didn't come back")
        return data["id"]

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

    def add_labels(self, ids: Iterable[str], labels: Iterable[str]) -> None:
        if {"TRASH", "SPAM"} & (labels := frozenset(labels)):
            raise ValueError("loading never puts mail in Trash or Spam")
        self._modify(sorted(set(ids)), add=labels)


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
