"""Her map of the owner's budget sheet (build plan, Phase 4, task 7; Pim, Dec 27: any tracker's layout, not one
template). She reads the sheet's tabs once, and again when the layout changes, and names in fixed fields the cells
that hold the pay and, for each budget line, its name, its monthly amount and its tag. Plain code checks every cell she
names against the sheet, the owner says yes, and from then on plain code reads the plan by that map (`read`).

- **What she is given** (`seen`): every tab but hers, each cell that holds anything by its place (B7) and as the owner
  sees it, cut to CELL_TEXT characters, within fixed limits. A cell that looks like a password, a PIN or a full card or
  account number is held back as HELD, so it never reaches the rehearsal or Claude. Cells typed as a formula that is
  worked out from other cells are listed, so she can tell an amount the owner typed from a total or a copy.
- **What she hands in** (`Given`): the tab, the pay's cells, and for each line the cell of its name, the cells whose
  amounts add up to its month (two for a plan kept by the 15th and the 30th) and, when the sheet says it, the line's
  kind (need, want or savings) with the cell that says so. Each cell comes with what she says it holds.
- **What plain code checks** (`check`): each cell is one she was shown, not held back, and holds exactly what she
  says; a name has a letter and isn't an amount; each amount cell is one plain amount, typed or worked out without
  other cells, so never a total or a copy of another tab; no cell plays two parts, and no two lines share a name. A
  refusal names fields and cells only, never text from the sheet.
- **What is kept** (`Map`): cells and kinds only, never the sheet's text, and the layout's hash (`layout`): the tab as
  typed, with the mapped amount cells left out. An amount the owner changes keeps the map; anything else typed in
  that tab, such as a new line, a renamed one or rows moved, makes the map unsure until she maps it again and the
  owner says yes.

It decides nothing about money and writes nothing: the reading gives a `budget.Plan`, with problems where it can't read.
"""

import hashlib
import json
import re
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .budget import MAX_TEXT, Line, Plan, words
from .planner import Problem, cell_name, read_amount

LOG_TAB = "Fleur"  # her own tab, which she writes: never part of the plan (logbook.LOG_TAB)
TABS_SHOWN = 20  # tabs she is shown, in the sheet's order
ROWS_SHOWN = 500  # rows of a tab she is shown
COLS_SHOWN = 26  # columns, A to Z
CELLS_SHOWN = 8_000  # cells holding anything, in all the tabs together
CELL_TEXT = MAX_TEXT  # characters of a cell she is shown, and of a line's name
LINES_MAX = 100
PARTS_MAX = 4  # cells added up for one line's month, or for the pay
AMOUNT_MAX = Decimal(10_000_000)  # a month's amount above this is a slip, not a plan (as proposal.AMOUNT_MAX)
HELD = "[held back]"
KINDS = {"need": "Need", "want": "Want", "savings": "Savings"}  # her word, and the tag the plan's readers use

# a cell she is never shown: one that names a password, a PIN or a code, a login typed with what follows it, or a
# number of 9 digits or more however it is spaced (a card or account number). The cell right of a word of the first
# kind, and the one under it, are held back too, as a sheet keeps a label beside or above what it labels
_SECRET_WORD = re.compile(r"\b(?:password|passcode|passwd|pwd|pw|m?pin|cvv|cvc|otp)\b", re.IGNORECASE)
_SECRET_TYPED = re.compile(r"\b(?:pass|login|username|user)\b\s*[:=]", re.IGNORECASE)
_DIGITS = re.compile(r"\d(?:[ ,.\-]?\d)*")
LONG_NUMBER = 9  # digits: an amount this long is far over AMOUNT_MAX, so holding it back loses no line
_CELL = re.compile(r"([A-Z]{1,3})([1-9][0-9]{0,5})")
# a reference to another cell inside a formula: B4, $B$4, B4:B9, 'Some tab'!B4. Text in quotes is left out first
_QUOTED = re.compile(r'"[^"]*"')
_REF = re.compile(
    r"(?<![A-Za-z0-9_.$])\$?[A-Za-z]{1,3}\$?[0-9]{1,7}(?![A-Za-z0-9_(])"  # B4, $B$4
    r"|(?<![A-Za-z0-9_.$])\$?[A-Za-z]{1,3}:\$?[A-Za-z]{1,3}(?![A-Za-z0-9_(])"  # a whole column, F:F
    r"|!"  # another tab's cells
)


class NotAMap(ValueError):
    """Why a map is refused, in field names and cell places only, never text from the sheet."""


# What she hands in


class Quote(BaseModel):
    """A cell she names, and what she says it holds, copied from what she was shown."""

    model_config = ConfigDict(extra="forbid")
    cell: str = Field(pattern=r"^[A-Z]{1,3}[1-9][0-9]{0,5}$")
    holds: str = Field(max_length=CELL_TEXT)


