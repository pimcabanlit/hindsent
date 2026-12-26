"""Turns Gmail's shape of a message into ours, and ours into an email for the demo mailbox. It calls nothing.

Anyone can send mail, so any part of it may be broken on purpose. A message that can't be read safely is never
guessed at: `read` gives it back as unreadable, and an unreadable message is left alone and shown to the owner.
"""

import base64
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from email.message import EmailMessage
from email.utils import format_datetime, formataddr, getaddresses
from html.parser import HTMLParser

from hindsent.domain.mailbox import Attachment, Message, Person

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
PEOPLE_CHARACTERS_MAX = 50_000
PARTS_DEEP_MAX = 20
OURS = "@practice.example>"  # how the Message-ID ends on a message that we added


@dataclass(frozen=True)
class LiveMessage:
    message: Message
    labels: frozenset[str]


@dataclass(frozen=True)
class MailCopy:
    messages: tuple[LiveMessage, ...]  # oldest first
    unreadable: tuple[str, ...]  # IDs only. Never plan anything for these, and tell the owner


def read(raws: Iterable[dict]) -> MailCopy:
    raws = list(raws)
    by_name: dict[str, list[tuple[str, str]]] = {}
    for raw in raws:
        try:
            by_name.setdefault(_headers(raw).get("message-id", ""), []).append(
                (raw["messageId"], raw["threadId"])
            )
        except Exception:  # noqa: BLE001, S112 - it fails again below, where it counts as unreadable
            continue
    # Senders choose this name, so one that two messages share proves nothing
    known = {name: found[0] for name, found in by_name.items() if name and len(found) == 1}
    messages, unreadable = [], []
    for raw in raws:
        try:
            message = _message(raw, known)
            message.model_dump_json().encode()
            messages.append(LiveMessage(message, frozenset(raw["labelIds"])))
        except Exception:  # noqa: BLE001 - a stranger wrote it, so anything can go wrong
            # The error itself is dropped here, because it would quote the message
            unreadable.append(raw["messageId"])
    messages.sort(key=lambda m: (m.message.received_at, m.message.id))
    return MailCopy(tuple(messages), tuple(sorted(unreadable)))


def _message(raw: dict, known: Mapping[str, tuple[str, str]]) -> Message:
    headers, labels = _headers(raw), raw["labelIds"]
    return Message(
        id=raw["messageId"],
        thread_id=raw["threadId"],
        direction="sent" if "SENT" in labels else "received",
        received_at=raw["messageTimestamp"],
        sender=_sender(headers["from"]),
        to=tuple(_people(headers.get("to", ""))),
        subject=headers.get("subject", ""),
        text=_text(raw["payload"]),
        category=next((CATEGORIES[name] for name in labels if name in CATEGORIES), ""),
        headers={ours: headers[theirs] for theirs, ours in KEPT_HEADERS.items() if theirs in headers},
        in_reply_to=_answers(raw, headers, known),
        attachments=tuple(
            Attachment(name=_clean(a.get("filename") or ""), type=_clean(a.get("mimeType") or ""))
            for a in raw.get("attachmentList") or ()
        ),
    )


def _answers(raw: dict, headers: dict[str, str], known: Mapping[str, tuple[str, str]]) -> str:
    """The message this one answers. A stranger can claim any, so Gmail must have put the two in one thread, or we
    must have added both: Gmail doesn't join added mail."""
    name = headers.get("in-reply-to", "")
    message_id, thread_id = known.get(name, ("", ""))
    both_ours = name.endswith(OURS) and headers.get("message-id", "").endswith(OURS)
    return message_id if thread_id == raw["threadId"] or both_ours else ""


def _clean(text: str) -> str:
    """Without halves of a character, which can't be saved or sent, and without NUL."""
    return text.encode("utf-8", "replace").decode().replace("\0", "")


def _headers(raw: dict) -> dict[str, str]:
    """The first of each name, in small letters. Gmail has already decoded them."""
    found: dict[str, str] = {}
    for header in raw["payload"].get("headers") or ():
        found.setdefault(header["name"].lower(), _clean(header["value"]).strip())
    return found


def _sender(value: str) -> Person:
    """The one address in a From line. With none or several, nobody can say who sent it, so it is refused."""
    bare = re.sub(r'"(?:\\.|[^"\\])*"', "", value[:PEOPLE_CHARACTERS_MAX])
    found = re.findall(r"<\s*([^<>\s]+@[^<>\s]+)\s*>", bare)
    if found:
        name = value[: value.rindex("<")].strip()
        if len(name) > 1 and name[0] == name[-1] == '"':
            name = re.sub(r"\\(.)", r"\1", name[1:-1])
    else:
        name, found = "", re.findall(r"[^\s<>(),;:\"]+@[^\s<>(),;:\"]+", bare)
    if len(found) != 1:
        raise ValueError("no single sender")
    return Person(name=name, address=found[0])


