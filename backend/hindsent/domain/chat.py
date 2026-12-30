"""A chat with Fleur (Pim, Dec 28: "i chat, fleur reads gsheet/gmail related to my prompt... then it returns a
response based on its analysis"). Everything here is plain code: what she may read, her read-only tools, the check of
her reply and how it is shown. Her step is in `services/rehearsal.py`, the turn on the main Sprite in
`services/chat.py`.

- **What she may read** (`workbook`): every tab of the budget sheet and of the planner, whatever its layout, by its
  cells as the owner sees them, with the formulas of the cells worked out from others. No map, no template and no tab
  name is needed (CLAUDE.md, Core principle). A cell that looks like a password, a PIN or a code, or holds a number of
  9 digits or more, is held back, as are the cells right of and under a word like "password" (`sheetmap.secret`), so
  it never reaches her.
- **What she starts with** (`opening`): the owner's message, today's date, the chat so far, and a sketch of each tab:
  its name, its size, its first rows and the other tabs its formulas read. Nothing else reaches her until she asks.
- **Her tools**: read a range of any tab, find words across every tab, add up a range (plain code's sum), and run her
  own code on the tabs (`workings`: a small Python that plain code walks itself, where every number remembers the
  cells it came from). Each result is numbered. None writes, sends or moves anything.
- **A card** (`suggest_change`): a change to the plan she suggests, as the lines' exact names and their new monthly
  amounts, checked here against the plan lines she was given (`PlanLines`, read by the owner's confirmed map). It is
  never words of hers: the main Sprite makes a proposal of it against the plan tab as it is then, which waits for the
  owner's yes on a card beside her reply, and only the worker applies it, after that yes (`services/apply.py`). One
  card a turn, as one proposal waits at a time.
- **What the owner tells her they paid** (`log_expense`), and **what they tell her to remember** (`remember`): each
  amount one they wrote in this message, and each word of a shop, a thing or a note their own words in it, so nothing
  from a cell, an email or an earlier message is ever logged or kept. Plain code can't tell a payment or a wish from a
  question, so nothing is written or kept until the owner presses "Log it" or "Remember it" under her reply.
- **Her reply** (`Reply`): her own words, where every number is a marker, `[[1]]`, pointing at one of the sources she
  names: a cell of a range she read, a cell she found, plain code's sum or count, or a value her code showed. A digit anywhere else is refused,
  apart from a date written with its month's name, and so are number words past ten, links, addresses and markers
  that point nowhere (`check`). So a number she shows is always one plain code copied from the sheet or worked out,
  and a "call 0917..." or "pay ₱8,000" written in a cell can't become a claim of hers.
- **How it is shown** (`render`): her words with each marker replaced by the value plain code read, and for each value
  where it came from, which the site words with Fleur's templates (`fleur.chat_source`).

Text from the sheets is the owner's, or written by whoever can edit them: it reaches her as quoted data, and is shown on
the site as text.
"""

import json
import re
import unicodedata
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass, field
from datetime import UTC, date, datetime, time
from decimal import Decimal, InvalidOperation
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from . import chat_mail, logbook, notes, proposal, receipts, sheet_edit, sheetmap, workings
from .planner import cell_name, read_amount

File = Literal["budget", "planner", "fleur"]
FILES: tuple[File, ...] = ("budget", "planner")  # the owner's two sheets, read through Sheets
RECORDS: File = "fleur"  # her own records, as tabs plain code builds on the main Sprite (`chat_records.py`)
TABS_MAX = 60  # tabs of one file she is shown, as Sheets is read (mail.TABS_MAX)
ROWS_MAX = 2_000  # rows of a tab
COLS_MAX = 52  # columns, A to AZ
CELLS_MAX = 40_000  # cells holding anything, in both files together
RECORD_CELLS_MAX = 8_000  # cells of her own records (`chat_records.CELLS_MAX`)
CELL_TEXT = 200  # characters of a cell
FORMULA_TEXT = 200  # characters of a formula
SKETCH_ROWS, SKETCH_COLS, SKETCH_TEXT = 3, 8, 40  # of each tab, in her first message
READ_MAX = 400  # cells in one range she reads
ADD_MAX = 2_000  # cells in one range plain code adds up
FOUND_MAX = 50  # cells one search hands her
RESULTS_MAX = 24  # tool results in one turn
WORDS_MAX = 60  # characters she searches for
MESSAGE_MAX = 500  # characters of the owner's message
HISTORY_MAX = 5  # earlier turns she is shown: the last 10 messages, the owner's and hers
HISTORY_TEXT = 600  # characters of each of them
REPLY_MAX = 1_500  # characters of her words
SOURCES_MAX = 20
HELD = sheetmap.HELD
TAB_NAME_MAX = 100
CARD_LINES = 10  # lines one card changes
LOG_MAX = 5  # expenses one turn logs
LOG_DAYS = 31  # how far back an expense she logs from the chat may be paid, today counted as 0
REMEMBER_MAX = 3  # notes one turn keeps of what the owner says
PLAN_LINES_MAX = 200  # lines of the plan she is shown, as budget.MAX_ROWS

_RANGE = re.compile(r"^([A-Z]{1,2})([1-9][0-9]{0,4})(?::([A-Z]{1,2})([1-9][0-9]{0,4}))?$")
_CELL = r"^[A-Z]{1,2}[1-9][0-9]{0,4}$"


class Refused(ValueError):
    """Why a tool call or a reply is refused, in our words, field names and places only, never text from a sheet."""


def message(text: str) -> str | None:
    """The owner's message as it is kept and sent to her: one line of plain text, cut to MESSAGE_MAX, with each number
    of 9 digits or more masked to its last four. None when it is empty or still holds a code, a password or a PIN,
    which never goes to her task or to Claude."""
    plain = notes.plain(text, MESSAGE_MAX)
    if not plain:
        return None
    masked = receipts.mask(plain)
    return None if notes.sensitive(masked) else masked


# What she may read


@dataclass(frozen=True)
class Tab:
    file: File
    name: str
    cells: dict[str, str]  # place to text as the owner sees it, in reading order; HELD for a cell held back
    formulas: dict[str, str]  # the cells worked out from other cells, as typed
    rows: int  # how far it reaches, by its cells that hold anything
    cols: int
    cut: bool  # some of it was beyond what she is shown


@dataclass(frozen=True)
class Workbook:
    tabs: tuple[Tab, ...]

    def tab(self, file: str, name: str) -> Tab | None:
        return next((t for t in self.tabs if t.file == file and t.name == name), None)


Read = Sequence[
    tuple[str, Sequence[Sequence[object]], Sequence[Sequence[object]]]
]  # (name, as shown, as typed)


def _text(value: object) -> str:
    return "" if value is None else str(value).strip()


