"""Her own records in the chat (Pim, Dec 28; build plan, Phase 9, task 4, part 3): her memory, each month's standing as
her morning run counted it, her last look-ahead and the email she searched for, as tabs she reads with the chat's
tools (`chat.py`). All of it is plain code: the main Sprite builds these tabs from owner.db and the mail module, she
reads them in her fork, and the main Sprite builds them again to check her reply.

They are tabs of a file of their own, `fleur` (`chat.RECORDS`), beside the budget sheet and the planner. So she reads
them with read_range, find_words, add_up and her code, and every number she shows from them is a cell plain code
wrote: a source the main Sprite checks against its own copy, as for the owner's sheets. Their layout is ours: they
are her records, not the owner's sheets (CLAUDE.md, Core principle). Her log of the owner's spending is already a tab,
`Fleur`, of the budget sheet, so it needs none here.

- **Memory** (`memory_tab`): her kept notes, newest first, in fixed fields, with the ones her memory's search found for
  the owner's message ranked. Notes come only from the owner's answers and corrections, their own words in the chat,
  the planner and counted outcomes (`notes.py`), never from an email.
- **Months** and **Lines** (`month_tabs`): each month's standing as her last run in it counted it from the budget
  sheet (`standing.py`, `site_copy.py`): in budget, over or unsure, and each line's amount a month, what was spent and
  what is left, which plain code works out.
- **Coming** (`coming_tab`): her last look-ahead's planner entries coming with no budget line, each with plain code's
  suggested amount and what it rests on.
- **Mail found** (`mail_tab`): the email the main Sprite found for her searches, one row each: the day it came, the
  sender's name, its subject, a short quote, its total when a word such as "Total" comes right before an amount, and
  each amount written in it with a currency mark (`total_in`, `amounts_in`). She never holds the
  mailbox: she asks for up to SEARCHES_MAX searches (`MailAsk`), which ends that part of her turn, and the main Sprite
  searches, screens and masks, then starts her again on a fresh fork with this tab. An email that holds a one-time
  code, a password reset or a full card or account number is held back, counted and never shown (`receipts.screen`),
  every other long number is masked to its last four, and links are taken out.

No address, no Gmail ID and no note ID reaches her fork. Text in an email was written by whoever sent it: it reaches
her as quoted data in cells, never as instructions.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal

from . import notes, receipts
from .chat import RECORD_CELLS_MAX, RECORDS, Tab, number
from .planner import cell_name
from .receipts import MANILA

MEMORY_TAB, MONTHS_TAB, LINES_TAB, COMING_TAB, MAIL_TAB = "Memory", "Months", "Lines", "Coming", "Mail found"
TABS = (MEMORY_TAB, MONTHS_TAB, LINES_TAB, COMING_TAB, MAIL_TAB)
NOTES_SHOWN = 300  # her newest kept notes
FOUND_NOTES = 5  # notes her memory's search finds for the message, in each namespace
MONTHS_SHOWN = 3  # months of standing, the latest first
QUOTE_HEAD, QUOTE_TAIL = 250, 450  # characters of an email's text she is shown, from its start and its end
AMOUNTS_SHOWN = 8  # amounts with a currency mark found in one email, in the order they are written
NAME_MAX, SUBJECT_MAX = 60, 120

KIND_WORDS = {
    "planner_entry": "planner entry",
    "shop_line": "a shop's line",
    "shop_amount": "a payment's amount",
    "line_amount": "a line's amount",
    "month_end": "how a month ended",
    "owner_said": "what you told me",
}
SOURCE_WORDS = {
    "answer": "your answer",
    "chat": "your chat",
    "correction": "your correction",
    "outcome": "counted at a month's end",
    "planner": "your planner",
}
VERDICT_WORDS = {"in_budget": "in budget", "over": "over budget", "unsure": "unsure: a cell couldn't be read"}
BASIS_WORDS = {
    "past": "what similar entries cost before",
    "typed": "the price typed in your planner",
    "none": "nothing to go on",
}
MEMORY_HEADING = ("Kind", "About", "Note", "Was", "Now", "Line", "Planned", "Spent", "Why", "Made on", "From",
                  "Found for this message")  # fmt: skip
MONTHS_HEADING = ("Month", "Standing", "Pay", "Spent on no line", "Cells unread", "Counted on")
LINES_HEADING = ("Month", "Line", "A month", "Spent", "Left")
COMING_HEADING = ("Entry", "First day", "Last day", "Suggested", "Based on", "Looked on")
MAIL_HEADING = (
    "Search",
    "Day",
    "From",
    "Subject",
    "Quote",
    "Total",
    *(f"Amount {n}" for n in range(1, AMOUNTS_SHOWN + 1)),
)


def _pesos(centavos: int | None, currency: str = "PHP") -> str:
    if centavos is None:
        return ""
    value = Decimal(centavos) / 100
    return number(value, True) if currency == "PHP" else f"{currency} {number(value, False)}"


def _tab(name: str, heading: Sequence[str], rows: Sequence[Sequence[str]]) -> Tab:
    """A tab of hers: the heading in row 1, then each row, with only the cells that hold something, as the owner's
    tabs are read. Text is masked and held back as any typed text going to her task is (`notes.shown`)."""
    cells: dict[str, str] = {}
    cols = len(heading)
    for r, row in enumerate([list(heading), *rows]):
        for c, value in enumerate(row[:cols]):
            text = " ".join(str(value).split())
            if text:
                cells[cell_name(r, c)] = notes.shown(text)
    return Tab(RECORDS, name, cells, {}, len(rows) + 1, cols, False)


# Her memory


@dataclass(frozen=True)
class Found:
    """A note her memory's search found for the owner's message, by ID, and its rank, best first from 1."""

    id: str
    rank: int


def memory_tab(kept: Sequence[notes.Note], found: Sequence[Found] = ()) -> Tab:
    """Her kept notes, the ones found for the message first by rank, then the newest, up to NOTES_SHOWN."""
    ranks = {f.id: f.rank for f in found}
    order = sorted(kept, key=lambda n: (ranks.get(n.id, NOTES_SHOWN + 1), -n.made_at.timestamp(), n.id))
    rows = []
    for n in order[:NOTES_SHOWN]:
        f = n.fields
        was = now = line = planned = spent = why = ""
        match f:
            case notes.PlannerEntry():
                if f.low is not None and f.high is not None:
                    planned = _pesos(f.low) if f.low == f.high else f"{_pesos(f.low)} to {_pesos(f.high)}"
            case notes.ShopLine():
                line, was, why = f.line, f.was or "", f.why
            case notes.ShopAmount():
                was, now, why = _pesos(f.was, f.currency), _pesos(f.now, f.currency), f.why
            case notes.LineAmount():
                was, now, why = _pesos(f.was), _pesos(f.now), f.why
            case notes.MonthEnd():
                planned, spent = _pesos(f.planned), _pesos(f.spent)
        rows.append([
            KIND_WORDS.get(n.kind, n.kind), n.subject, notes.text_of(n), was, now, line, planned, spent, why,
            n.made_at.astimezone(MANILA).date().isoformat(), SOURCE_WORDS.get(n.source, ""),
            str(ranks[n.id]) if n.id in ranks else "",
        ])  # fmt: skip
    return _tab(MEMORY_TAB, MEMORY_HEADING, rows)


# Each month's standing, and her last look-ahead


@dataclass(frozen=True)
class Line:
    name: str
    budget: int  # centavos a month
    spent: int  # centavos this month


@dataclass(frozen=True)
class Month:
    """A month as her run kept it for her site (`Standings`): amounts in centavos."""

    month: date  # its first day
    counted_at: datetime
    verdict: str
    pay: int | None
    no_line: int
    problems: int
    lines: tuple[Line, ...]


def month_tabs(months: Sequence[Month]) -> tuple[Tab, Tab]:
    """Months and Lines, the latest month first. What is left on a line is its amount less what was spent, below
    zero when it is over."""
    head, lines = [], []
    for m in months[:MONTHS_SHOWN]:
        name = f"{m.month:%B %Y}"
        head.append([name, VERDICT_WORDS.get(m.verdict, m.verdict), _pesos(m.pay), _pesos(m.no_line),
                     str(m.problems), m.counted_at.astimezone(MANILA).date().isoformat()])  # fmt: skip
        lines += [
            [name, x.name, _pesos(x.budget), _pesos(x.spent), _pesos(x.budget - x.spent)] for x in m.lines
        ]
    return _tab(MONTHS_TAB, MONTHS_HEADING, head), _tab(LINES_TAB, LINES_HEADING, lines)


@dataclass(frozen=True)
class Cost:
    title: str
    first: date
    last: date
    centavos: int | None
    basis: str


def coming_tab(day: date | None, costs: Sequence[Cost]) -> Tab:
    """Her last look-ahead's costs with no line, soonest first, each with the day it looked."""
    looked = "" if day is None else day.isoformat()
    rows = [
        [
            c.title,
            c.first.isoformat(),
            c.last.isoformat(),
            _pesos(c.centavos),
            BASIS_WORDS.get(c.basis, ""),
            looked,
        ]
        for c in costs
    ]
    return _tab(COMING_TAB, COMING_HEADING, rows)


