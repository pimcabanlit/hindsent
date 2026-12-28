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
- **Her tools**: read a range of any tab, find words across every tab, and add up a range (plain code's sum). Each
  result is numbered. None writes, sends or moves anything.
- **Her reply** (`Reply`): her own words, where every number is a marker, `[[1]]`, pointing at one of the sources she
  names: a cell of a range she read, a cell she found, or plain code's sum or count. A digit anywhere else is refused,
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
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from . import notes, receipts, sheetmap
from .planner import cell_name, read_amount

File = Literal["budget", "planner"]
FILES: tuple[File, ...] = ("budget", "planner")
TABS_MAX = 60  # tabs of one file she is shown, as Sheets is read (mail.TABS_MAX)
ROWS_MAX = 2_000  # rows of a tab
COLS_MAX = 52  # columns, A to AZ
CELLS_MAX = 40_000  # cells holding anything, in both files together
CELL_TEXT = 200  # characters of a cell
FORMULA_TEXT = 200  # characters of a formula
SKETCH_ROWS, SKETCH_COLS, SKETCH_TEXT = 3, 8, 40  # of each tab, in her first message
READ_MAX = 400  # cells in one range she reads
ADD_MAX = 2_000  # cells in one range plain code adds up
FOUND_MAX = 50  # cells one search hands her
RESULTS_MAX = 24  # tool results in one turn
WORDS_MAX = 60  # characters she searches for
MESSAGE_MAX = 500  # characters of the owner's message
HISTORY_MAX = 6  # earlier turns she is shown
HISTORY_TEXT = 600  # characters of each of them
REPLY_MAX = 1_500  # characters of her words
SOURCES_MAX = 20
HELD = sheetmap.HELD
TAB_NAME_MAX = 100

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
class Turn:
    """One turn as she is given it: today, the owner's message, the chat so far (the owner's words and hers, as the
    site showed them) and the workbook."""

    on: date
    message: str
    history: tuple[tuple[str, str], ...]
    book: Workbook


def to_json(turn: Turn) -> str:
    return json.dumps(
        {"on": turn.on.isoformat(), "message": turn.message, "history": [list(h) for h in turn.history],
         "tabs": [{"file": t.file, "name": t.name, "cells": t.cells, "formulas": t.formulas, "rows": t.rows,
                   "cols": t.cols, "cut": t.cut} for t in turn.book.tabs]},
        ensure_ascii=False,
    )  # fmt: skip


def from_json(text: str) -> Turn:
    j = json.loads(text)
    tabs = tuple(
        Tab(t["file"], str(t["name"]), {str(k): str(v) for k, v in t["cells"].items()},
            {str(k): str(v) for k, v in t["formulas"].items()}, int(t["rows"]), int(t["cols"]), bool(t["cut"]))
        for t in j["tabs"]
    )  # fmt: skip
    if any(t.file not in FILES for t in tabs) or sum(len(t.cells) for t in tabs) > CELLS_MAX:
        raise ValueError("not a workbook she is shown")
    history = tuple((str(a), str(b)) for a, b in j["history"])[-HISTORY_MAX:]
    return Turn(date.fromisoformat(j["on"]), str(j["message"])[:MESSAGE_MAX], history, Workbook(tabs))


def _size(tab: Tab) -> str:
    return f"{tab.rows} rows by {tab.cols} columns, {len(tab.cells)} cells holding something"


def opening(turn: Turn) -> str:
    """Her first message: the owner's message, the date, the chat so far and a sketch of every tab."""
    files = []
    for file in FILES:
        tabs = [t for t in turn.book.tabs if t.file == file]
        names = [t.name for t in tabs]
        sketch = []
        for t in tabs:
            first = {p: v[:SKETCH_TEXT] for p, v in t.cells.items()
                     if sheetmap.place(p)[0] < SKETCH_ROWS and sheetmap.place(p)[1] < SKETCH_COLS}  # fmt: skip
            sketch.append(
                {"tab": t.name, "size": _size(t), "first_rows": first, "reads_tabs": reads_tabs(t, names)}
                | ({"cut": "part of this tab is beyond what you can read"} if t.cut else {})
            )
        files.append({"file": file, "tabs": sketch})
    return json.dumps(
        {"today": turn.on.isoformat(), "message": turn.message,
         "earlier": [{"owner": a[:HISTORY_TEXT], "fleur": b[:HISTORY_TEXT]} for a, b in turn.history],
         "files": files},
        ensure_ascii=False,
    )  # fmt: skip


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


class AddUp(_Fixed):
    file: File
    tab: str = Field(min_length=1, max_length=TAB_NAME_MAX)
    range: str = Field(pattern=r"^[A-Z]{1,2}[1-9][0-9]{0,4}(:[A-Z]{1,2}[1-9][0-9]{0,4})?$")
    money: bool  # whether these are amounts of money, so the sum is shown in pesos


@dataclass
class Result:
    n: int
    kind: Literal["cells", "found", "sum"]
    file: str = ""
    tab: str = ""
    range: str = ""
    cells: dict[str, str] = field(default_factory=dict)  # a range read: its cells she was shown
    found: list[tuple[str, str, str, str]] = field(default_factory=list)  # (file, tab, cell, text)
    count: int = 0
    total: Decimal = Decimal(0)
    money: bool = False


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


TOOLS = {
    "read_range": (ReadRange, read_range),
    "find_words": (FindWords, find_words),
    "add_up": (AddUp, add_up),
}


def replay(turn: Turn, calls: Sequence[Sequence]) -> Session:
    """Her tool calls again, in order, on the same turn: the same results, numbered the same, without Claude. A call
    plain code refused then is refused again and leaves no result, as it did."""
    s = Session(turn)
    for name, given in calls:
        if name not in TOOLS:
            raise ValueError("a tool that isn't hers")
        takes, run = TOOLS[name]
        try:
            run(s, takes.model_validate(given))
        except Refused:
            continue
        s.calls.append([name, given])
    return s


# Her reply


class Source(_Fixed):
    """Where a value comes from: a cell of a range she read, a cell she found (by its hit), or plain code's sum or
    count of a range she added up. Exactly one of cell, hit and value."""

    result: int = Field(ge=1, le=RESULTS_MAX)
    cell: str | None = Field(None, pattern=_CELL)
    hit: int | None = Field(None, ge=1, le=FOUND_MAX)
    value: Literal["sum", "count"] | None = None

    @model_validator(mode="after")
    def _one(self):
        if sum(x is not None for x in (self.cell, self.hit, self.value)) != 1:
            raise ValueError("give exactly one of cell, hit and value")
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
    elif r.kind != "sum":
        raise Refused(f"sources: result {src.result} isn't a sum; name its cell or hit.")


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
    kind: Literal["cell", "sum", "count"]
    file: str
    tab: str
    place: str  # a cell, or a range
    count: int = 0  # for a sum or a count: how many numbers were added up
    quote: bool = False  # a cell that holds words, not a number: shown as a quote


def shown_source(src: Source, s: Session) -> Shown:
    r = s.results[src.result - 1]
    if src.cell is not None:
        text = r.cells[src.cell]
        return Shown(text, "cell", r.file, r.tab, src.cell, quote=amount(text) is None)
    if src.hit is not None:
        f, t, p, text = r.found[src.hit - 1]
        return Shown(text, "cell", f, t, p, quote=amount(text) is None)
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