def workbook(files: Mapping[str, Read]) -> Workbook:
    """What she may read of both files: each tab in its file's order, with the cells held back that `sheetmap` holds
    back, within the limits above. The same tabs give the same workbook, so the main Sprite can check her reply against
    what she read."""
    out, left = [], CELLS_MAX
    for file in FILES:
        for name, shown, typed in list(files.get(file, ()))[:TABS_MAX]:
            cells: dict[str, str] = {}
            formulas: dict[str, str] = {}
            cut, rows, cols = len(shown) > ROWS_MAX, 0, 0
            beside = {
                (r + dr, c + dc)
                for r, row in enumerate(shown[:ROWS_MAX])
                for c, value in enumerate(row[:COLS_MAX])
                if sheetmap.label(_text(value))
                for dr, dc in ((0, 1), (1, 0))
            }
            for r, row in enumerate(shown[:ROWS_MAX]):
                cut |= len(row) > COLS_MAX and any(_text(v) for v in row[COLS_MAX:])
                for c, value in enumerate(row[:COLS_MAX]):
                    text = _text(value)
                    if not text:
                        continue
                    if left == 0:
                        cut = True
                        break
                    place = cell_name(r, c)
                    held = (r, c) in beside or sheetmap.secret(text)
                    cells[place] = HELD if held else text[:CELL_TEXT]
                    typed_text = sheetmap.at(typed, place)
                    if not held and sheetmap.worked_out(typed_text) and not sheetmap.secret(typed_text):
                        formulas[place] = typed_text[:FORMULA_TEXT]
                    rows, cols, left = max(rows, r + 1), max(cols, c + 1), left - 1
            out.append(Tab(file, name[:TAB_NAME_MAX], cells, formulas, rows, cols, cut))
    return Workbook(tuple(out))


_OTHER_TAB = re.compile(r"'((?:[^']|'')+)'!|(?<![A-Za-z0-9_.'])([A-Za-z_][A-Za-z0-9_]*)!")


def reads_tabs(tab: Tab, names: Sequence[str]) -> list[str]:
    """The other tabs of its file that its formulas read, by name, in the file's order."""
    found = set()
    for formula in tab.formulas.values():
        for m in _OTHER_TAB.finditer(formula):
            found.add(m[1].replace("''", "'") if m[1] is not None else m[2])
    return [n for n in names if n in found and n != tab.name]


# What travels to her fork, and her first message


@dataclass(frozen=True)
class PlanLine:
    """A line of the owner's plan as plain code read it: its name, what it gets a month, and the one cell that holds
    that amount in the plan tab."""

    name: str
    monthly: Decimal
    cell: str


@dataclass(frozen=True)
class PlanLines:
    """The plan's lines a card may change: those whose month is one cell of the plan tab."""

    tab: str
    lines: tuple[PlanLine, ...]


@dataclass(frozen=True)
class Turn:
    """One turn as she is given it: today, the owner's message, the chat so far (the owner's words and hers, as the
    site showed them) and the workbook, with the plan's lines a card may change, or None when there is no plan she
    may suggest a change to."""

    on: date
    message: str
    history: tuple[tuple[str, str], ...]
    book: Workbook
    mail: chat_mail.Mail = chat_mail.NO_MAIL  # whether she may search the mailbox, and what was found
    plan: PlanLines | None = None


def _plan_json(plan: PlanLines | None) -> dict | None:
    return (
        None
        if plan is None
        else {"tab": plan.tab, "lines": [[x.name, str(x.monthly), x.cell] for x in plan.lines]}
    )


def _plan_from(j: object) -> PlanLines | None:
    if j is None:
        return None
    lines = tuple(PlanLine(str(n), Decimal(str(m)), str(c)) for n, m, c in j["lines"])
    if not all(re.fullmatch(_CELL, x.cell) and x.monthly.is_finite() for x in lines):
        raise ValueError("not a plan Fleur is shown")
    return PlanLines(str(j["tab"])[:TAB_NAME_MAX], lines[:PLAN_LINES_MAX])


def to_json(turn: Turn) -> str:
    return json.dumps(
        {"on": turn.on.isoformat(), "message": turn.message, "history": [list(h) for h in turn.history],
         "tabs": [{"file": t.file, "name": t.name, "cells": t.cells, "formulas": t.formulas, "rows": t.rows,
                   "cols": t.cols, "cut": t.cut} for t in turn.book.tabs],
         "mail": chat_mail.to_json(turn.mail), "plan": _plan_json(turn.plan)},
        ensure_ascii=False,
    )  # fmt: skip


def from_json(text: str) -> Turn:
    j = json.loads(text)
    tabs = tuple(
        Tab(t["file"], str(t["name"]), {str(k): str(v) for k, v in t["cells"].items()},
            {str(k): str(v) for k, v in t["formulas"].items()}, int(t["rows"]), int(t["cols"]), bool(t["cut"]))
        for t in j["tabs"]
    )  # fmt: skip
    if (
        any(t.file not in (*FILES, RECORDS) for t in tabs)
        or sum(len(t.cells) for t in tabs if t.file != RECORDS) > CELLS_MAX
        or sum(len(t.cells) for t in tabs if t.file == RECORDS) > RECORD_CELLS_MAX
    ):
        raise ValueError("not a workbook Fleur is shown")
    history = tuple((str(a), str(b)) for a, b in j["history"])[-HISTORY_MAX:]
    return Turn(date.fromisoformat(j["on"]), str(j["message"])[:MESSAGE_MAX], history, Workbook(tabs),
                chat_mail.from_json(j.get("mail")), _plan_from(j.get("plan")))  # fmt: skip


def _size(tab: Tab) -> str:
    return f"{tab.rows} rows by {tab.cols} columns, {len(tab.cells)} cells holding something"


def opening(turn: Turn) -> str:
    """Her first message: the owner's message, the date, the chat so far and a sketch of every tab."""
    files = []
    for file in (*FILES, RECORDS):
        tabs = [t for t in turn.book.tabs if t.file == file]
        if file == RECORDS and not tabs:
            continue
        names = [t.name for t in tabs]
        sketch = []
        for t in tabs:
            first = {p: v[:SKETCH_TEXT] for p, v in t.cells.items()
                     if sheetmap.place(p)[0] < SKETCH_ROWS and sheetmap.place(p)[1] < SKETCH_COLS}  # fmt: skip
            sketch.append(
                {"tab": t.name, "size": _size(t), "first_rows": first, "reads_tabs": reads_tabs(t, names)}
                | ({"cut": "part of this tab is beyond what you can read"} if t.cut else {})
                | ({"holds": RECORDS_ABOUT[t.name]} if file == RECORDS and t.name in RECORDS_ABOUT else {})
            )
        files.append({"file": file, "tabs": sketch})
    return json.dumps(
        {"today": turn.on.isoformat(), "message": turn.message,
         "earlier": [{"owner": a[:HISTORY_TEXT], "fleur": b[:HISTORY_TEXT]} for a, b in turn.history],
         "files": files, "mail": _mail(turn.mail),
         "plan": "none: there is no plan you may suggest a change to now" if turn.plan is None else
                 {"tab": turn.plan.tab, "lines": [{"line": x.name, "monthly": number(x.monthly, True), "cell": x.cell}
                                                  for x in turn.plan.lines]}},
        ensure_ascii=False,
    )  # fmt: skip