class GivenLine(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: Quote
    monthly: list[Quote] = Field(min_length=1, max_length=PARTS_MAX)
    tag: Literal["need", "want", "savings"] | None = None
    tag_from: Quote | None = None

    @model_validator(mode="after")
    def _both_or_neither(self):
        if (self.tag is None) != (self.tag_from is None):
            raise ValueError("tag and tag_from go together: both or neither")
        return self


class Given(BaseModel):
    """Her map, in fixed fields: the tab that holds the plan (or none), the pay's cells and the lines."""

    model_config = ConfigDict(extra="forbid")
    tab: str | None = Field(max_length=100)
    pay: list[Quote] = Field(max_length=PARTS_MAX)
    lines: list[GivenLine] = Field(max_length=LINES_MAX)


# What she is shown


@dataclass(frozen=True)
class SeenTab:
    name: str
    cells: dict[str, str]  # place to text as shown, in reading order; HELD for a cell held back
    worked_out: frozenset[str]  # cells typed as a formula that reads other cells
    cut: bool  # some of the tab was beyond what she is shown


def place(cell: str) -> tuple[int, int]:
    """B7 as (6, 1): its row and column, counted from 0."""
    m = _CELL.fullmatch(cell)
    if m is None:
        raise ValueError("not a cell's place")
    col = 0
    for ch in m.group(1):
        col = col * 26 + ord(ch) - 64
    return int(m.group(2)) - 1, col - 1


def _text(value: object) -> str:
    return "" if value is None else str(value).strip()


def at(rows: Sequence[Sequence[object]], cell: str) -> str:
    """A cell's text in a tab as read, stripped; "" for an empty cell or one beyond what came back."""
    row, col = place(cell)
    try:
        return _text(rows[row][col])
    except IndexError:
        return ""


def secret(text: str) -> bool:
    return label(text) or bool(_SECRET_TYPED.search(text)) or any(_long(m[0]) for m in _DIGITS.finditer(text))


def _long(number: str) -> bool:
    """A number of LONG_NUMBER digits or more, however it is spaced, not counting what follows a single point (a share
    such as 0.6660967742 is short; a card number typed 4111.1111.1111.1111 isn't)."""
    whole = number.split(".")[0] if number.count(".") == 1 else number
    return sum(ch.isdigit() for ch in whole) >= LONG_NUMBER


def label(text: str) -> bool:
    """Whether a cell names a password, a PIN or a code, so the cells right of it and under it are held back too."""
    return bool(_SECRET_WORD.search(text))


def worked_out(typed: object) -> bool:
    """Whether a cell as typed is a formula that reads other cells (=B4+C4, =SUM(B8:B13), ='Plan'!B3). A formula of
    numbers alone, such as =2500*2, is an amount the owner typed."""
    text = _text(typed)
    return text.startswith("=") and bool(_REF.search(_QUOTED.sub("", text[1:])))


def seen(
    tabs: Sequence[tuple[str, Sequence[Sequence[object]], Sequence[Sequence[object]]]],
    rows_shown: int = ROWS_SHOWN,
    skip: str | None = LOG_TAB,
) -> tuple[SeenTab, ...]:
    """What she is shown of the sheet: (name, as shown, as typed) for each tab in the sheet's order. Her own tab
    (`skip`) is left out. The same tabs give the same result, so the main Sprite can check her map against what she
    saw. The planner's map shows more rows of a tab (`plannermap.ROWS_SHOWN`), as a year of weeks is long."""
    out, left = [], CELLS_SHOWN
    for name, shown, typed in [t for t in tabs if t[0] != skip][:TABS_SHOWN]:
        cells, formulas, cut = {}, set(), len(shown) > rows_shown
        beside = {
            (r + dr, c + dc)
            for r, row in enumerate(shown[:rows_shown])
            for c, value in enumerate(row[:COLS_SHOWN])
            if label(_text(value))
            for dr, dc in ((0, 1), (1, 0))
        }
        for r, row in enumerate(shown[:rows_shown]):
            cut |= len(row) > COLS_SHOWN and any(_text(v) for v in row[COLS_SHOWN:])
            for c, value in enumerate(row[:COLS_SHOWN]):
                text = _text(value)
                if not text:
                    continue
                if left == 0:
                    cut = True
                    break
                cell = cell_name(r, c)
                cells[cell] = HELD if (r, c) in beside or secret(text) else text[:CELL_TEXT]
                left -= 1
                if worked_out(at(typed, cell)):
                    formulas.add(cell)
        out.append(SeenTab(name, cells, frozenset(formulas), cut))
    return tuple(out)


def to_json(tabs: Sequence[SeenTab]) -> str:
    """Her task's file, and the first message she reads: each tab's name, its cells and which are worked out."""
    return json.dumps(
        {"tabs": [{"name": t.name, "cells": t.cells, "worked_out_from_other_cells": sorted(t.worked_out, key=place),
                   "cut": t.cut} for t in tabs]},
        ensure_ascii=False,
    )  # fmt: skip


def from_json(text: str) -> tuple[SeenTab, ...]:
    j = json.loads(text)
    tabs = tuple(
        SeenTab(str(t["name"]), {str(k): str(v) for k, v in t["cells"].items()},
                frozenset(map(str, t["worked_out_from_other_cells"])), bool(t["cut"]))
        for t in j["tabs"]
    )  # fmt: skip
    if len(tabs) > TABS_SHOWN or sum(len(t.cells) for t in tabs) > CELLS_SHOWN:
        raise ValueError("more of the sheet than Fleur is shown")
    return tabs


# What plain code keeps


@dataclass(frozen=True)
class MapLine:
    name: str  # cells, never their text
    monthly: tuple[str, ...]
    tag: str | None = None  # need, want or savings
    tag_from: str | None = None


@dataclass(frozen=True)
class Map:
    tab: str
    pay: tuple[str, ...]
    lines: tuple[MapLine, ...]

    def as_json(self) -> str:
        return json.dumps(
            {"tab": self.tab, "pay": list(self.pay),
             "lines": [[x.name, list(x.monthly), x.tag, x.tag_from] for x in self.lines]},
            ensure_ascii=False, separators=(",", ":"),
        )  # fmt: skip

    @classmethod
    def from_json(cls, text: str) -> "Map":
        j = json.loads(text)
        m = cls(
            str(j["tab"]), tuple(j["pay"]), tuple(MapLine(n, tuple(mo), t, tf) for n, mo, t, tf in j["lines"])
        )
        for cell in (
            m.amounts() + tuple(x.name for x in m.lines) + tuple(x.tag_from for x in m.lines if x.tag_from)
        ):
            place(cell)  # a stored map holds places only
        if not 1 <= len(m.lines) <= LINES_MAX or any(x.tag not in (None, *KINDS) for x in m.lines):
            raise ValueError("not a map plain code keeps")
        return m

    def amounts(self) -> tuple[str, ...]:
        """Every cell whose amount the map reads: the pay's and each line's."""
        return self.pay + tuple(c for x in self.lines for c in x.monthly)


def fingerprint(m: Map, layout_hash: str) -> str:
    """What the owner says yes to: the map and the layout it was made on, so a yes covers both."""
    return hashlib.sha256(f"{m.as_json()}\n{layout_hash}".encode()).hexdigest()


def check(given: Given, tabs: Sequence[SeenTab]) -> Map | None:
    """Her map, checked against what she was shown; None when she says no tab holds a plan."""
    if given.tab is None:
        if given.pay or given.lines:
            raise NotAMap("a map with no tab has no pay and no lines")
        return None
    tab = next((t for t in tabs if t.name == given.tab), None)
    if tab is None or tab.name == LOG_TAB:
        raise NotAMap("tab: no tab you were shown has that exact name")
    if not given.lines:
        raise NotAMap("lines: a map of a tab names at least one line")

    def quoted(q: Quote, where: str) -> str:
        text = tab.cells.get(q.cell)
        if text is None:
            raise NotAMap(f"{where}: {q.cell} isn't a cell you were shown that holds anything")
        if text == HELD:
            raise NotAMap(f"{where}: {q.cell} is held back, so it can't be named")
        if q.holds.strip() != text:
            raise NotAMap(f"{where}: {q.cell} doesn't hold what the map says")
        return text

    def an_amount(q: Quote, where: str) -> Decimal:
        text = quoted(q, where)
        if q.cell in tab.worked_out:
            raise NotAMap(
                f"{where}: {q.cell} is worked out from other cells: name the cells it is worked out from"
            )
        value = _amount(text)
        if value is None:
            raise NotAMap(f"{where}: {q.cell} isn't one plain amount")
        return value

    used: dict[str, str] = {}

    def once(cell: str, part: str) -> None:
        if cell in used:
            raise NotAMap(f"{part}: {cell} is already named as {used[cell]}")
        used[cell] = part

    for n, q in enumerate(given.pay, 1):
        an_amount(q, f"pay {n}")
        once(q.cell, f"pay {n}")
    names, lines = set(), []
    for n, x in enumerate(given.lines, 1):
        name = quoted(x.name, f"line {n} name")
        if not re.search(r"[^\W\d_]", name) or _amount(name) is not None:
            raise NotAMap(f"line {n} name: {x.name.cell} holds no name")
        if words(name) in names:
            raise NotAMap(f"line {n} name: another line has the same name")
        names.add(words(name))
        once(x.name.cell, f"line {n} name")
        if len({q.cell for q in x.monthly}) != len(x.monthly):
            raise NotAMap(f"line {n} monthly: a cell is named twice")
        total = sum((an_amount(q, f"line {n} monthly") for q in x.monthly), Decimal(0))
        if total > AMOUNT_MAX:
            raise NotAMap(f"line {n} monthly: more than {AMOUNT_MAX} a month")
        for q in x.monthly:
            once(q.cell, f"line {n} monthly")
        if x.tag_from is not None:
            quoted(x.tag_from, f"line {n} tag_from")
        lines.append(MapLine(x.name.cell, tuple(q.cell for q in x.monthly), x.tag,
                             None if x.tag_from is None else x.tag_from.cell))  # fmt: skip
    for n, x in enumerate(
        given.lines, 1
    ):  # a kind's cell may be a heading over several lines, never an amount
        if x.tag_from is not None and x.tag_from.cell in used and not used[x.tag_from.cell].endswith(" name"):
            raise NotAMap(f"line {n} tag_from: {x.tag_from.cell} is already named as {used[x.tag_from.cell]}")
    return Map(tab.name, tuple(q.cell for q in given.pay), tuple(lines))


def _amount(text: str) -> Decimal | None:
    """One plain amount, exactly: never a range, never "about"."""
    price = read_amount(text)
    if price is None or price.low != price.high or price.guess:
        return None
    return price.low


def layout(m: Map, typed: Sequence[Sequence[object]]) -> str:
    """A hash of the mapped tab as typed, every cell that holds anything by its place, with the cells whose amounts the
    map reads left out. Whether a row ends early in what Sheets gives back changes nothing."""
    skip = set(m.amounts())
    cells = {}
    for r, row in enumerate(typed):
        for c, value in enumerate(row):
            text = _text(value)
            if text and cell_name(r, c) not in skip:
                cells[cell_name(r, c)] = text
    return hashlib.sha256(json.dumps(cells, ensure_ascii=True, separators=(",", ":")).encode()).hexdigest()


def read(
    m: Map, shown: Sequence[Sequence[object]], typed: Sequence[Sequence[object]], layout_hash: str
) -> Plan:
    """The plan by a map the owner confirmed: each line's name and amount as the sheet shows them now. A layout that
    changed since makes the plan unsure (a `layout_changed` problem), and so does a cell that can't be read; the lines
    that still read are given, as `budget.read_plan` gives them beside its problems."""
    plan = Plan(tab=m.tab)
    if layout(m, typed) != layout_hash:
        plan.problems.append(Problem(m.tab, "A1", "layout_changed"))

    def amount(cells: Sequence[str]) -> Decimal | None:
        values = [_amount(at(shown, c)) for c in cells]
        bad = next((c for c, v in zip(cells, values) if v is None), None)
        if bad is not None:
            plan.problems.append(Problem(m.tab, bad, "unread_amount", at(shown, bad)[:CELL_TEXT]))
            return None
        return sum(values, Decimal(0))

    if m.pay:
        plan.pay = amount(m.pay)
    seen_names: dict[tuple[str, ...], Line | None] = {}
    for x in m.lines:
        name = at(shown, x.name)[:CELL_TEXT]
        if not re.search(r"[^\W\d_]", name) or secret(name):
            plan.problems.append(Problem(m.tab, x.name, "no_name"))
            continue
        monthly = amount(x.monthly)
        if monthly is None:
            continue
        if words(name) in seen_names:
            plan.problems.append(Problem(m.tab, x.name, "same_name", name))
            seen_names[words(name)] = None
            continue
        row = place(x.monthly[0])[0] + 1
        seen_names[words(name)] = Line(
            name, monthly, KINDS.get(x.tag or "", ""), row, x.monthly[0] if len(x.monthly) == 1 else ""
        )
    plan.lines = [line for line in seen_names.values() if line is not None]
    return plan


def left_out(m: Map, shown: Sequence[Sequence[object]]) -> list[str]:
    """Cells the owner may want to look at before saying yes: an amount in a column the map reads, between its first
    line and its last, that the map doesn't read, such as a subtotal or a line she missed."""
    mapped = set(m.amounts())
    rows = [place(c)[0] for x in m.lines for c in (x.name, *x.monthly)]
    cols = {place(c)[1] for x in m.lines for c in x.monthly}
    out = []
    for r in range(min(rows), max(rows) + 1):
        for c in sorted(cols):
            cell = cell_name(r, c)
            if cell not in mapped and _amount(at(shown, cell)) is not None:
                out.append(cell)
    return out
