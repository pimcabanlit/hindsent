"""Receipts: what plain code does before and after Fleur reads them (docs/architecture.md, The daily run).

Fleur reads every receipt herself, on the rehearsal Sprite, because shops write receipts in too many ways for fixed
rules. Plain code works on both sides of her:

- **Before:** each email is screened. One that holds a one-time code, a password reset or a full card or account
  number is held back: it never goes to the rehearsal, to Claude or to a log, and the owner is told it was skipped
  (safety promise 14). An email from the same sender, word for word, within REPEAT_DAYS of one already handled is the
  same receipt sent again, and is skipped and listed for the owner. Further apart, it is a new payment: a plan that
  renews each month can send the same words every time. The rest are cut to TEXT_MAX characters, keeping the start
  and the end, where a total usually is, and numbered, at most BATCH_MAX to a task.
- **After:** her reading of each one comes back in fixed fields and is checked against the email she was given before
  anything is logged. An amount must be written in the email, beside a mark of the currency she names. Every word of
  the shop and of what was bought must be a word of the email, so she can copy but never add. A line must be one of
  the plan's, or none. A reading that fails is never logged: the owner is asked instead.

Only an expense is logged. A refund, money coming in, a bill or any other request to pay, and mail that isn't about
money are never spending (docs/practice-test.md, What counts as right).
"""

import hashlib
import json
import re
import unicodedata
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta, timezone
from decimal import Decimal, InvalidOperation
from typing import Annotated, Literal, get_args

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from . import codes
from .mailbox import Message

BATCH_MAX = 20  # receipts in one task (architecture.md, Where the AI thinks)
TEXT_MAX = 3000  # characters of an email's text she sees; the checks read the same cut text
HEAD = 1000  # of a longer text, she sees this many characters from the start and the rest from the end
REPEAT_DAYS = 10  # the same words again within this many days are a receipt sent again
SUBJECT_MAX = 200
SHOP_MAX = 60
WHAT_MAX = 80
AMOUNT_MAX = Decimal(100_000_000)  # one receipt above this is a slip, in any currency
HOME = "PHP"  # the owner's currency: an email with no currency mark at all is read in it
MANILA = timezone(timedelta(hours=8))  # no summer time

# Each currency she may name, and the marks that write it, before or after the number
MARKS = {
    "PHP": r"₱|PHP|Php|php|PhP|(?<![A-Za-z])P(?=\s?\d)|pesos?",
    "USD": r"US\$|USD|(?<![A-Za-z$])\$|dollars?",
    "VND": r"₫|VND|(?<![A-Za-z])đ(?![A-Za-z])|dong",
    "EUR": r"€|EUR|euros?",
    "GBP": r"£|GBP",
    "JPY": r"¥|JPY|円|yen",
    "CNY": r"¥|CNY|RMB|元",
    "KRW": r"₩|KRW",
    "HKD": r"HK\$|HKD",
    "SGD": r"S\$|SGD",
    "TWD": r"NT\$|TWD",
    "THB": r"฿|THB|baht",
    "IDR": r"Rp|IDR",
    "MYR": r"RM|MYR",
    "AUD": r"A\$|AUD",
    "CAD": r"C\$|CAD",
}
Currency = Literal[
    "PHP",
    "USD",
    "VND",
    "EUR",
    "GBP",
    "JPY",
    "CNY",
    "KRW",
    "HKD",
    "SGD",
    "TWD",
    "THB",
    "IDR",
    "MYR",
    "AUD",
    "CAD",
]
CURRENCIES = get_args(Currency)
if set(CURRENCIES) != set(MARKS):
    raise RuntimeError("every currency Fleur may name needs its marks")
