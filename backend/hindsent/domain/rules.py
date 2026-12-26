"""The rules Fleur hands in, the checks they must pass, and the plain code that runs them.

docs/history-test.md, Rules. The same rules on the same copy always give the same answer. Rules that fail any check
are refused whole. No reason repeats what a rule or an email said: it names a rule by its place, never by the ID that
Fleur gave it, which is for our own records and is never shown.
"""

import json
import re
import unicodedata
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import timedelta
from functools import cached_property
from typing import Annotated, Literal

from pydantic import ConfigDict, Field, ValidationError

from .cutcopy import Copy, Cut, CutMessage
from .mailbox import Category, Strict
from .numbers import mentions_date_from, reference_numbers

RULES_MAX, LIST_MAX, PHRASE_MAX, KEEP_MAX, DAYS_MAX, BYTES_MAX = 30, 50, 60, 200, 3650, 200_000


class BadRules(ValueError):
    """The rules were refused, and why. The reasons are safe to show and to send back to Fleur."""

    def __init__(self, reasons: Iterable[str]):
        self.reasons = tuple(reasons)
        super().__init__("; ".join(self.reasons))


class _Exact(Strict):
    model_config = ConfigDict(strict=True)


Address = Annotated[str, Field(min_length=1, max_length=500, pattern=r"\S")]
Phrase = Annotated[str, Field(min_length=1, max_length=PHRASE_MAX, pattern=r"\S")]
Days = Annotated[int, Field(ge=0, le=DAYS_MAX)]


def _list_of(kind):
    return Annotated[tuple[kind, ...], Field(min_length=1, max_length=LIST_MAX)] | None


class When(_Exact):
    sender_is: _list_of(Address) = None
    sender_domain: _list_of(Address) = None
    category: _list_of(Category) = None
    is_bulk: bool | None = None
    older_than_days: Days | None = None
    newer_than_days: Days | None = None
    subject_has_any: _list_of(Phrase) = None
    body_has_any: _list_of(Phrase) = None
    has_reference_number: bool | None = None
    mentions_later_date: bool | None = None
    has_attachment: bool | None = None
    owner_has_written_to_sender: bool | None = None
    owner_replied_in_thread: bool | None = None

    def used(self) -> dict[str, object]:
        return {name: value for name, value in self if value is not None}


# A trash rule has to say what kind of mail it means, not only how old it is
SAYS_WHAT = {"sender_is", "sender_domain", "category", "is_bulk", "subject_has_any", "body_has_any"}


class Rule(_Exact):
    id: str = Field(pattern=r"^[a-z0-9][a-z0-9-]{0,39}$")
    action: Literal["trash", "keep"]
    when: When


class RuleSet(_Exact):
    version: Literal[1]
    rules: tuple[Rule, ...] = Field(max_length=RULES_MAX)
    keep_messages: tuple[str, ...] = Field((), max_length=KEEP_MAX)

    def data(self) -> bytes:
        """The same rules always give the same bytes, so a hash of them can be frozen."""
        return json.dumps(
            self.model_dump(mode="json", exclude_none=True), sort_keys=True, separators=(",", ":")
        ).encode()


class Mail:
    """A cut copy with what the conditions ask about worked out once, so rules can be tried many times."""

    def __init__(self, copy: Copy):
        self.copy = copy
        sent = [m for m in copy.messages if m.direction == "sent"]
        self.wrote_to = {p.address.casefold() for m in sent for p in m.to if p.address}
        self.wrote_in = {m.thread for m in sent}
        # Without an address there is no telling who sent it, so no rule may touch it
        self.candidates = tuple(
            _Facts(m, self)
            for m in copy.messages
            if m.direction == "received" and is_address(m.sender.address)
        )

    @cached_property
    def senders(self) -> set[str]:
        return {f.sender for f in self.candidates}

    @cached_property
    def domains(self) -> set[str]:
        """Each sender's domain, and every domain above it."""
        found = set()
        for sender in self.senders:
            parts = sender.rpartition("@")[2].split(".")
            found |= {".".join(parts[i:]) for i in range(len(parts))}
        return found


class _Facts:
    def __init__(self, message: CutMessage, mail: Mail):
        self.message = message
        self.sender = message.sender.address.casefold()
        self.domain = self.sender.rpartition("@")[2]
        self.age: timedelta = mail.copy.cutoff - message.received_at
        self.written_to = self.sender in mail.wrote_to
        self.replied = message.thread in mail.wrote_in
        self._cutoff = mail.copy.cutoff

    @cached_property
    def subject(self) -> str:
        return _plain(self.message.subject)

    @cached_property
    def body(self) -> str:
        return _plain(self.message.text)

    @cached_property
    def has_number(self) -> bool:
        return bool(reference_numbers(self.message.subject, self.message.text))

    @cached_property
    def later_date(self) -> bool:
        m = self.message
        return mentions_date_from(self._cutoff.date(), m.subject, m.text, m.received_at.date())