def _people(value: str) -> list[Person]:
    value = value[:PEOPLE_CHARACTERS_MAX]
    found = [Person(name=name, address=address) for name, address in getaddresses([value]) if name or address]
    if not found:  # a name with a stray comma or quote makes Python give up on the whole line
        found = [Person(name="", address=address) for address in re.findall(r"<([^<>\s]+@[^<>\s]+)>", value)]
    return found


def _text(part: dict, depth: int = 0) -> str:
    """The words the owner sees in Gmail, in order."""
    if depth > PARTS_DEEP_MAX:
        raise ValueError("parts inside parts")
    kind = part.get("mimeType") or ""
    if part.get("filename") or kind == "message/rfc822":  # an attached file or email isn't the message
        return ""
    if kind == "multipart/alternative":
        # The same message in several forms. Gmail shows the web page, and the plain one may say something else.
        forms = [(_kinds(p), _text(p, depth + 1)) for p in part.get("parts") or ()]
        shown = [text for kinds, text in forms if text and "text/html" in kinds]
        return (shown or [text for _, text in forms if text] or [""])[-1]
    if kind in ("text/plain", "text/html"):
        words = _decode(part.get("body") or {})
        return (_words(words) if kind == "text/html" else words).strip()
    return "\n".join(t for t in (_text(p, depth + 1) for p in part.get("parts") or ()) if t)


def _kinds(part: dict) -> set[str]:
    return {part.get("mimeType") or ""}.union(*(_kinds(p) for p in part.get("parts") or ()))


def _decode(body: dict) -> str:
    """Gmail turns every alphabet into UTF-8, whatever the message says it uses (seen Dec 26, 2026)."""
    data = body.get("data") or ""
    if body.get("size") and not data:
        raise ValueError("the words didn't come with the message")
    raw = base64.urlsafe_b64decode(data + "=" * (-len(data) % 4))
    return _clean(raw.decode("utf-8", "replace")).replace("\r\n", "\n")


class _Words(HTMLParser):
    SILENT = frozenset(("script", "style", "title", "template"))
    BREAKS = frozenset(
        ["p", "br", "div", "tr", "li", "h1", "h2", "h3", "h4", "h5", "h6", "table", "blockquote", "hr"]
    )
    EMPTY = frozenset(("br", "hr", "img", "input", "meta", "link", "col", "wbr", "area", "base", "source"))
    CLOSED_BY_THE_NEXT = frozenset(("p", "li", "td", "th", "tr"))
    HIDDEN = re.compile(r"display\s*:\s*none|visibility\s*:\s*hidden|font-size\s*:\s*0(?![.\d]*[1-9])")

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out: list[str] = []
        self.inside = ""  # the element whose words nobody sees, and how many of its kind are open
        self.open = 0

    def handle_starttag(self, tag, attrs):
        if self.inside:
            if tag == self.inside and tag in self.CLOSED_BY_THE_NEXT:
                self.inside = ""
            else:
                self.open += tag == self.inside
                return
        style = next((v for k, v in attrs if k == "style" and v), "").lower()
        hidden = any(k == "hidden" for k, _ in attrs) or self.HIDDEN.search(style)
        if tag in self.SILENT or (hidden and tag not in self.EMPTY and tag not in ("html", "body")):
            self.inside, self.open = tag, 1
        elif tag in self.BREAKS:
            self.out.append("\n")
        elif tag in ("td", "th"):
            self.out.append(" ")

    def handle_endtag(self, tag):
        if self.inside:
            self.open -= tag == self.inside
            if not self.open:
                self.inside = ""
        if tag in self.BREAKS:
            self.out.append("\n")

    def handle_data(self, data):
        if not self.inside:
            self.out.append(re.sub(r"\s+", " ", data))


def _words(html: str) -> str:
    parser = _Words()
    parser.feed(html)
    parser.close()
    lines = (" ".join(line.split()) for line in "".join(parser.out).split("\n"))
    return "\n".join(line for line in lines if line)


# From our shape to an email, for the demo mailbox


def invented(address: str) -> bool:
    domain = address.rpartition("@")[2].lower()
    return domain in ("example.com", "example.org", "example.net") or domain.endswith((".example", ".test"))


def as_email(message: Message) -> str:
    mail = EmailMessage()
    mail["From"] = _one(message.sender)
    mail["To"] = ", ".join(_one(p) for p in message.to)
    mail["Date"] = format_datetime(message.received_at)
    mail["Subject"] = message.subject
    mail["Message-ID"] = f"<{message.id}{OURS}"
    if message.in_reply_to:
        mail["In-Reply-To"] = mail["References"] = f"<{message.in_reply_to}{OURS}"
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