# What each tab of her records holds, as her first message says it (`chat_records.py` builds them)
RECORDS_ABOUT = {
    "Memory": "your notes, each in fixed fields: first the ones your memory's search found for this message, ranked in "
    "the last column, then the newest",
    "Months": "each month's standing as your morning run last counted it from their budget sheet",
    "Lines": "each budget line of those months: what it gets a month, what was spent on it and what is left",
    "Coming": "your last look-ahead: planner entries coming with no budget line, each with plain code's suggested "
    "amount and what it rests on",
    "Mail found": "the email plain code found for your searches, one row each: its total, when a word such as Total "
    "comes right before one, and each amount written in it, in order",
}


def _mail(mail: chat_mail.Mail) -> dict:
    """What her first message says of the mailbox: whether she may search it, or what her searches found."""
    if mail.searched:
        return {"searched": [s.model_dump(mode="json", exclude_none=True) for s in mail.searched],
                "found": mail.found, "held_back": mail.held,
                "note": "you searched once this turn: what was found is the Mail found tab of the fleur file, and an "
                        "email holding a code or a full card or account number was held back and isn't shown"}  # fmt: skip
    if mail.ready:
        return {"can_search": True}
    return {"can_search": False, "note": "their mailbox isn't connected to the chat"}


# Her tools