def _plain(text: str) -> str:
    """Small letters and single spaces, without the invisible characters that mail is full of."""
    text = "".join(c for c in unicodedata.normalize("NFKC", text) if unicodedata.category(c) != "Cf")
    return " ".join(text.casefold().split())


_QUOTES = frozenset('"“”„‟«»＂″')


def _showable(text: str) -> bool:
    """The owner reads phrases and addresses inside a sentence of ours. A quote mark could end the quoted part early,
    and a control or direction character could hide or reorder words."""
    return not any(c in _QUOTES or unicodedata.category(c)[0] == "C" or unicodedata.category(c) in ("Zl", "Zp")
                   for c in text)  # fmt: skip


def is_address(text: str) -> bool:
    """Something, an @ and something, with no space in it. Anything else doesn't say who sent the message."""
    return bool(re.fullmatch(r"[^\s@]+@[^\s@]+", text)) and _showable(text)


def _any_phrase(phrases: Iterable[str]) -> Callable[[str], object]:
    """Whole words only. A phrase that starts or ends with a sign, such as ₱, needs no gap on that side."""
    plain = [_plain(p) for p in phrases]
    parts = [
        (r"(?<!\w)" if re.match(r"\w", p) else "")
        + re.escape(p)
        + (r"(?!\w)" if re.search(r"\w$", p) else "")
        for p in plain
    ]
    return re.compile("|".join(parts)).search


def _test(name: str, value) -> Callable[[_Facts], object]:
    match name:
        case "sender_is":
            wanted = {v.strip().casefold() for v in value}
            return lambda f: f.sender in wanted
        case "sender_domain":
            wanted = tuple(v.strip().casefold() for v in value)
            return lambda f: any(f.domain == w or f.domain.endswith("." + w) for w in wanted)
        case "category":
            return lambda f: f.message.category in value
        case "is_bulk":
            return lambda f: f.message.is_bulk == value
        case "older_than_days":
            return lambda f: f.age > timedelta(days=value)
        case "newer_than_days":
            return lambda f: f.age < timedelta(days=value)
        case "subject_has_any":
            found = _any_phrase(value)
            return lambda f: found(f.subject)
        case "body_has_any":
            found = _any_phrase(value)
            return lambda f: found(f.body)
        case "has_reference_number":
            return lambda f: f.has_number == value
        case "mentions_later_date":
            return lambda f: f.later_date == value
        case "has_attachment":
            return lambda f: bool(f.message.attachments) == value
        case "owner_has_written_to_sender":
            return lambda f: f.written_to == value
        case "owner_replied_in_thread":
            return lambda f: f.replied == value
    raise AssertionError(f"no code for the condition {name}")


def matches(rule: Rule, mail: Mail) -> list[_Facts]:
    tests = [_test(name, value) for name, value in rule.when.used().items()]
    return [f for f in mail.candidates if all(test(f) for test in tests)]


# Checking


def parse(data: bytes | str, mail: Mail) -> RuleSet:
    """The rules, checked against the format and against the copy they are for. Any fault refuses all of them."""
    if len(data) > BYTES_MAX:
        raise BadRules(["the rules are too long"])
    try:
        json.loads(data, object_pairs_hook=_no_twins)
        rules = RuleSet.model_validate_json(data)
    except ValidationError as error:
        raise BadRules(_reasons(error)) from None
    except (ValueError, RecursionError) as error:
        raise BadRules(
            ["a name appears twice" if isinstance(error, _Twin) else "this isn't valid JSON"]
        ) from None
    if reasons := _wrong(rules, mail):
        raise BadRules(reasons)
    return rules


class _Twin(ValueError):
    pass


def _no_twins(pairs):
    if len(dict(pairs)) != len(pairs):
        raise _Twin
    return dict(pairs)


def _reasons(error: ValidationError) -> list[str]:
    known = {*RuleSet.model_fields, *Rule.model_fields, *When.model_fields}
    found = []
    for e in error.errors(include_input=False, include_url=False, include_context=False):
        where = ".".join(
            str(p + 1) if isinstance(p, int) else p if p in known else "(unknown)" for p in e["loc"]
        )
        found.append(f"{where or 'the rules'}: {e['type'].replace('_', ' ')}")
    return list(dict.fromkeys(found))[:20]