_NUMBER = r"\d[\d.,]*\d|\d"
_ANY_MARK = re.compile("|".join(f"(?:{m})" for m in MARKS.values()))
# 12 to 19 digits in a row, perhaps in groups split by single spaces or hyphens: a full card or account number
# 12 to 19 digits with at most two separators between any two: spaces of any kind, line breaks, dots, slashes or
# dashes. Read on the text with look-alike and invisible characters undone (`_plain`), so a card or account number
# written any of the usual ways is caught. A long run of digits that is something else is held too: that fails safe
FULL_NUMBER = re.compile(r"(?<!\d)\d(?:[\s./\-\u2010-\u2015\u2212]{0,2}\d){11,18}(?!\d)")
# Typed text that goes to her otherwise (a planner entry, a row of her tab: `notes.shown`) has each number of
# LONG_DIGITS digits or more, spaced as above, masked: shown by its last four digits only (`mask`). As long as an
# account number; a reference, a phone number or an amount typed with no thousands' commas that long is masked too,
# which costs her nothing there. A receipt isn't masked: one that holds a full number is held back whole (`screen`)
LONG_DIGITS = 9
_RUN = re.compile(r"(?<!\d)\d(?:[\s./\-\u2010-\u2015\u2212]{0,2}\d)+(?!\d)")
MASK = "•"
SHOWN_DIGITS = 4  # of a masked number, its last four, as a bank shows a card
_FORMULA = ("=", "+", "-", "@")  # a cell starting with one of these could be read as a formula elsewhere


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


@dataclass(frozen=True)
class Receipt:
    """One email as it goes to her: numbered, with the sender, the day it came and its cut text."""

    number: int
    message_id: str
    sender: str  # the address
    name: str  # the sender's display name
    day: date  # the day it came, in Manila
    subject: str
    text: str
    words: str  # a hash of the sender, subject and whole text: the same email again has the same one


@dataclass(frozen=True)
class Held:
    """An email that never goes to her, and why, as a fixed code."""

    message_id: str
    why: Literal["code", "full_number"]


@dataclass(frozen=True)
class Screened:
    receipts: tuple[Receipt, ...]
    held: tuple[Held, ...]
    repeats: tuple[str, ...]  # message IDs of emails already handled, word for word


def fingerprint(m: Message) -> str:
    parts = (m.sender.address.casefold(), _spaces(m.subject), _spaces(m.text))
    return hashlib.sha256("\n".join(parts).encode()).hexdigest()


def screen(messages: Iterable[Message], seen: Mapping[str, date] | None = None) -> Screened:
    """The mail she may read, in the order it came. `seen` holds the hash of each email already handled, with the
    last day it came; a repeat within these messages is caught too."""
    last = dict(seen or {})
    receipts: list[Receipt] = []
    held: list[Held] = []
    repeats: list[str] = []
    for m in sorted(messages, key=lambda m: (m.received_at, m.id)):
        if m.direction != "received":
            continue
        if codes.is_code(m.subject, m.text):
            held.append(Held(m.id, "code"))
            continue
        if any(FULL_NUMBER.search(_plain(t)) for t in (m.sender.name, m.subject, m.text)):
            held.append(Held(m.id, "full_number"))
            continue
        words, day = fingerprint(m), m.received_at.astimezone(MANILA).date()
        before = last.get(words)
        last[words] = max(day, before) if before else day
        if before is not None and abs((day - before).days) <= REPEAT_DAYS:
            repeats.append(m.id)
            continue
        receipts.append(
            Receipt(
                len(receipts) + 1,
                m.id,
                m.sender.address,
                m.sender.name[:SHOP_MAX],
                day,
                m.subject[:SUBJECT_MAX],
                cut(m.text),
                words,
            )
        )
    return Screened(tuple(receipts), tuple(held), tuple(repeats))


def cut(text: str) -> str:
    """At most TEXT_MAX characters: the start and the end of a longer text, with a mark where the middle was. Each
    piece breaks at a space, so no number is cut into a smaller one."""
    if len(text) <= TEXT_MAX:
        return text
    head, tail = text[:HEAD], text[-(TEXT_MAX - HEAD) :]
    if not text[HEAD].isspace():
        head = head[: max(head.rfind(" "), head.rfind("\n"), 0)]
    if not text[-(TEXT_MAX - HEAD) - 1].isspace():
        tail = tail[min((i for i in (tail.find(" "), tail.find("\n")) if i >= 0), default=len(tail)) :]
    return f"{head}\n[…]\n{tail}"


def batches(receipts: Sequence[Receipt]) -> list[tuple[Receipt, ...]]:
    """Tasks of at most BATCH_MAX receipts, each numbered from 1."""
    out = []
    for start in range(0, len(receipts), BATCH_MAX):
        chunk = receipts[start : start + BATCH_MAX]
        out.append(tuple(_renumbered(r, n) for n, r in enumerate(chunk, 1)))
    return out


