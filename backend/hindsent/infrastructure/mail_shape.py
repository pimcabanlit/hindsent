"""Turns Gmail's shape of a message into ours, and ours into an email for the demo mailbox, and decides which
messages in her own inbox the owner forwarded (`forwarded`, `read_inbox`). It calls nothing.

Anyone can send mail, so any part of it may be broken on purpose. A message that can't be read safely is never
guessed at: `read` gives it back as unreadable, and an unreadable message is left alone and shown to the owner.
"""

import base64
import hashlib
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from email.utils import getaddresses
from html.parser import HTMLParser
from typing import Literal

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


# Her own inbox (open decision 9): the owner's Gmail forwards receipts to it, through a filter the owner sets.
#
# Anyone can write to that address, so a message is taken only when Google vouches that it was forwarded from the
# owner's own Gmail: Gmail names the owner in X-Forwarded-For, Google's ARC seal vouches for the original, and the
# original's sender passed DKIM or DMARC. Anything else is set aside by its ID, never read further. Gmail's
# confirmation of the filter holds a one-time link that switches the forward on, so it is kept apart: only that link,
# for the owner's own page, never for Claude, a note or a log. Seen live on Dec 29: its subject names the owner and
# holds no code ("(Gmail Forwarding Confirmation - Receive Mail from <owner>"; older ones began "(#<code>) "), and its
# text holds the link to confirm (mail-settings.google.com/mail/vf-...) and one to cancel (/mail/uf-...).

GOOGLE_FORWARDING = "forwarding-noreply@google.com"
CONFIRMATION = re.compile(
    r"^\((?:#\d{6,12}\) ?)?Gmail Forwarding Confirmation - Receive Mail from (\S+@\S+)$"
)
CONFIRM_LINK = re.compile(
    r"https://mail-settings\.google\.com/mail/vf-[A-Za-z0-9_%.~-]{20,400}(?![A-Za-z0-9_%.~/?#-])"
)
NOT_TAKEN = frozenset(("spam", "blocked", "unauthenticated", "trash", "sent", "draft"))
Verdict = Literal["take", "confirmation", "set_aside"]


@dataclass(frozen=True)
class Confirmation:
    """Gmail's link that switches on a forward to her inbox. It goes to the owner's own page and nowhere else."""

    message_id: str
    link: str = field(repr=False)  # one use, and it switches the forward on: never in a log
    owner: str  # the Gmail address that asked to forward here


@dataclass(frozen=True)
class Inbox:
    mail: MailCopy  # what the owner forwarded, read as any other mail
    set_aside: tuple[str, ...]  # IDs only: mail nobody vouched for. Never read, never planned from
    confirmations: tuple[Confirmation, ...]
    ids: Mapping[str, str] = field(
        default_factory=dict
    )  # our ID of each taken or unreadable message, to AgentMail's


def ours(message_id: str) -> str:
    """Our ID for a message of her inbox. AgentMail names each by its Message-ID, which a stranger writes and which
    holds characters her records don't take, so we name it by a hash of it instead: the same message, the same ID."""
    return "am" + hashlib.sha256(message_id.encode("utf-8", "replace")).hexdigest()[:32]


