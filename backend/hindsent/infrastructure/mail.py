"""The only code that calls Composio, and so the only code that touches a real mailbox.

Three classes, each able to do what its job needs and no more (docs/safety.md). Nothing here can send or delete:
there is no such function, and Fly's connector refuses the calls anyway.

    MailReader   reads, and can put a trashed message back. All that the hourly wake-up is ever given.
    MailApplier  can also move mail to Trash. Only services/apply.py may use it.
    DemoLoader   can also add invented mail. Only services/load_demo.py may use it.

A test checks who uses which. No error made here holds a subject, an address or any other part of a message.
"""

import base64
import json
import re
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime
from email.message import EmailMessage
from email.utils import format_datetime, formataddr, getaddresses
from html.parser import HTMLParser
from typing import Any

from pydantic import ValidationError
from pydantic_settings import BaseSettings, SettingsConfigDict

from hindsent.domain.mailbox import Attachment, Message, Person

SYSTEM_LABELS_WE_CANNOT_SET = {"SENT", "DRAFT", "CHAT"}
CATEGORIES = {
    "CATEGORY_PERSONAL": "primary",
    "CATEGORY_PROMOTIONS": "promotions",
    "CATEGORY_SOCIAL": "social",
    "CATEGORY_UPDATES": "updates",
    "CATEGORY_FORUMS": "forums",
}
KEPT_HEADERS = {
    "list-unsubscribe": "list_unsubscribe",
    "precedence": "precedence",
    "auto-submitted": "auto_submitted",
}


class MailSettings(BaseSettings):
    """Which connector and which mailbox. None is a secret, but they are set on the main Sprite only."""

    model_config = SettingsConfigDict(env_prefix="HINDSENT_MAIL_", extra="ignore")

    connector: str  # custom_api/<id>
    account_id: str
    user_id: str
    address: str  # the one mailbox we may touch. Any other is refused

    calls_max: int = 3000  # for one job. Composio's free plan has 10,000 a month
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


@dataclass(frozen=True)
class LiveMessage:
    message: Message
    labels: frozenset[str]


@dataclass(frozen=True)
class Changed:
    """What Gmail shows after a change, read back. `not_done` never means "probably fine"."""

    done: frozenset[str]
    not_done: frozenset[str]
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

    def copy(self, since: datetime | None = None) -> list[LiveMessage]:
        """Every message outside Trash, Spam and Drafts, oldest first. All of them, or an error.

        Composio leaves out a message it couldn't load and doesn't say so. So we list the IDs first, then
        check that each one arrived.
        """
        if since and since.tzinfo is None:
            raise ValueError("a time without a time zone")
        search = {"query": f"after:{int(since.timestamp())}"} if since else {}
        wanted = {
            m["messageId"]
            for m in self._pages({**search, "ids_only": True, "max_results": self._settings.ids_per_page})
        }
        got: dict[str, dict] = {}
        size = {"include_payload": True, "max_results": self._settings.messages_per_page}
        for raw in self._pages({**search, **size}) if wanted else ():
            if raw["messageId"] in wanted and "payload" in raw and "labelIds" in raw:
                got[raw["messageId"]] = raw
        short = wanted - got.keys()
        if len(short) > self._settings.singles_max:
            raise PartialCopy(f"{len(short)} of {len(wanted)} messages didn't arrive")
        for message_id in sorted(short):
            try:
                got[message_id] = self._read(message_id, "full")
            except Missing:
                raise PartialCopy(f"1 of {len(wanted)} messages was listed but can't be read") from None
        return _shape(raw for raw in got.values() if "DRAFT" not in raw["labelIds"])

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

    # The one change the wake-up may make

    def put_back(self, saved: Mapping[str, frozenset[str]]) -> Changed:
        """Takes messages out of Trash and gives each the labels it had. Doing it twice changes nothing more."""
        exists = self.label_names().keys()
        lost, groups = set(), {}
        for message_id, labels in saved.items():
            back = labels - SYSTEM_LABELS_WE_CANNOT_SET - {"TRASH", "SPAM"}
            lost |= back - exists
            groups.setdefault(frozenset(back & exists), []).append(message_id)
        for labels, ids in groups.items():
            self._modify(ids, add=labels, remove=frozenset({"TRASH"}))
        now = self.labels_now(saved)
        done = {i for labels, ids in groups.items() for i in ids if i in now and _is_back(now[i], labels)}
        return Changed(frozenset(done), frozenset(saved.keys() - done), frozenset(lost))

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

    def _modify(self, ids: list[str], add: frozenset[str], remove: frozenset[str]) -> None:
        for start in range(0, len(ids), self._settings.batch):
            change = {"messageIds": ids[start : start + self._settings.batch]}
            if add:
                change["addLabelIds"] = sorted(add)
            if remove:
                change["removeLabelIds"] = sorted(remove)
            self._call("GMAIL_BATCH_MODIFY_MESSAGES", change)

    def _call(self, action: str, arguments: dict[str, Any], repeatable: bool = True) -> dict:
        """One action. A busy or silent service gets another try, a refusal never does."""
        body = json.dumps(
            {
                "connected_account_id": self._settings.account_id,
                "user_id": self._settings.user_id,
                "arguments": arguments,
            }
        ).encode()
        for attempt in range(1, self._settings.tries + 1):
            if self.calls >= self._settings.calls_max:
                raise TooMuch(f"this job used its {self._settings.calls_max} calls to the mail service")
            self.calls += 1
            wait = 2.0**attempt
            try:
                status, headers, raw = self._send(action, body)
            except OSError:  # no connection, or no answer in time. It may still have been carried out
                status, headers, raw = 0, {}, b""
            if len(raw) > self._settings.answer_bytes_max:
                raise TooMuch(f"{action}: the answer was too large")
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
            elif 400 <= status < 500:
                raise Refused(f"{action} was refused ({status})")
            elif not repeatable:
                raise Unavailable(f"{action} gave no clear answer, so it may or may not have happened")
            if attempt < self._settings.tries:
                self._sleep(min(wait, 60))
        raise Unavailable(
            f"{action} didn't work after {self._settings.tries} tries ({status or 'no answer'})"
        )