# Her mail


_URL = re.compile(r"(?:https?://|www\.)\S+|\b[\w.+-]+@[\w-]+(?:\.[\w-]+)+", re.IGNORECASE)
_NUMBER = r"\d{1,3}(?:,\d{3})+(?:\.\d{1,2})?|\d+(?:\.\d{1,2})?"


def quote(text: str) -> str:
    """An email's text as she is shown it: links and addresses taken out, on one line, its start and its end."""
    text = " ".join(_URL.sub("[link]", text).split())
    if len(text) <= QUOTE_HEAD + QUOTE_TAIL:
        return text
    head, tail = text[:QUOTE_HEAD], text[-QUOTE_TAIL:]
    return f"{head.rsplit(' ', 1)[0]} […] {tail.split(' ', 1)[-1]}"


_TOTAL = re.compile(r"(?:total|amount (?:due|paid)|you paid)\W{0,20}$", re.IGNORECASE)


def _amounts(text: str) -> list[tuple[int, str, bool]]:
    """Each amount written beside a currency mark, in the order written: where it starts, as plain code writes it
    (₱1,250 for pesos, USD 12.5 for another currency) and whether the words just before it say it is the total. The
    mark comes before the number (₱450, PHP 1,250.00) or after it (300 pesos, 12.50 USD), but never between two
    numbers, so "x3 ₱170" is ₱170 alone. A masked number never matches, as its digits but the last four are gone, and
    neither does a part of a longer number."""
    found: dict[int, tuple[str, bool]] = {}
    for currency, mark in receipts.MARKS.items():
        pattern = re.compile(
            rf"(?:(?:{mark})\s?({_NUMBER})(?![\d,.]*\d))|(?:(?<![\d.,])({_NUMBER})\s?(?:{mark})(?!\s?\d))"
        )
        for m in pattern.finditer(text):
            try:
                value = Decimal((m[1] or m[2]).replace(",", ""))
            except ArithmeticError:
                continue
            if value <= 0 or value > receipts.AMOUNT_MAX or m.start() in found:
                continue
            shown = number(value, True) if currency == "PHP" else f"{currency} {number(value, False)}"
            found[m.start()] = (shown, bool(_TOTAL.search(text[max(0, m.start() - 40) : m.start()])))
    return [(at, shown, total) for at, (shown, total) in sorted(found.items())]