# What she hands in

Text = Annotated[str, StringConstraints(strip_whitespace=True)]


class Read(Strict):
    """One receipt as she reads it."""

    number: int = Field(ge=1, le=BATCH_MAX)
    kind: Literal["expense", "refund", "money_in", "asks_to_pay", "not_money"]
    shop: Annotated[Text, StringConstraints(max_length=SHOP_MAX)] = ""
    what: Annotated[Text, StringConstraints(max_length=WHAT_MAX)] = ""
    amount: Annotated[Text, StringConstraints(max_length=20)] = ""  # plain digits, such as "1560.00"
    currency: Currency | Literal[""] = ""
    line: Annotated[Text, StringConstraints(max_length=80)] = ""  # a line of the plan, exactly, or none


class Readings(Strict):
    readings: list[Read] = Field(max_length=BATCH_MAX)


class NotARead(ValueError):
    """Why a reading is refused, in field names and numbers only, never words of an email."""


_AMOUNT = re.compile(r"\d{1,9}(\.\d{1,2})?")


def check_one(r: Read, receipt: Receipt, lines: Sequence[str]) -> None:
    """Refuses a reading the email doesn't back. Never says what the email holds."""
    money = r.kind != "not_money"
    if not money:
        if r.amount or r.currency or r.line:
            raise NotARead(f"receipt {r.number}: not_money takes no amount, currency or line")
        return
    if not _AMOUNT.fullmatch(r.amount) or not r.currency:
        raise NotARead(f"receipt {r.number}: {r.kind} needs an amount as plain digits and a currency")
    value = Decimal(r.amount)
    if not 0 < value < AMOUNT_MAX:
        raise NotARead(f"receipt {r.number}: the amount is out of range")
    if not written(value, r.currency, f"{receipt.subject}\n{receipt.text}"):
        raise NotARead(
            f"receipt {r.number}: {r.amount} {r.currency} isn't written in the email, beside a mark of that currency"
        )
    if r.kind == "expense" and not r.shop:
        raise NotARead(f"receipt {r.number}: an expense needs the shop")
    seen = _tokens(f"{receipt.name}\n{receipt.sender}\n{receipt.subject}\n{receipt.text}")
    for field, value_ in (("shop", r.shop), ("what", r.what)):
        if value_.startswith(_FORMULA) or any(unicodedata.category(c)[0] == "C" for c in value_):
            raise NotARead(f"receipt {r.number}: {field} starts like a formula or holds a control character")
        new = [w for w in _tokens(value_) if w not in seen]
        if new:
            raise NotARead(f"receipt {r.number}: {field} has {len(new)} word(s) that aren't in the email")
    if r.line and r.line not in lines:
        raise NotARead(f"receipt {r.number}: the line isn't one of the plan's, exactly")
    if r.kind != "expense" and r.line:
        raise NotARead(f"receipt {r.number}: only an expense goes on a line")


def check(given: Readings, receipts: Sequence[Receipt], lines: Sequence[str]) -> None:
    """A hand-in must read each receipt once, and every reading must stand."""
    numbers = [r.number for r in given.readings]
    want = [r.number for r in receipts]
    if sorted(numbers) != want:
        raise NotARead(f"read each receipt once: {len(want)} given, {len(set(numbers))} read")
    by_number = {r.number: r for r in receipts}
    problems = []
    for r in given.readings:
        try:
            check_one(r, by_number[r.number], lines)
        except NotARead as fault:
            problems.append(str(fault))
    if problems:
        raise NotARead("; ".join(problems))


@dataclass(frozen=True)
class Outcome:
    """What plain code does with her readings: the rows to log, and what waits for the owner."""

    rows: tuple[
        tuple[str, ...], ...
    ]  # her tab's columns: Date, Shop, What, Amount, Currency, Pesos, Line, From
    logged: tuple[str, ...]  # message IDs, one for each row
    asked: tuple[str, ...]  # readings that failed a check: the owner is asked
    not_spending: tuple[
        tuple[str, str], ...
    ]  # (message ID, kind): refunds, money in, requests to pay, other mail