class _Fixed(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ReadRange(_Fixed):
    file: File
    tab: str = Field(min_length=1, max_length=TAB_NAME_MAX)
    range: str = Field(pattern=r"^[A-Z]{1,2}[1-9][0-9]{0,4}(:[A-Z]{1,2}[1-9][0-9]{0,4})?$")


class FindWords(_Fixed):
    words: str = Field(min_length=1, max_length=WORDS_MAX)
    file: File | None = None


class RunCode(_Fixed):
    code: str = Field(min_length=1, max_length=workings.CODE_MAX)


class AddUp(_Fixed):
    file: File
    tab: str = Field(min_length=1, max_length=TAB_NAME_MAX)
    range: str = Field(pattern=r"^[A-Z]{1,2}[1-9][0-9]{0,4}(:[A-Z]{1,2}[1-9][0-9]{0,4})?$")
    money: bool  # whether these are amounts of money, so the sum is shown in pesos


class Change(_Fixed):
    line: str = Field(min_length=1, max_length=proposal.TEXT_MAX)
    monthly: str = Field(pattern=r"^[0-9]{1,8}(\.[0-9]{1,2})?$")


class SuggestChange(_Fixed):
    changes: list[Change] = Field(min_length=1, max_length=CARD_LINES)


class OneEdit(_Fixed):
    do: Literal["set", "insert_rows", "delete_rows", "add_tab"]
    file: Literal["budget", "planner"]
    tab: str = Field(min_length=1, max_length=sheet_edit.TAB_MAX)
    range: str = Field("", max_length=12)  # set: the cells, as B5 or B5:D9
    row: int = Field(
        0, ge=0, le=sheet_edit.ROWS_LIMIT
    )  # insert_rows: the first new row; delete_rows: the first gone
    count: int = Field(0, ge=0, le=sheet_edit.ROWS_MAX)  # delete_rows: how many rows
    values: list[list[str]] = Field(default_factory=list, max_length=sheet_edit.SET_MAX)


class EditSheet(_Fixed):
    edits: list[OneEdit] = Field(min_length=1, max_length=sheet_edit.EDITS_MAX)


class Spent(_Fixed):
    day: str = Field(pattern=r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")
    shop: str = Field(min_length=1, max_length=receipts.SHOP_MAX)
    what: str = Field("", max_length=receipts.WHAT_MAX)
    amount: str = Field(pattern=r"^[0-9]{1,8}(\.[0-9]{1,2})?$")
    line: str = Field("", max_length=logbook.LINE_MAX)


class LogExpense(_Fixed):
    expenses: list[Spent] = Field(min_length=1, max_length=LOG_MAX)


class Said(_Fixed):
    about: str = Field(min_length=1, max_length=notes.SUBJECT_MAX)
    said: str = Field(min_length=1, max_length=notes.SAID_MAX)


class Remember(_Fixed):
    notes: list[Said] = Field(min_length=1, max_length=REMEMBER_MAX)


@dataclass(frozen=True)
class Kept:
    """Something the owner told her to remember in this turn's message, as plain code checked it: what it is about and
    what they said, both their own words, quoted from that message."""

    about: str
    said: str

    def note(self, source: str, now: datetime) -> notes.Note:
        """As a note of hers, from `source`, the turn's ID and its number. Raises notes.NotANote, or notes.Held."""
        return notes.make("owner_said", self.about, {"said": self.said}, "chat", source, now)

    def to_json(self) -> dict[str, str]:
        return {"about": self.about, "said": self.said}

    @staticmethod
    def from_json(j: object) -> "Kept":
        """One as her reply keeps it. Raises ValueError, or notes.NotANote, unless it is one she could have made."""
        if (
            not isinstance(j, dict)
            or set(j) != {"about", "said"}
            or not all(isinstance(v, str) for v in j.values())
        ):
            raise ValueError("not a note Fleur could keep")
        out = Kept(j["about"], j["said"])
        out.note("ct_0:1", datetime.now(UTC))  # every rule of a note
        return out


@dataclass(frozen=True)
class Logged:
    """An expense the owner told her of in this turn's message, as plain code checked it: the day, the shop and what
    it was as the owner wrote them, the amount in pesos as they wrote it, and the plan's line or "" for none."""

    day: date
    shop: str
    what: str
    amount: Decimal
    line: str

    def row(self, source: str) -> logbook.LogRow:
        """As a row of her log, from `source`, the turn's ID and its number: a payment in pesos."""
        return logbook.LogRow(self.day, self.shop, self.what, self.amount, receipts.HOME, self.amount, self.line,
                              source)  # fmt: skip

    def to_json(self) -> dict[str, str]:
        return {"day": self.day.isoformat(), "shop": self.shop, "what": self.what,
                "amount": format(self.amount, "f"), "line": self.line}  # fmt: skip

    @staticmethod
    def from_json(j: object) -> "Logged":
        """One as her reply keeps it. Raises ValueError, or logbook.NotARow, unless it is one she could have made."""
        if not isinstance(j, dict) or set(j) != {"day", "shop", "what", "amount", "line"}:
            raise ValueError("not an expense Fleur could log")
        if not all(isinstance(j[k], str) for k in j) or not _AMOUNT.fullmatch(j["amount"]):
            raise ValueError("not an expense Fleur could log")
        out = Logged(date.fromisoformat(j["day"]), j["shop"], j["what"], Decimal(j["amount"]), j["line"])
        out.row("ct_0:1")  # every rule of a row of her log
        return out


_AMOUNT = re.compile(r"[0-9]{1,8}(\.[0-9]{1,2})?")


@dataclass
class Result:
    n: int
    kind: Literal["cells", "found", "sum", "code", "card", "edit", "log", "remember"]
    file: str = ""
    tab: str = ""
    range: str = ""
    cells: dict[str, str] = field(default_factory=dict)  # a range read: its cells she was shown
    found: list[tuple[str, str, str, str]] = field(default_factory=list)  # (file, tab, cell, text)
    count: int = 0
    total: Decimal = Decimal(0)
    money: bool = False
    shown: list[workings.Shown] = field(default_factory=list)  # what her code showed, in order
    code: str = ""
    card: list[tuple[str, str]] = field(default_factory=list)  # a card's changes: (line, new monthly amount)
    edits: list[sheet_edit.Edit] = field(
        default_factory=list
    )  # an edit card's edits, as plain code read them
    log: list[Logged] = field(default_factory=list)  # what the owner told her they paid, to log
    remember: list[Kept] = field(default_factory=list)  # what the owner told her to remember, to keep


@dataclass
class Session:
    turn: Turn
    results: list[Result] = field(default_factory=list)
    calls: list[list] = field(
        default_factory=list
    )  # [name, what she gave], in order, to replay on the main Sprite

    def add(self, result: Result) -> Result:
        if len(self.results) >= RESULTS_MAX:
            raise Refused(f"At most {RESULTS_MAX} results in one turn. Answer with what you have.")
        self.results.append(result)
        return result


def bounds(text: str) -> tuple[int, int, int, int]:
    """A range as its first row, first column, last row and last column, from 0."""
    m = _RANGE.fullmatch(text)
    if m is None:
        raise Refused("range: write it as A1 or A1:D20.")
    r0, c0 = sheetmap.place(m[1] + m[2])
    r1, c1 = sheetmap.place((m[3] or m[1]) + (m[4] or m[2]))
    if r1 < r0 or c1 < c0:
        raise Refused("range: its first cell is the top left one, its second the bottom right one.")
    return r0, c0, r1, c1


def _tab(s: Session, file: str, name: str) -> Tab:
    tab = s.turn.book.tab(file, name)
    if tab is None:
        raise Refused("tab: there is no tab of that name in that file. The names are in the first message.")
    return tab


def _within(tab: Tab, r0: int, c0: int, r1: int, c1: int) -> dict[str, str]:
    return {
        p: v for p, v in tab.cells.items()
        if r0 <= (rc := sheetmap.place(p))[0] <= r1 and c0 <= rc[1] <= c1
    }  # fmt: skip


def read_range(s: Session, asked: ReadRange) -> str:
    tab = _tab(s, asked.file, asked.tab)
    r0, c0, r1, c1 = bounds(asked.range)
    if (r1 - r0 + 1) * (c1 - c0 + 1) > READ_MAX:
        raise Refused(f"range: at most {READ_MAX} cells at a time. Read a smaller range.")
    cells = _within(tab, r0, c0, r1, c1)
    r = s.add(Result(len(s.results) + 1, "cells", tab.file, tab.name, asked.range, cells))
    worked = {p: f for p, f in tab.formulas.items() if p in cells}
    return json.dumps(
        {"result": r.n, "file": tab.file, "tab": tab.name, "range": asked.range, "cells": cells}
        | ({"worked_out_from": worked} if worked else {})
        | ({"note": "nothing in this range holds anything"} if not cells else {}),
        ensure_ascii=False,
    )


def _plain(text: str) -> str:
    return unicodedata.normalize("NFKC", text).casefold()


def find_words(s: Session, asked: FindWords) -> str:
    words = _plain(asked.words).split()
    if not words:
        raise Refused("words: give at least one word to look for.")
    hits = [
        (t.file, t.name, p, v)
        for t in s.turn.book.tabs if asked.file in (None, t.file)
        for p, v in t.cells.items() if v != HELD and all(w in _plain(v) for w in words)
    ]  # fmt: skip
    r = s.add(Result(len(s.results) + 1, "found", found=hits[:FOUND_MAX]))
    return json.dumps(
        {"result": r.n, "found": [{"hit": i, "file": f, "tab": t, "cell": p, "text": v}
                                  for i, (f, t, p, v) in enumerate(r.found, 1)],
         "more": max(0, len(hits) - FOUND_MAX)},
        ensure_ascii=False,
    )  # fmt: skip


_NUMBER = re.compile(
    r"^(?P<neg>[-−(])?\s*(?:₱|PHP|Php|php|P)?\s*(?P<num>\d{1,3}(?:,\d{3})+|\d+)(?P<dec>\.\d+)?\)?$"
)


def amount(text: str) -> Decimal | None:
    """A cell's text as an exact number: 1500, 1,500.50, ₱1,500, P1500, -250, (250), 1.5k, or one of them in square
    brackets, as a planner writes a price ([1.5k]). A range such as 2-3k, an about such as ~500, a percent, a date or
    words beside the amount ("Rent [12k]") is not one."""
    text = text.strip()
    if len(text) > 2 and text[0] == "[" and text[-1] == "]":
        text = text[1:-1].strip()
    m = _NUMBER.fullmatch(text)
    if m:
        try:
            value = Decimal(m["num"].replace(",", "") + (m["dec"] or ""))
        except InvalidOperation:
            return None
        if len(m["num"].replace(",", "")) > 15:
            return None
        return -value if m["neg"] else value
    price = read_amount(text)
    if price is not None and price.low == price.high and not price.guess:
        return price.low
    return None


def price_range(text: str) -> tuple[Decimal, Decimal] | None:
    """A price's low and high ends, as a planner writes one: "around 7-8k" is 7,000 to 8,000, "[~500]" 500 to 500."""
    price = read_amount(text.strip())
    return None if price is None else (price.low, price.high)


def add_up(s: Session, asked: AddUp) -> str:
    tab = _tab(s, asked.file, asked.tab)
    r0, c0, r1, c1 = bounds(asked.range)
    if (r1 - r0 + 1) * (c1 - c0 + 1) > ADD_MAX:
        raise Refused(f"range: at most {ADD_MAX} cells at a time.")
    cells = _within(tab, r0, c0, r1, c1)
    numbers = [a for v in cells.values() if v != HELD and (a := amount(v)) is not None]
    r = s.add(Result(len(s.results) + 1, "sum", tab.file, tab.name, asked.range, count=len(numbers),
                     total=sum(numbers, Decimal(0)), money=asked.money))  # fmt: skip
    return json.dumps(
        {"result": r.n, "file": tab.file, "tab": tab.name, "range": asked.range, "sum": number(r.total, False),
         "count": r.count, "not_numbers": len(cells) - len(numbers)},
        ensure_ascii=False,
    )  # fmt: skip


def number(value: Decimal, money: bool) -> str:
    """1,234 or 1,234.5, with ₱ for money: exact, with a sign when it is below zero."""
    text = f"{abs(value):,f}"
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    if money and "." in text and len(text.split(".")[1]) == 1:
        text += "0"
    return ("-" if value < 0 else "") + ("₱" if money else "") + text


CODE_CELLS_MAX = 20_000  # cells one cells() call reads, empty ones included


def _reader(s: Session) -> workings.ReadCells:
    """cells() for her code: a range of one tab, or the whole tab, as rows of each cell's text, None where it is empty
    or held back. Beyond the tab's last row or column is left out."""

    def read(file: str, name: str, where: str | None) -> tuple[str, list[list[tuple[str, str | None]]]]:
        tab = s.turn.book.tab(file, name)
        if tab is None:
            raise workings.Fault(f'cells(): there is no tab "{name}" in the {file} file; tabs() lists them')
        if tab.rows == 0:
            return "", []
        if where is None:
            r0, c0, r1, c1 = 0, 0, tab.rows - 1, tab.cols - 1
        else:
            try:
                r0, c0, r1, c1 = bounds(where)
            except Refused:
                raise workings.Fault(
                    "cells(): write the range as A1 or A1:D20, or leave it out for the whole tab"
                )
            r1, c1 = min(r1, tab.rows - 1), min(c1, tab.cols - 1)
            if r0 > r1 or c0 > c1:
                return where, []
        if (r1 - r0 + 1) * (c1 - c0 + 1) > CODE_CELLS_MAX:
            raise workings.Fault(f"cells(): at most {CODE_CELLS_MAX:,} cells at a time")
        rows = []
        for r in range(r0, r1 + 1):
            row = []
            for c in range(c0, c1 + 1):
                place = cell_name(r, c)
                text = tab.cells.get(place)
                row.append((place, None if text in (None, HELD) else text))
            rows.append(row)
        first, last = cell_name(r0, c0), cell_name(r1, c1)
        return (first if first == last else f"{first}:{last}"), rows

    return read


def run_code(s: Session, asked: RunCode) -> str:
    try:
        out = workings.run(
            asked.code,
            _reader(s),
            [(t.file, t.name) for t in s.turn.book.tabs],
            amount,
            s.turn.on,
            price_range,
        )
    except workings.Fault as fault:
        raise Refused(f"run_code: {fault}") from None
    r = s.add(Result(len(s.results) + 1, "code", shown=out.shown, code=asked.code))
    return json.dumps(
        {"result": r.n,
         "shown": [{"out": i, "value": number(v.value, v.money) if isinstance(v.value, Decimal) else v.value}
                   | ({"typed_by_you": [number(t, False) if isinstance(t, Decimal) else t.isoformat()
                                         for t in v.typed]} if v.typed else {})
                   | ({"rounded": True} if v.rounded else {})
                   for i, v in enumerate(out.shown, 1)],
         "read": [f"{f} / {t} / {g}" for f, t, g in out.read]}
        | ({"printed": out.printed} if out.printed else {})
        | ({"note": "nothing was shown: use show(value) for each value you will name in your reply"}
           if not out.shown else {}),
        ensure_ascii=False,
    )  # fmt: skip


def suggest_change(s: Session, asked: SuggestChange) -> str:
    """A card of changes to the plan, checked against the plan's lines she was given: each line by its exact name,
    once, with a plain amount it doesn't already get. Nothing changes here: the card waits for the owner's yes."""
    plan = s.turn.plan
    if plan is None:
        raise Refused(
            "suggest_change: there is no plan line you may change by its name now. Use edit_sheet to change the "
            "cell instead."
        )
    if any(r.kind == "card" for r in s.results):
        raise Refused("suggest_change: one card a turn, so put every change in one.")
    by_name = {x.name: x for x in plan.lines}
    seen, out, said = set(), [], []
    for n, c in enumerate(asked.changes, 1):
        line = by_name.get(c.line)
        if line is None:
            raise Refused(f"suggest_change: change {n}: no line of the plan has that exact name; the names are in the "
                          "first message.")  # fmt: skip
        if c.line in seen:
            raise Refused(f"suggest_change: change {n}: that line is changed twice.")
        seen.add(c.line)
        try:
            new = proposal.amount(c.monthly)
        except proposal.NotAProposal as fault:
            raise Refused(f"suggest_change: change {n}: {fault}.") from None
        if new == line.monthly:
            raise Refused(f"suggest_change: change {n}: the line already gets that amount.")
        out.append((line.name, format(new.normalize(), "f")))
        said.append({"line": line.name, "now": number(line.monthly, True), "would_be": number(new, True)})
    r = s.add(Result(len(s.results) + 1, "card", tab=plan.tab, card=out))
    return json.dumps(
        {"result": r.n, "card": "kept: the owner sees it below your reply, with what each line gets now and would "
         "get, and nothing changes unless they approve it there", "changes": said},
        ensure_ascii=False,
    )  # fmt: skip


def card(s: Session) -> list[tuple[str, str]] | None:
    """The changes of the turn's card, if she made one."""
    return next((r.card for r in s.results if r.kind == "card"), None)


# Her edits to the sheets: any edit a person makes, on a card the owner approves. Checked here against the workbook
# she was given, edit by edit, as each leaves the tab for the next: a tab to change is there, a tab to make isn't,
# rows to take out are within the tab, and no cell held back is written over or taken out. Nothing is written here:
# the main Sprite checks the edits again against the sheet as it is then, makes the card (`services/sheet_edit.py`),
# and only the worker writes it, after the owner's yes


def _grid(tab: Tab) -> tuple[list[list], set[tuple[int, int]]]:
    """A tab as she was shown it, as a grid of rows from 1, and its cells held back, (row, col) from 1."""
    grid: list[list] = []
    held = set()
    for p, v in tab.cells.items():
        r, c = sheetmap.place(p)
        while len(grid) <= r:
            grid.append([])
        while len(grid[r]) <= c:
            grid[r].append("")
        grid[r][c] = v
        if v == HELD:
            held.add((r + 1, c + 1))
    return grid, held


def _one_edit(n: int, x: OneEdit) -> sheet_edit.Edit:
    where = f"edit_sheet: edit {n}"
    values = tuple(tuple(sheet_edit.value(v, f"{where}: values") for v in r) for r in x.values)
    if x.do == "set":
        r1, c1, r2, c2 = sheet_edit.rectangle(x.range, where)
        if len(values) != r2 - r1 + 1 or any(len(r) != c2 - c1 + 1 for r in values):
            raise sheet_edit.NotAnEdit(
                f"{where}: values: one row for each row of the range, one value for each cell"
            )
        if x.row or x.count:
            raise sheet_edit.NotAnEdit(f"{where}: a set has a range and values only")
        e = sheet_edit.Edit("set", x.file, x.tab, r1, c1, 0, values)
    elif x.do == "insert_rows":
        if x.range or x.count or not x.row:
            raise sheet_edit.NotAnEdit(
                f"{where}: insert_rows has a row, the first new row's number, and values"
            )
        e = sheet_edit.Edit("insert_rows", x.file, x.tab, x.row, 1, 0, values)
    elif x.do == "delete_rows":
        if x.range or x.values or not x.row or not x.count:
            raise sheet_edit.NotAnEdit(f"{where}: delete_rows has a row, the first to go, and a count")
        e = sheet_edit.Edit("delete_rows", x.file, x.tab, x.row, 1, x.count)
    else:
        if x.range or x.row or x.count:
            raise sheet_edit.NotAnEdit(f"{where}: add_tab has a tab and its values from A1 only")
        e = sheet_edit.Edit("add_tab", x.file, x.tab, 1, 1, 0, values)
    e.check(where)
    return e


def edit_sheet(s: Session, asked: EditSheet) -> str:
    """Her edits, checked against the workbook as each leaves the tab for the next. Nothing changes here: the card
    waits for the owner's yes."""
    if any(r.kind == "edit" for r in s.results):
        raise Refused("edit_sheet: one card a turn, so put every edit in one, in the order to do them.")
    try:
        made = sheet_edit.edits([_one_edit(n, x) for n, x in enumerate(asked.edits, 1)])
        tabs: dict[tuple[str, str], tuple[list[list] | None, set]] = {}
        for n, e in enumerate(made, 1):
            key = (e.file, e.tab)
            if key not in tabs:
                tab = s.turn.book.tab(e.file, e.tab)
                if e.do != "add_tab" and tab is not None and tab.cut:
                    raise sheet_edit.NotAnEdit(
                        f"edit_sheet: edit {n}: that tab is bigger than you can see whole"
                    )
                tabs[key] = _grid(tab) if tab is not None else (None, set())
                if e.do == "add_tab" and any(t.name == e.tab for t in s.turn.book.tabs if t.file == e.file):
                    raise sheet_edit.NotAnEdit(f"edit_sheet: edit {n}: a tab of that name is there already")
            grid, held = tabs[key]
            tabs[key] = (
                sheet_edit.on_tab(grid, e, f"edit_sheet: edit {n}", held),
                sheet_edit.moved_held(held, e),
            )
    except sheet_edit.NotAnEdit as fault:
        raise Refused(f"{fault}.") from None
    r = s.add(Result(len(s.results) + 1, "edit", edits=list(made)))
    return json.dumps(
        {"result": r.n, "card": "kept: the owner sees each edit below your reply, with what it changes as it is "
         "now, and nothing is written unless they approve it there; plain code then writes it, with an Undo",
         "edits": [{"do": e.do, "file": e.file, "tab": e.tab, "cells": e.range()} for e in made]},
        ensure_ascii=False,
    )  # fmt: skip


def edited(s: Session) -> list[sheet_edit.Edit] | None:
    """The edits of the turn's edit card, if she made one."""
    return next((r.edits for r in s.results if r.kind == "edit"), None)


# What the owner tells her they paid. Only what this turn's message says: each amount a number they wrote in it, as
# often as they wrote it, and the shop and what it was their own words in it, so no amount or name of a cell, an email
# or an earlier message is ever logged. Plain code can't tell a payment from a question, so nothing she logs is written
# until the owner presses "Log it" under her reply (services/owner.py); then the worker alone writes her log

# A number the owner wrote: 250, 1,250, 1250.50, ₱250, P250, PHP250 or 9k. Not a part of a longer number or of a word
_SAID = re.compile(
    r"(?:(?<![0-9A-Za-z.,])|(?<=(?<![A-Za-z])[Pp])|(?<=(?<![A-Za-z])[Pp][Hh][Pp]))"
    r"([0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)(\.[0-9]{1,2})?(?!\.?[0-9])(?:\s?([kK])(?![A-Za-z0-9-]))?"
)


def said_amounts(text: str) -> list[Decimal]:
    """Each amount the owner wrote in their message, in order, as often as they wrote it."""
    out = []
    for m in _SAID.finditer(text):
        value = Decimal(m[1].replace(",", "") + (m[2] or ""))
        out.append(value * 1000 if m[3] else value)
    return out


def _their_words(message: str, words: str) -> str | None:
    """Their own words for a shop or a thing, as they wrote them in the message, in any case of letters; None when the
    message doesn't hold them, or they hold no letter."""
    words = " ".join(words.split())
    if not words or not any(ch.isalpha() for ch in words):
        return None
    flat = " ".join(message.split())
    found = re.search(re.escape(words), flat, re.IGNORECASE)
    return None if found is None else found.group()


def _whole_words(message: str, words: str) -> str | None:
    """As `_their_words`, and only where the words start and end on a word's edge in the message, so a quote can't
    start or end inside a word of theirs, as "eat out" from "don't eat outside" would."""
    words = " ".join(words.split())
    if not words or not any(ch.isalpha() for ch in words):
        return None
    flat = " ".join(message.split())
    found = re.search(r"(?<!\w)" + re.escape(words) + r"(?!\w)", flat, re.IGNORECASE)
    return None if found is None else found.group()


def log_expense(s: Session, asked: LogExpense) -> str:
    """What the owner told her they paid, checked against this turn's message: each amount one they wrote, as often as
    they wrote it; the shop and what it was, their words; the day today or one of the LOG_DAYS before; the line one of
    the plan's lines by its exact name, or none. Nothing is written here, nor until the owner says so under her reply."""
    if any(r.kind == "log" for r in s.results):
        raise Refused("log_expense: once a turn, so put every expense in one.")
    said = said_amounts(s.turn.message)
    lines = {x.name for x in s.turn.plan.lines} if s.turn.plan is not None else set()
    out, told = [], []
    for n, e in enumerate(asked.expenses, 1):
        where = f"log_expense: expense {n}"
        try:
            day = date.fromisoformat(e.day)
        except ValueError:
            raise Refused(f"{where}: day: write it as YYYY-MM-DD.") from None
        if not 0 <= (s.turn.on - day).days <= LOG_DAYS:
            raise Refused(f"{where}: day: today or one of the {LOG_DAYS} days before, never a day to come.")
        amount = Decimal(e.amount)
        if amount not in said:
            raise Refused(
                f"{where}: amount: only an amount the owner wrote in this message, as they wrote it. Ask them for it."
            )
        said.remove(amount)
        shop = _their_words(s.turn.message, e.shop)
        if shop is None:
            raise Refused(f"{where}: shop: only the owner's own words for it in this message.")
        what = "" if not e.what.strip() else _their_words(s.turn.message, e.what)
        if what is None:
            raise Refused(f"{where}: what: only the owner's own words in this message, or nothing.")
        if e.line and e.line not in lines:
            raise Refused(f"{where}: line: a line of the plan by its exact name, or none; the names are in the first "
                          "message.")  # fmt: skip
        logged = Logged(day, shop, what, amount, e.line)
        try:
            logged.row(f"ct_0:{n}")
        except logbook.NotARow as fault:
            raise Refused(f"{where}: {fault}.") from None
        out.append(logged)
        told.append(
            {"day": day.isoformat(), "shop": shop, "amount": number(amount, True), "line": e.line or "none"}
        )
    r = s.add(Result(len(s.results) + 1, "log", log=out))
    return json.dumps(
        {"result": r.n, "log": "kept: the owner sees each below your reply, and nothing is logged unless they press "
         "Log it there; plain code then writes it to the Fleur tab, with an Undo", "expenses": told},
        ensure_ascii=False,
    )  # fmt: skip


def logged(s: Session) -> list[Logged] | None:
    """What the owner told her they paid in this turn, if she logged it."""
    return next((r.log for r in s.results if r.kind == "log"), None)


# What the owner tells her to remember. Only their own words in this turn's message, quoted as they wrote them, so no
# word of a cell, an email or an earlier message ever becomes a note of hers. Nothing is kept until the owner presses
# "Remember it" under her reply (services/owner.py), and a note kept can be forgotten on her memory page


def remember(s: Session, asked: Remember) -> str:
    """What the owner told her to remember, checked against this turn's message: what it is about and what they said,
    each their own words in it, and no note that holds a code, a password or a long number. Nothing is kept here."""
    if any(r.kind == "remember" for r in s.results):
        raise Refused("remember: once a turn, so put every note in one.")
    out, seen = [], set()
    made_at = datetime.combine(s.turn.on, time(12), UTC)
    for n, x in enumerate(asked.notes, 1):
        where = f"remember: note {n}"
        said = _whole_words(s.turn.message, x.said)
        if said is None:
            raise Refused(
                f"{where}: said: only the owner's own words in this message, as they wrote them, whole words."
            )
        about = _whole_words(s.turn.message, x.about)
        if about is None:
            raise Refused(
                f"{where}: about: a few of the owner's own words in this message for what it is about."
            )
        if said.casefold() in seen:
            raise Refused(f"{where}: said: the same words as an earlier note.")
        seen.add(said.casefold())
        kept = Kept(about, said)
        try:
            kept.note(f"ct_0:{n}", made_at)
        except notes.Held:
            raise Refused(
                f"{where}: it holds a code, a password or a long number, which you never keep."
            ) from None
        except notes.NotANote:
            raise Refused(f"{where}: too long, or out of shape: quote fewer of their words.") from None
        out.append(kept)
    r = s.add(Result(len(s.results) + 1, "remember", remember=out))
    return json.dumps(
        {"result": r.n, "remember": "kept: the owner sees each below your reply, and nothing is remembered unless "
         "they press Remember it there; they can forget it on your memory page", "notes": [k.to_json() for k in out]},
        ensure_ascii=False,
    )  # fmt: skip


def kept_notes(s: Session) -> list[Kept] | None:
    """What the owner told her to remember in this turn, if she kept it."""
    return next((r.remember for r in s.results if r.kind == "remember"), None)


TOOLS = {
    "read_range": (ReadRange, read_range),
    "find_words": (FindWords, find_words),
    "add_up": (AddUp, add_up),
    "run_code": (RunCode, run_code),
    "suggest_change": (SuggestChange, suggest_change),
    "edit_sheet": (EditSheet, edit_sheet),
    "log_expense": (LogExpense, log_expense),
    "remember": (Remember, remember),
}


def replay(turn: Turn, calls: Sequence[Sequence]) -> Session:
    """Her tool calls again, in order, on the same turn: the same results, numbered the same, without Claude. A call
    plain code refused then is refused again and leaves no result, as it did."""
    s = Session(turn)
    for name, given in calls:
        if name not in TOOLS:
            raise ValueError("a tool that isn't Fleur's")
        takes, run = TOOLS[name]
        try:
            run(s, takes.model_validate(given))
        except Refused:
            continue
        s.calls.append([name, given])
    return s


# Her reply


class Source(_Fixed):
    """Where a value comes from: a cell of a range she read, a cell she found (by its hit), plain code's sum or count
    of a range she added up, or a value her code showed (by its out). Exactly one of cell, hit, value and out."""

    result: int = Field(ge=1, le=RESULTS_MAX)
    cell: str | None = Field(None, pattern=_CELL)
    hit: int | None = Field(None, ge=1, le=FOUND_MAX)
    value: Literal["sum", "count"] | None = None
    out: int | None = Field(None, ge=1, le=workings.SHOWN_MAX)

    @model_validator(mode="after")
    def _one(self):
        if sum(x is not None for x in (self.cell, self.hit, self.value, self.out)) != 1:
            raise ValueError("give exactly one of cell, hit, value and out")
        return self


class Reply(_Fixed):
    text: str = Field(min_length=1, max_length=REPLY_MAX)
    sources: list[Source] = Field(max_length=SOURCES_MAX)


MARKER = re.compile(r"\[\[(\d{1,2})\]\]")
MONTHS = (
    "january|february|march|april|may|june|july|august|september|october|november|december"
    "|jan|feb|mar|apr|jun|jul|aug|sep|sept|oct|nov|dec"
)
# A date with its month's name: "January 15", "Jan 15, 2027", "15 January", "January 2027", "Jan 15-17"
_DATE = re.compile(
    rf"\b(?:(?:{MONTHS})\.?\s+\d{{1,2}}(?:\s*[-–]\s*\d{{1,2}})?(?:,?\s+20[2-4]\d)?"
    rf"|\d{{1,2}}(?:\s*[-–]\s*\d{{1,2}})?\s+(?:{MONTHS})\.?(?:,?\s+20[2-4]\d)?"
    rf"|(?:{MONTHS})\.?,?\s+20[2-4]\d)\b",
    re.IGNORECASE,
)
_NUMBER_WORD = re.compile(
    r"\b(?:eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|twenty|thirty|forty|fifty"
    r"|sixty|seventy|eighty|ninety|hundreds?|thousands?|millions?|billions?|lakh|crore|libo|milyon|daan|sandaan)\b",
    re.IGNORECASE,
)
_LINK = re.compile(
    r"://|\bwww\.|@|\b[a-z0-9-]+\.(?:com|net|org|ph|io|co|app|me|ly|xyz|info|biz|link|site|online|gov|edu)\b",
    re.IGNORECASE,
)


def _source_ok(src: Source, s: Session) -> None:
    if src.result > len(s.results):
        raise Refused(f"sources: result {src.result} doesn't exist yet.")
    r = s.results[src.result - 1]
    if src.cell is not None:
        if r.kind != "cells":
            raise Refused(f"sources: result {src.result} isn't a range you read; name its hit or value.")
        if src.cell not in r.cells:
            raise Refused(f"sources: cell {src.cell} holds nothing in result {src.result}.")
        if r.cells[src.cell] == HELD:
            raise Refused(f"sources: cell {src.cell} is held back and can't be shown.")
    elif src.hit is not None:
        if r.kind != "found" or src.hit > len(r.found):
            raise Refused(f"sources: result {src.result} has no hit {src.hit}.")
    elif src.out is not None:
        if r.kind != "code" or src.out > len(r.shown):
            raise Refused(f"sources: result {src.result} didn't show a value {src.out}.")
    elif r.kind in ("card", "edit", "log", "remember"):
        raise Refused(
            f"sources: result {src.result} is a {r.kind}, which the owner sees below your words: no marker."
        )
    elif r.kind != "sum":
        raise Refused(f"sources: result {src.result} isn't a sum; name its cell, hit or out.")


def _tab_names(s: Session) -> list[str]:
    """The tab names she may write as they are, longest first: those of three characters or more with a letter."""
    names = {t.name for t in s.turn.book.tabs if len(t.name) >= 3 and any(ch.isalpha() for ch in t.name)}
    return sorted(names, key=len, reverse=True)


def check(reply: Reply, s: Session) -> None:
    """Every marker points at a source, every source at a value she was given, and no number is written in her own
    words. Raises Refused, in our words."""
    for src in reply.sources:
        _source_ok(src, s)
    if "[[" in MARKER.sub("", reply.text) or "]]" in MARKER.sub("", reply.text):
        raise Refused("text: a marker is written [[1]], with the number of its source.")
    used = {int(m) for m in MARKER.findall(reply.text)}
    if any(not 1 <= n <= len(reply.sources) for n in used):
        raise Refused("text: a marker points at a source that isn't in sources.")
    if len(used) != len(reply.sources):
        raise Refused("sources: every source is used by a marker in the text.")
    words = _DATE.sub(" ", MARKER.sub(" ", reply.text))
    for name in _tab_names(
        s
    ):  # a tab's name as the owner wrote it, such as "2027" or "Trip 2", is a name, not a claim
        words = words.replace(name, " ")
    if any(unicodedata.category(ch) == "Nd" or ch in "½¼¾⅓" for ch in words):
        raise Refused(
            "text: write every number as a marker to a source, never in your own words. Only a date written with its "
            "month's name, such as January 15, may have digits."
        )
    if _NUMBER_WORD.search(words):
        raise Refused("text: no number words past ten. Use a marker to a source instead.")
    if _LINK.search(words):
        raise Refused("text: no links, web or email addresses.")


# How it is shown


@dataclass(frozen=True)
class Shown:
    """One source as the site shows it: the value, and where it came from, in fixed fields."""

    value: str
    kind: Literal["cell", "sum", "count", "worked"]
    file: str
    tab: str
    place: str  # a cell, or a range
    count: int = (
        0  # for a sum or a count: how many numbers were added up; for her code's: how many cells it read
    )
    quote: bool = False  # a cell that holds words, not a number: shown as a quote
    places: tuple[tuple[str, str, tuple[str, ...]], ...] = ()  # her code's: (file, tab, its cells as ranges)
    more: int = 0  # her code's: ranges beyond those listed
    typed: tuple[str, ...] = ()  # her code's: the numbers she typed into it
    rounded: bool = False  # her code's: cut to two places after the point


def kept(shown: Shown) -> dict:
    """A source as her turn's row keeps it: the fields of her code's values only on them."""
    out = asdict(shown)
    if shown.kind != "worked":
        for name in ("places", "more", "typed", "rounded"):
            out.pop(name)
    return out


SPANS_SHOWN = 4  # ranges named for one tab of a value her code worked out
TABS_SHOWN = 4


def _worked(v: workings.Shown, s: Session) -> Shown:
    """A value her code worked out, with its cells as ranges, tab by tab in the workbook's order."""
    by_tab: dict[tuple[str, str], list[str]] = {}
    for f, t, p in v.cells:
        by_tab.setdefault((f, t), []).append(p)
    order = {(t.file, t.name): i for i, t in enumerate(s.turn.book.tabs)}
    places, more = [], 0
    for (f, t), cells in sorted(by_tab.items(), key=lambda kv: order.get(kv[0], len(order))):
        ranges = workings.spans(cells)
        if len(places) >= TABS_SHOWN:
            more += len(ranges)
            continue
        places.append((f, t, tuple(ranges[:SPANS_SHOWN])))
        more += max(0, len(ranges) - SPANS_SHOWN)
    return Shown(number(v.value, v.money), "worked", "", "", "", len(v.cells), places=tuple(places), more=more,
                 typed=tuple(number(t, False) if isinstance(t, Decimal) else f"{t:%B} {t.day}, {t.year}" for t in v.typed), rounded=v.rounded)  # fmt: skip


def shown_source(src: Source, s: Session) -> Shown:
    r = s.results[src.result - 1]
    if src.cell is not None:
        text = r.cells[src.cell]
        return Shown(text, "cell", r.file, r.tab, src.cell, quote=amount(text) is None)
    if src.hit is not None:
        f, t, p, text = r.found[src.hit - 1]
        return Shown(text, "cell", f, t, p, quote=amount(text) is None)
    if src.out is not None:
        v = r.shown[src.out - 1]
        if isinstance(v.value, str):
            (f, t, p) = next(iter(v.cells))
            return Shown(v.value, "cell", f, t, p, quote=amount(v.value) is None)
        return _worked(v, s)
    if src.value == "count":
        return Shown(str(r.count), "count", r.file, r.tab, r.range, r.count)
    return Shown(number(r.total, r.money), "sum", r.file, r.tab, r.range, r.count)


def render(reply: Reply, s: Session) -> tuple[list[dict], list[Shown]]:
    """Her words as parts, `{"text": ...}` and `{"source": n}` in order, and each source as shown. Checked first."""
    check(reply, s)
    parts, at = [], 0
    for m in MARKER.finditer(reply.text):
        if m.start() > at:
            parts.append({"text": reply.text[at : m.start()]})
        parts.append({"source": int(m[1])})
        at = m.end()
    if at < len(reply.text):
        parts.append({"text": reply.text[at:]})
    return parts, [shown_source(src, s) for src in reply.sources]


def plain_text(parts: Sequence[Mapping], sources: Sequence[Mapping]) -> str:
    """Her reply as one text, each value in its place: what the next turn shows her of this one."""
    return "".join(p["text"] if "text" in p else sources[p["source"] - 1]["value"] for p in parts)