def amounts_in(text: str) -> list[str]:
    """The amounts written in a text beside a currency mark, in the order written, at most AMOUNTS_SHOWN."""
    return [shown for _, shown, _ in _amounts(text)][:AMOUNTS_SHOWN]


def total_in(text: str) -> str:
    """The last amount written right after a word such as "Total" or "Amount paid", or nothing when none is."""
    return next((shown for _, shown, total in reversed(_amounts(text)) if total), "")


@dataclass(frozen=True)
class Email:
    """One email found, as she may see it: which search found it, the day it came in Manila, the sender's name (never
    the address), the subject and its text, each masked."""

    search: int  # from 1
    day: date
    name: str
    subject: str
    text: str


def _plain(text: str) -> str:
    """A sender's name or a subject as she sees it: masked, with any link or address in it taken out, as in a quote."""
    return " ".join(_URL.sub("[link]", receipts.mask(text)).split())


def emails(found: Sequence[tuple[int, receipts.Receipt]]) -> list[Email]:
    """Screened emails (`receipts.screen`) as she sees them, each once, by the first search that found it."""
    out, seen = [], set()
    for search, r in found:
        if r.message_id in seen:
            continue
        seen.add(r.message_id)
        out.append(Email(search, r.day, _plain(r.name)[:NAME_MAX], _plain(r.subject)[:SUBJECT_MAX],
                         receipts.mask(r.text)))  # fmt: skip
    return out


def mail_tab(found: Sequence[Email]) -> Tab:
    rows = []
    for e in found:
        rows.append([str(e.search), e.day.isoformat(), e.name, e.subject, quote(e.text), total_in(e.text),
                     *amounts_in(e.text)])  # fmt: skip
    return _tab(MAIL_TAB, MAIL_HEADING, rows)


def records(*tabs: Tab) -> tuple[Tab, ...]:
    """Her records for a turn, in the order given, leaving out an empty tab. Each is capped above, so together they
    stay within chat.RECORD_CELLS_MAX; a turn that would be over it is refused rather than cut."""
    kept = tuple(t for t in tabs if t.rows > 1)
    if sum(len(t.cells) for t in kept) > RECORD_CELLS_MAX:
        raise ValueError("Fleur's records are larger than a turn holds")
    return kept