class MailApplier(MailReader):
    """Moves an approved list. The caller has checked the approval and saved every label first."""

    def trash(self, ids: Iterable[str]) -> Changed:
        ids = sorted(set(ids))
        self._modify(ids, add=frozenset({"TRASH"}), remove=frozenset())
        return self._read_back(ids, lambda labels: "TRASH" in labels)

    def archive(self, ids: Iterable[str]) -> Changed:
        ids = sorted(set(ids))
        self._modify(ids, add=frozenset(), remove=frozenset({"INBOX"}))
        return self._read_back(ids, lambda labels: "INBOX" not in labels and "TRASH" not in labels)

    def _read_back(self, ids: list[str], as_asked: Callable[[frozenset[str]], bool]) -> Changed:
        done = {i for i, labels in self.labels_now(ids).items() if as_asked(labels)}
        return Changed(frozenset(done), frozenset(set(ids) - done))


class DemoLoader(MailReader):
    def insert(self, message: Message) -> str:
        """Adds one invented message with its own date, without sending anything. Returns Gmail's ID for it."""
        people = [message.sender, *message.to]
        if not all(_invented(p.address) for p in people):
            raise ValueError("only invented people at reserved addresses go into the demo mailbox")
        data = self._call(
            "GMAIL_INSERT_MESSAGE",
            {"raw": _as_email(message), "internalDateSource": "dateHeader"},
            repeatable=False,  # a second try could add it twice
        )
        if not isinstance(data.get("id"), str):
            raise Unavailable("the message was added, but its ID didn't come back")
        return data["id"]

    def label(self, name: str) -> str:
        """The ID of a label, made if it isn't there."""
        return self._call("GMAIL_CREATE_LABEL", {"label_name": name})["id"]

    def add_labels(self, ids: Iterable[str], labels: Iterable[str]) -> None:
        if {"TRASH", "SPAM"} & (labels := frozenset(labels)):
            raise ValueError("loading never puts mail in Trash or Spam")
        self._modify(sorted(set(ids)), add=labels, remove=frozenset())


def _is_back(now: frozenset[str], wanted: frozenset[str]) -> bool:
    return "TRASH" not in now and wanted <= now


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


# From Gmail's shape to ours


def _shape(raws: Iterable[dict]) -> list[LiveMessage]:
    raws = list(raws)
    try:
        by_name: dict[str, list[str]] = {}
        for raw in raws:
            by_name.setdefault(_headers(raw).get("message-id", ""), []).append(raw["messageId"])
        # Senders choose this name, so one that two messages share proves nothing
        known = {name: ids[0] for name, ids in by_name.items() if name and len(ids) == 1}
        live = [LiveMessage(_message(r, known), frozenset(r["labelIds"])) for r in raws]
    except (ValidationError, KeyError, TypeError, AttributeError, ValueError) as error:
        # `from None`, because the full error quotes the message
        raise PartialCopy(f"a message couldn't be understood ({type(error).__name__})") from None
    live.sort(key=lambda m: (m.message.received_at, m.message.id))
    return _join_threads(live)


def _join_threads(live: list[LiveMessage]) -> list[LiveMessage]:
    """Puts an answer in the thread of what it answers. Gmail does this for real mail, but not for added mail."""
    thread = {m.message.id: m.message.thread_id for m in live}
    joined: dict[str, str] = {}

    def first(name: str) -> str:
        while name in joined:
            name = joined[name]
        return name

    for m in live:
        if m.message.in_reply_to:
            here, there = first(m.message.thread_id), first(thread[m.message.in_reply_to])
            if here != there:
                joined[here] = there
    return [
        LiveMessage(m.message.model_copy(update={"thread_id": first(m.message.thread_id)}), m.labels)
        for m in live
    ]