def forwarded(item: dict, owner: str, inbox: str, forwarder: str = "google.com") -> Verdict:
    """Whether one message in her inbox is the owner's forward, Gmail's confirmation, or neither. Plain code only:
    nothing here reads the words of the message."""
    labels = {str(label).casefold() for label in item.get("labels") or ()}
    if labels & NOT_TAKEN:
        return "set_aside"
    proof = item.get("authentication_results") if isinstance(item.get("authentication_results"), dict) else {}
    headers = {str(k).casefold(): str(v) for k, v in (item.get("headers") or {}).items()}
    try:
        sender = _sender(str(item.get("from") or "")).address.casefold()
    except ValueError:
        return "set_aside"
    if sender == GOOGLE_FORWARDING:
        sent_by_google = proof.get("dkim") == "pass" and proof.get("dkim_domain") == "google.com"
        found = CONFIRMATION.match(str(item.get("subject") or "").strip())
        asked_by = found and found.group(1).strip("<>").casefold()
        one_link = len(set(CONFIRM_LINK.findall(str(item.get("text") or "")))) == 1
        return "confirmation" if sent_by_google and asked_by == owner.casefold() and one_link else "set_aside"
    # Gmail writes "X-Forwarded-For: <the owner> <where it forwards to>" on each message a filter forwards
    named = headers.get("x-forwarded-for", "").casefold().split()
    from_the_owner = named[:1] == [owner.casefold()] and inbox.casefold() in named[1:]
    # The last hop was the owner's own mail service: Google's ARC seal, when AgentMail reports one, or else SPF passing
    # for the owner's own domain, as a Gmail forward does (its envelope is the owner's address; seen live on Dec 29,
    # when AgentMail gave SPF, DKIM and DMARC and no ARC result). Then the original passed its own sender's check.
    owner_domain = owner.rpartition("@")[2].casefold()
    relayed = proof.get("arc_sealer") == forwarder or (
        proof.get("spf") == "pass" and str(proof.get("spf_domain") or "").casefold() == owner_domain
    )
    vouched = relayed and "pass" in (proof.get("dkim"), proof.get("dmarc"))
    return "take" if from_the_owner and vouched else "set_aside"


def read_inbox(items: Iterable[dict], owner: str, inbox: str, forwarder: str = "google.com") -> Inbox:
    """Her inbox, as AgentMail gives each message whole (`Get Message`), sorted into what she may read."""
    taken, unreadable, set_aside, confirmations, ids = [], [], [], [], {}
    for item in items:
        message_id = str(item.get("message_id") or "")
        verdict = forwarded(item, owner, inbox, forwarder)
        if verdict == "confirmation":
            found = CONFIRMATION.match(str(item["subject"]).strip())
            link = CONFIRM_LINK.search(str(item["text"])).group(0)
            confirmations.append(Confirmation(message_id, link, found.group(1).strip("<>")))
            continue
        if verdict == "set_aside":
            set_aside.append(message_id)
            continue
        ids[ours(message_id)] = message_id
        try:
            message = _forwarded_message(item)
            message.model_dump_json().encode()
            taken.append(LiveMessage(message, frozenset({"INBOX"})))
        except Exception:  # noqa: BLE001 - a stranger wrote it, so anything can go wrong
            unreadable.append(ours(message_id))
    taken.sort(key=lambda m: (m.message.received_at, m.message.id))
    return Inbox(
        MailCopy(tuple(taken), tuple(sorted(unreadable))), tuple(sorted(set_aside)), tuple(confirmations), ids
    )


def _forwarded_message(item: dict) -> Message:
    headers = {str(k).casefold(): _clean(str(v)).strip() for k, v in (item.get("headers") or {}).items()}
    words = item.get("html") or ""
    text = (
        _words(_clean(words)) if words else _clean(str(item.get("text") or "")).replace("\r\n", "\n").strip()
    )
    received = datetime.fromisoformat(str(item["timestamp"]))
    return Message(
        id=ours(item["message_id"]),
        thread_id=item["thread_id"],
        direction="received",
        received_at=received,
        sender=_sender(_clean(str(item["from"]))),
        to=tuple(_people(", ".join(_clean(str(t)) for t in item.get("to") or ()))),
        subject=_clean(str(item.get("subject") or "")).strip(),
        text=text,
        category="",
        headers={ours: headers[theirs] for theirs, ours in KEPT_HEADERS.items() if theirs in headers},
        in_reply_to="",  # a forward carries no thread of hers that a stranger can't claim
        attachments=tuple(
            Attachment(name=_clean(a.get("filename") or ""), type=_clean(a.get("content_type") or ""))
            for a in item.get("attachments") or ()
            if isinstance(a, dict)
        ),
    )


# Who counts as invented, for the demo mailbox


def invented(address: str) -> bool:
    domain = address.rpartition("@")[2].lower()
    return domain in ("example.com", "example.org", "example.net") or domain.endswith((".example", ".test"))