def outcome(given: Readings, receipts: Sequence[Receipt], lines: Sequence[str]) -> Outcome:
    """Each reading checked again on the main Sprite, one by one: what comes back from the rehearsal is untrusted. A
    receipt she didn't read is asked about too."""
    times = Counter(r.number for r in given.readings)
    read = {
        r.number: r for r in given.readings if times[r.number] == 1
    }  # a receipt read twice: neither stands
    rows, logged, asked, other = [], [], [], []
    for receipt in receipts:
        r = read.get(receipt.number)
        try:
            if r is None:
                raise NotARead("not read")
            check_one(r, receipt, lines)
        except NotARead:
            asked.append(receipt.message_id)
            continue
        if r.kind != "expense":
            other.append((receipt.message_id, r.kind))
            continue
        amount = f"{Decimal(r.amount):.2f}"
        pesos = amount if r.currency == HOME else ""
        rows.append(
            (receipt.day.isoformat(), r.shop, r.what, amount, r.currency, pesos, r.line, receipt.message_id)
        )
        logged.append(receipt.message_id)
    return Outcome(tuple(rows), tuple(logged), tuple(asked), tuple(other))


def written(value: Decimal, currency: str, text: str) -> bool:
    """Whether the email writes this amount beside a mark of this currency, or, for the owner's currency, with no
    currency mark anywhere in it."""
    mark = MARKS.get(currency)
    if mark is None:
        return False
    beside = re.compile(rf"(?:{mark})[ \t:]?({_NUMBER})|({_NUMBER})[ \t]?(?:{mark})")
    for m in beside.finditer(text):
        if value in _values(m.group(1) or m.group(2)):
            return True
    if currency == HOME and not _ANY_MARK.search(text):
        return any(value in _values(n) for n in re.findall(_NUMBER, text))
    return False


def _values(token: str) -> set[Decimal]:
    """What a number as written may mean: 1,560.00 and 1.560,00 are 1560; 2.450.000 is 2450000; 1.99 is 1.99."""
    token = token.strip(".,")
    seps = [c for c in token if c in ".,"]
    try:
        if not seps:
            return {Decimal(token)}
        if len(set(seps)) == 2:
            last = max(token.rfind("."), token.rfind(","))
            whole, part = token[:last], token[last + 1 :]
            groups = re.split(r"[.,]", whole)
            if len(part) > 2 or any(len(g) != 3 for g in groups[1:]) or not 1 <= len(groups[0]) <= 3:
                return set()
            return {Decimal("".join(groups) + "." + part)}
        groups = re.split(r"[.,]", token)
        if len(groups) > 2:
            return (
                {Decimal("".join(groups))}
                if all(len(g) == 3 for g in groups[1:]) and len(groups[0]) <= 3
                else set()
            )
        whole, part = groups
        if len(part) == 3:
            return {Decimal(whole + part)}
        return {Decimal(f"{whole}.{part}")} if len(part) in (1, 2) else set()
    except InvalidOperation:
        return set()


def mask(text: str) -> str:
    """The text with each number of LONG_DIGITS digits or more, however it is spaced, shown by its last four digits:
    every other digit becomes MASK, and the spaces and dashes between them stay. Read with look-alike and invisible
    characters undone (`_plain`), so a number typed with full-width digits or a zero-width space in it is masked too.
    A text with no such number comes back exactly as it was."""
    plain = _plain(text)
    masked = _RUN.sub(_masked, plain)
    return text if masked == plain else masked


def long_numbers(text: str) -> list[str]:
    """The digits of each number of LONG_DIGITS digits or more in the text, however it is spaced, as `mask` finds
    them."""
    out = []
    for m in _RUN.finditer(_plain(text)):
        digits = "".join(c for c in m.group() if c.isdigit())
        if len(digits) >= LONG_DIGITS:
            out.append(digits)
    return out


def _masked(m: re.Match) -> str:
    run = m.group()
    if sum(c.isdigit() for c in run) < LONG_DIGITS:
        return run
    out, shown = [], 0
    for c in reversed(run):
        if c.isdigit():
            out.append(c if shown < SHOWN_DIGITS else MASK)
            shown += 1
        else:
            out.append(c)
    return "".join(reversed(out))