def _wrong(rules: RuleSet, mail: Mail) -> list[str]:
    found = []
    if len({r.id for r in rules.rules}) != len(rules.rules):
        found.append("two rules share an ID")
    for place, rule in enumerate(rules.rules, 1):
        used = rule.when.used()
        if not used:
            found.append(f"rule {place}: it has no condition")
        elif rule.action == "trash" and not SAYS_WHAT & used.keys():
            found.append(f"rule {place}: a trash rule must name a sender, a category, bulk mail or words")
        present = {
            "sender_is": lambda v: v.strip().casefold() in mail.senders,
            "sender_domain": lambda v: v.strip().casefold() in mail.domains,
            "subject_has_any": lambda v: any(map(_any_phrase([v]), (f.subject for f in mail.candidates))),
            "body_has_any": lambda v: any(map(_any_phrase([v]), (f.body for f in mail.candidates))),
        }
        for name in [n for n in used if n in present]:
            odd = [i for i, value in enumerate(used[name], 1) if not _showable(value) or not _plain(value)]
            if odd:
                found.append(f"rule {place}: {name}: entry {odd[0]} has a quote mark or a hidden character")
                continue
            missing = [i for i, value in enumerate(used[name], 1) if not present[name](value)]
            if missing:
                found.append(f"rule {place}: {name}: entry {missing[0]} isn't in this mailbox")
    known = {f.message.id for f in mail.candidates}
    if any(i not in known for i in rules.keep_messages):
        found.append("keep_messages: a message isn't in this mailbox")
    return found[:20]


# Running


@dataclass(frozen=True)
class Outcome:
    candidates: int
    cleared: dict[str, str]  # message ID in the copy to the ID of the first trash rule that matched
    matched: dict[str, int] = field(default_factory=dict)  # rule ID to how many messages it matched


def run(rules: RuleSet, mail: Mail, protected: frozenset[str] = frozenset()) -> Outcome:
    """Keep beats trash in any order. `protected` holds messages that no rule may clear, such as starred ones."""
    kept, trashed, matched = {*rules.keep_messages, *protected}, {}, {}
    for rule in rules.rules:
        found = [f.message.id for f in matches(rule, mail)]
        matched[rule.id] = len(found)
        if rule.action == "keep":
            kept.update(found)
        else:
            for message_id in found:
                trashed.setdefault(message_id, rule.id)
    cleared = {f.message.id: trashed[f.message.id] for f in mail.candidates
               if f.message.id in trashed and f.message.id not in kept}  # fmt: skip
    return Outcome(len(mail.candidates), cleared, matched)


def carry(rules: RuleSet, old: Cut, new: Cut) -> RuleSet:
    """The same rules for the next copy, where every message has a new ID. Done on the main Sprite."""
    names = {original: message_id for message_id, original in new.originals.items()}
    kept = (names.get(old.originals[i]) for i in rules.keep_messages)
    return rules.model_copy(update={"keep_messages": tuple(i for i in kept if i)})


# In words

_KINDS = {
    "primary": "personal mail",
    "promotions": "promotions",
    "social": "social notices",
    "updates": "updates",
    "forums": "forum mail",
}
_YES_NO = {
    "is_bulk": ("sent in bulk", "not sent in bulk"),
    "has_attachment": ("with a file", "without a file"),
    "has_reference_number": ("with a booking, order or invoice number", "with no booking, order or invoice number"),
    "mentions_later_date": ("naming a day still ahead", "naming no day still ahead"),
    "owner_has_written_to_sender": ("from someone you have written to", "from someone you have never written to"),
    "owner_replied_in_thread": ("in a conversation you wrote in", "in a conversation you never wrote in"),
}  # fmt: skip


def in_words(rule: Rule) -> str:
    """The sentence the owner reads. Code writes it. Words that came from an email stand in quote marks, which they
    can't close (`_showable`), or are a sender's address, which has no spaces."""
    said = []
    for name, value in rule.when.used().items():
        match name:
            case "sender_is" | "sender_domain":
                said.append(f"from {_listed([v.strip() for v in value])}")
            case "older_than_days":
                said.append(f"older than {_days(value)}")
            case "newer_than_days":
                said.append(f"newer than {_days(value)}")
            case "subject_has_any":
                said.append(f"with {_listed([f'“{v}”' for v in value])} in the subject")
            case "body_has_any":
                said.append(f"with {_listed([f'“{v}”' for v in value])} in the text")
            case "category":
                pass
            case _:
                said.append(_YES_NO[name][0 if value else 1])
    what = _listed([_KINDS[c] for c in rule.when.category], "and") if rule.when.category else "mail"
    return f"{rule.action.capitalize()} {what} {', '.join(said)}".strip() + "."


def _days(count: int) -> str:
    return "1 day" if count == 1 else f"{count:,} days"


def _listed(items: Iterable[str], word: str = "or") -> str:
    items = list(items)
    shown = items if len(items) <= 4 else [*items[:3], f"{len(items) - 3} more"]
    return shown[0] if len(shown) == 1 else f"{', '.join(shown[:-1])} {word} {shown[-1]}"