def _message(raw: dict, known: Mapping[str, str]) -> Message:
    headers, labels = _headers(raw), raw["labelIds"]
    return Message(
        id=raw["messageId"],
        thread_id=raw["threadId"],
        direction="sent" if "SENT" in labels else "received",
        received_at=raw["messageTimestamp"],
        sender=next(iter(_people(headers.get("from", ""))), Person(name="", address="")),
        to=tuple(_people(headers.get("to", ""))),
        subject=headers.get("subject", ""),
        text=_text(raw["payload"]),
        category=next((CATEGORIES[name] for name in labels if name in CATEGORIES), ""),
        headers={ours: headers[theirs] for theirs, ours in KEPT_HEADERS.items() if theirs in headers},
        in_reply_to=known.get(headers.get("in-reply-to", ""), ""),
        attachments=tuple(
            Attachment(name=a.get("filename") or "", type=a.get("mimeType") or "")
            for a in raw.get("attachmentList") or ()
        ),
    )


def _headers(raw: dict) -> dict[str, str]:
    """The first of each name, in small letters. Gmail has already decoded them."""
    found: dict[str, str] = {}
    for header in (raw.get("payload") or {}).get("headers") or ():
        found.setdefault(header["name"].lower(), header["value"].strip())
    return found


def _people(value: str) -> list[Person]:
    found = [Person(name=name, address=address) for name, address in getaddresses([value]) if name or address]
    if not found:  # a name with a stray comma or quote makes Python give up on the whole line
        found = [Person(name="", address=address) for address in re.findall(r"<([^<>\s]+@[^<>\s]+)>", value)]
    return found


def _text(payload: dict) -> str:
    """The plain words of a message. A message that is only a web page is reduced to the text on it."""
    parts = list(_parts(payload))
    plain = "\n".join(_decode(p) for p in parts if p.get("mimeType") == "text/plain").strip()
    if plain:
        return plain
    return "\n".join(_words(_decode(p)) for p in parts if p.get("mimeType") == "text/html").strip()


def _parts(part: dict, depth: int = 0) -> Iterable[dict]:
    if depth > 20:
        raise ValueError("parts inside parts")
    if not part.get("filename"):  # an attached text file isn't the message
        yield part
    for inner in part.get("parts") or ():
        yield from _parts(inner, depth + 1)


def _decode(part: dict) -> str:
    data = (part.get("body") or {}).get("data") or ""
    raw = base64.urlsafe_b64decode(data + "=" * (-len(data) % 4))
    declared = EmailMessage()
    for header in part.get("headers") or ():
        if header["name"].lower() == "content-type":
            declared["Content-Type"] = header["value"]
            break
    for charset in ("utf-8", declared.get_content_charset() or "latin-1"):
        try:
            return raw.decode(charset).replace("\r\n", "\n").replace("\0", "")
        except (UnicodeDecodeError, LookupError):
            continue
    return raw.decode("utf-8", "replace").replace("\r\n", "\n").replace("\0", "")


class _Words(HTMLParser):
    SILENT = frozenset(("script", "style", "head", "title", "template", "noscript"))
    BREAKS = frozenset(
        ["p", "br", "div", "tr", "li", "h1", "h2", "h3", "h4", "h5", "h6", "table", "blockquote", "hr"]
    )

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out: list[str] = []
        self.silent = 0

    def handle_starttag(self, tag, attrs):
        if tag == "body":
            self.silent = 0  # a head that was never closed
        elif tag in self.SILENT:
            self.silent += 1
        elif tag in self.BREAKS:
            self.out.append("\n")
        elif tag in ("td", "th"):
            self.out.append(" ")

    def handle_endtag(self, tag):
        if tag in self.SILENT:
            self.silent = max(0, self.silent - 1)
        elif tag in self.BREAKS:
            self.out.append("\n")

    def handle_data(self, data):
        if not self.silent:
            self.out.append(re.sub(r"\s+", " ", data))


def _words(html: str) -> str:
    parser = _Words()
    parser.feed(html)
    parser.close()
    lines = (" ".join(line.split()) for line in "".join(parser.out).split("\n"))
    return "\n".join(line for line in lines if line)


# From our shape to an email, for the demo mailbox


def _invented(address: str) -> bool:
    domain = address.rpartition("@")[2].lower()
    return domain in ("example.com", "example.org", "example.net") or domain.endswith((".example", ".test"))


def _as_email(message: Message) -> str:
    mail = EmailMessage()
    mail["From"] = _one(message.sender)
    mail["To"] = ", ".join(_one(p) for p in message.to)
    mail["Date"] = format_datetime(message.received_at)
    mail["Subject"] = message.subject
    mail["Message-ID"] = f"<{message.id}@practice.example>"
    if message.in_reply_to:
        mail["In-Reply-To"] = mail["References"] = f"<{message.in_reply_to}@practice.example>"
    for theirs, ours in KEPT_HEADERS.items():
        if ours in message.headers:
            mail[theirs] = message.headers[ours]
    mail.set_content(message.text)
    for item in message.attachments:
        kind, _, form = item.type.partition("/")
        mail.add_attachment(b"Invented file.", maintype=kind, subtype=form, filename=item.name)
    return base64.urlsafe_b64encode(mail.as_bytes()).decode()


def _one(person: Person) -> str:
    return formataddr((person.name, person.address)) if person.name else person.address