def _plain(text: str) -> str:
    """Look-alike and invisible characters undone, as the code screen reads them."""
    return "".join(c for c in unicodedata.normalize("NFKC", text) if unicodedata.category(c) != "Cf")


def _tokens(text: str) -> list[str]:
    return re.findall(r"\w+", unicodedata.normalize("NFKC", text).casefold())


def _spaces(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def _renumbered(r: Receipt, n: int) -> Receipt:
    return Receipt(n, r.message_id, r.sender, r.name, r.day, r.subject, r.text, r.words)


# What she remembers for a receipt: the owner's own notes from their corrections (domain/notes.py), found by her
# memory's search and kept only when the note's shop is in the email (services/corrections.py, `remembered`)

NOTES_A_RECEIPT = 3  # notes she is given for one receipt
NOTE_MAX = 400  # characters of one note's sentence, as notes.TEXT_MAX


@dataclass(frozen=True)
class Remembered:
    """One of the owner's notes, given with the receipt it may be about. `text` is the note's sentence, in which every
    word someone typed is in quotes (notes.text_of)."""

    number: int  # the receipt's, in its task
    note_id: str
    text: str


def _checked(receipts: Sequence[Receipt], remembered: Sequence[Remembered]) -> None:
    if not 1 <= len(receipts) <= BATCH_MAX or [r.number for r in receipts] != list(
        range(1, len(receipts) + 1)
    ):
        raise ValueError(f"a task holds 1 to {BATCH_MAX} receipts, numbered from 1")
    per = Counter(m.number for m in remembered)
    if any(not 1 <= n <= len(receipts) for n in per) or any(c > NOTES_A_RECEIPT for c in per.values()):
        raise ValueError(f"at most {NOTES_A_RECEIPT} notes for each receipt of the task")
    if any(not m.text or len(m.text) > NOTE_MAX for m in remembered):
        raise ValueError(f"a note's sentence is 1 to {NOTE_MAX} characters")


def opening(
    receipts: Sequence[Receipt], lines: Sequence[str], on: date, remembered: Sequence[Remembered] = ()
) -> str:
    """The first message of her task: today's date, the plan's line names and each receipt, quoted as data, and, only
    when there are any, the owner's notes, each with its receipt's number. With none it is as it was before her
    memory, word for word."""
    body: dict = {
        "today": on.isoformat(),
        "budget_lines": list(lines),
        "receipts": [
            {"number": r.number, "from": f"{r.name} <{r.sender}>", "day": r.day.isoformat(),
             "subject": r.subject, "text": r.text}
            for r in receipts
        ],
    }  # fmt: skip
    if remembered:
        body["owner_notes"] = [{"receipt": m.number, "note": m.text} for m in remembered]
    return json.dumps(body, ensure_ascii=False)


def to_json(
    receipts: Sequence[Receipt], lines: Sequence[str], on: date, remembered: Sequence[Remembered] = ()
) -> str:
    """What the main Sprite writes for the rehearsal: the screened receipts, the line names and the owner's notes for
    them, nothing else."""
    _checked(receipts, remembered)
    body: dict = {
        "on": on.isoformat(), "lines": list(lines),
        "receipts": [[r.number, r.message_id, r.sender, r.name, r.day.isoformat(), r.subject, r.text, r.words]
                     for r in receipts],
    }  # fmt: skip
    if remembered:
        body["notes"] = [[m.number, m.note_id, m.text] for m in remembered]
    return json.dumps(body, ensure_ascii=False)


def from_json(text: str) -> tuple[tuple[Receipt, ...], tuple[str, ...], date, tuple[Remembered, ...]]:
    j = json.loads(text)
    receipts = tuple(
        Receipt(n, i, s, name, date.fromisoformat(d), subject[:SUBJECT_MAX], cut(body), w)
        for n, i, s, name, d, subject, body, w in j["receipts"]
    )
    remembered = tuple(Remembered(int(n), str(i), str(t)) for n, i, t in j.get("notes", []))
    _checked(receipts, remembered)
    return receipts, tuple(j["lines"]), date.fromisoformat(j["on"]), remembered
