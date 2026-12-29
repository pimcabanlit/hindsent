"""Her edits to the owner's sheets from the chat, each on a card the owner approves (Pim, Dec 29: "she can do anything
in the sheet just like what a normal human can do"). Everything here is plain code: what an edit may be, how each
value she gives is read, which formulas may be written, the card the owner approves and its fingerprint, and how a
cell read back is compared with what was written. Nothing here reads or writes a sheet: the card is made on the main
Sprite against the sheet as it is then (`services/sheet_edit.py`), and only the worker applies it, after the owner's
yes on that card's fingerprint, and undoes it.

**What an edit may be** (`Edit`), on any tab of the budget sheet or the planner but her own log's, whatever its layout:

- `set`: one rectangle of cells, such as B5 or B5:D9, each given a value;
- `insert_rows`: new rows put in at a row, pushing the rows from there down, each given its values from column A;
- `delete_rows`: rows taken out, pulling the rows under them up;
- `add_tab`: a new tab, with its values from A1.

Each runs in the order the card lists them, on the sheet as the edits before it left it, as a person would do them.

**How a value is read** (`value`): a formula when it starts with "=", a number, a date written YYYY-MM-DD, a share
such as 12%, nothing for "", and text for anything else. Text is written as text, so it is never read as a formula,
and never holds a link, an email address, a code, a password or a long number. A formula may use only the functions
in `FUNCTIONS`, which work on the spreadsheet alone: none fetches a page, shows an image, links anywhere or reads
another spreadsheet, so no formula can send a cell anywhere.

**The card** (`Card`) lists every edit with what it changes as it stood when it was made (`Before`): the cells' text
as the owner saw it, and the rows a delete takes out. It names each tab it touches with a hash of the tab as typed
then (`Seen`), so a yes covers the sheet exactly as the card showed it: the worker reads each tab again first and
writes nothing if any of them changed. Its fingerprint is the hash of its JSON.

**Undo** puts back what each edit changed, newest first, only where the sheet still holds what the edit wrote: a cell
the owner changed since is kept as they left it, and rows or a tab are taken out only while they hold exactly what
she wrote. Rows taken out are put back with what they held, as typed, not their look. A formula elsewhere that read
them stays as Sheets left it when they went, which is said on the card before the yes.
"""

import hashlib
import json
import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation

from . import notes, receipts, sheetmap
from .planner import cell_name

EDITS_MAX = 10  # edits on one card
CELLS_MAX = 300  # cells one card writes, all its edits together
ROWS_MAX = 50  # rows one edit puts in or takes out
SET_MAX = 200  # cells of one set
WIDTH_MAX = 26  # columns of a row she puts in, A to Z
ROWS_LIMIT = 10_000  # the furthest row an edit may name
COLS_LIMIT = 52  # the furthest column, AZ, as far as she reads (chat.COLS_MAX)
TEXT_MAX = 200  # characters of a value
FORMULA_MAX = 300  # characters of a formula
TAB_MAX = 100  # characters of a tab's name, as Sheets allows
FILES = ("budget", "planner")
LOG_TAB = sheetmap.LOG_TAB  # her own log: only her log's code writes there, so its undo stays whole
DOS = ("set", "insert_rows", "delete_rows", "add_tab")
SEEN_MAX = (
    2_000_000  # characters of a tab as typed that its hash is worked out from: more is a tab no card touches
)
_ID = re.compile(r"ed_[0-9a-f]{20}")
_WHY = re.compile(r"chat:ct_[0-9a-f]{20}")
_CELL = re.compile(r"([A-Z]{1,2})([1-9][0-9]{0,4})")
_RANGE = re.compile(r"([A-Z]{1,2})([1-9][0-9]{0,4})(?::([A-Z]{1,2})([1-9][0-9]{0,4}))?")
_NUMBER = re.compile(r"-?(?:[0-9]{1,15}|[0-9]{1,3}(?:,[0-9]{3}){1,4})(?:\.[0-9]{1,10})?")
_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
_PERCENT = re.compile(r"-?[0-9]{1,6}(?:\.[0-9]{1,4})?%")
_LINK = re.compile(
    r"://|\bwww\.|@|\b[a-z0-9-]+\.(?:com|net|org|ph|io|co|app|me|ly|xyz|info|biz|link|site|online|gov|edu)\b",
    re.IGNORECASE,
)
_STRING = re.compile(r'"(?:[^"]|"")*"')  # a formula's text in quotes, where "" is a quote
# The names of functions that reach outside the spreadsheet, refused anywhere in a formula, in quotes or not
_REACHES = re.compile(
    r"(?<![A-Za-z0-9_.])(IMPORT[A-Z]*|IMAGE|HYPERLINK|GOOGLE[A-Z]*|DETECTLANGUAGE|ENCODEURL|SPARKLINE|WEBSERVICE|FILTERXML|AI)\s*\(",
    re.IGNORECASE,
)
_REACHES_NAMED = re.compile(
    r"(?<![A-Za-z0-9_.])(IMPORT[A-Z]*|IMAGE|HYPERLINK|GOOGLE[A-Z]*|DETECTLANGUAGE|ENCODEURL|SPARKLINE|WEBSERVICE|FILTERXML|AI)"
    r"(?![A-Za-z0-9_.])",
    re.IGNORECASE,
)
_FUNCTION = re.compile(r"([A-Za-z_][A-Za-z0-9_.]*)\s*\(")
SERIAL_ZERO = date(1899, 12, 30)  # day 0 of a date as Sheets holds it

# The functions a formula she writes may use: each works out a value from the spreadsheet's own cells. Left out on
# purpose: every function that reaches outside it or shows something from elsewhere (IMPORTRANGE, IMPORTXML,
# IMPORTHTML, IMPORTDATA, IMPORTFEED, IMAGE, HYPERLINK, GOOGLEFINANCE, GOOGLETRANSLATE, DETECTLANGUAGE, ENCODEURL,
# SPARKLINE, AI), and any function the owner named themselves
FUNCTIONS = frozenset(
    """
    ABS ACOS AND ARRAYFORMULA ASIN ATAN AVERAGE AVERAGEA AVERAGEIF AVERAGEIFS BYCOL BYROW CEILING CEILING.MATH CHAR
    CHOOSE CHOOSECOLS CHOOSEROWS CLEAN CODE COLUMN COLUMNS CONCAT CONCATENATE COS COUNT COUNTA COUNTBLANK COUNTIF
    COUNTIFS COUNTUNIQUE DATE DATEDIF DATEVALUE DAY DAYS DAYS360 DOLLAR DROP EDATE EOMONTH EVEN EXACT EXP FALSE FILTER
    FIND FIXED FLATTEN FLOOR FLOOR.MATH FV HLOOKUP HOUR HSTACK IF IFERROR IFNA IFS INDEX INDIRECT INT IPMT ISBLANK
    ISDATE ISERR ISERROR ISEVEN ISLOGICAL ISNA ISNONTEXT ISNUMBER ISODD ISOWEEKNUM ISTEXT LAMBDA LARGE LEFT LEN LET LN
    LOG LOG10 LOOKUP LOWER MAKEARRAY MAP MATCH MAX MAXA MAXIFS MEDIAN MID MIN MINA MINIFS MINUTE MMULT MOD MODE MONTH
    MROUND N NETWORKDAYS NETWORKDAYS.INTL NOT NOW NPER NPV ODD OFFSET OR PERCENTILE PERCENTRANK PI PMT POWER PPMT
    PRODUCT PROPER PV QUARTILE QUERY QUOTIENT RAND RANDBETWEEN RANK RANK.EQ RATE REDUCE REGEXEXTRACT REGEXMATCH
    REGEXREPLACE REPLACE REPT RIGHT ROUND ROUNDDOWN ROUNDUP ROW ROWS SCAN SEARCH SECOND SEQUENCE SIGN SIN SMALL SORT
    SORTN SPLIT SQRT STDEV STDEV.P STDEV.S STDEVP SUBSTITUTE SUBTOTAL SUM SUMIF SUMIFS SUMPRODUCT SUMSQ SWITCH T TAKE
    TAN TEXT TEXTJOIN JOIN TIME TOCOL TODAY TOROW TRANSPOSE TRIM TRUE TRUNC UNIQUE UPPER VALUE VAR VAR.P VAR.S VLOOKUP
    VSTACK WEEKDAY WEEKNUM WORKDAY WORKDAY.INTL WRAPCOLS WRAPROWS XLOOKUP XMATCH XOR YEAR YEARFRAC
    """.split()  # noqa: SIM905 - a list to read, kept in lines
)


class NotAnEdit(ValueError):
    """Why an edit is refused, in our words, field names and places only, never text from a sheet."""


# How a value she gives is read


@dataclass(frozen=True)
class Value:
    """One cell's new value, as plain code read what she gave: its kind and its text as it will be typed."""

    kind: str  # empty, text, number, date, percent or formula
    text: str

    def entered(self) -> str:
        """As it is sent to Sheets, which reads it as a person's typing: text with a ' first, so it stays text."""
        return "'" + self.text if self.kind == "text" else self.text

    def holds(self, typed: object) -> bool:
        """Whether a cell as Sheets holds it as typed (a date as its serial number) holds this value."""
        if self.kind == "empty":
            return typed is None or typed == ""
        if self.kind == "text":
            return isinstance(typed, str) and typed == self.text
        if self.kind == "formula":
            return isinstance(typed, str) and _formula_key(typed) == _formula_key(self.text)
        expected = self.number()
        if isinstance(typed, str):  # a cell kept as text shows what was typed
            return typed.strip() == self.text or _decimal(typed.replace(",", "")) == expected
        return not isinstance(typed, bool) and isinstance(typed, int | float) and _decimal(typed) == expected

    def number(self) -> Decimal | None:
        """A number, a date or a share as Sheets holds it: a date as its serial number, 12% as 0.12."""
        if self.kind == "number":
            return Decimal(self.text.replace(",", ""))
        if self.kind == "date":
            return Decimal((date.fromisoformat(self.text) - SERIAL_ZERO).days)
        if self.kind == "percent":
            return Decimal(self.text[:-1]) / 100
        return None

    def to_json(self) -> str:
        return self.text if self.kind != "text" or not _looks_typed(self.text) else "'" + self.text


def _decimal(value: object) -> Decimal | None:
    try:
        return Decimal(str(value))
    except InvalidOperation:
        return None


def _looks_typed(text: str) -> bool:
    """Whether text would be read as something other than text if typed as it is."""
    return (
        text == ""
        or text.startswith(("=", "'"))
        or any(p.fullmatch(text) for p in (_NUMBER, _DATE, _PERCENT))
    )


def _plain_text(text: str, where: str, most: int = TEXT_MAX) -> str:
    if len(text) > most:
        raise NotAnEdit(f"{where}: at most {most} characters")
    if any(unicodedata.category(ch).startswith("C") for ch in text):
        raise NotAnEdit(f"{where}: one line of plain text, with no tab, new line or hidden character")
    if _LINK.search(text):
        raise NotAnEdit(f"{where}: no link or email address")
    if notes.sensitive(text) or receipts.mask(text) != text:
        raise NotAnEdit(f"{where}: no code, password, PIN or number of 9 digits or more")
    return text


def value(given: str, where: str) -> Value:
    """What she gave for one cell, read as a person's typing would be. A text she means as text though it looks like a
    number or a formula starts with '. Raises NotAnEdit."""
    if not isinstance(given, str):
        raise NotAnEdit(f"{where}: a value is a string")
    text = given.strip()
    if text == "":
        return Value("empty", "")
    if text.startswith("'"):
        return Value("text", _plain_text(text[1:], where))
    if text.startswith("="):
        return Value("formula", formula(text, where))
    if _NUMBER.fullmatch(text):
        if sum(ch.isdigit() for ch in text.split(".")[0]) >= sheetmap.LONG_NUMBER:
            raise NotAnEdit(f"{where}: no number of 9 digits or more")
        return Value("number", text.replace(",", ""))
    if _DATE.fullmatch(text):
        try:
            date.fromisoformat(text)
        except ValueError:
            raise NotAnEdit(f"{where}: a date that exists, as YYYY-MM-DD") from None
        return Value("date", text)
    if _PERCENT.fullmatch(text):
        return Value("percent", text)
    return Value("text", _plain_text(text, where))


def _tokens(text: str, where: str) -> list[tuple[str, str]]:
    """A formula read left to right as Sheets reads it: ("text", ...) for each string in double quotes, where "" is a
    quote; ("tab", ...) for each tab named in single quotes, where '' is a quote, which must be followed by !; and
    ("code", ...) for the rest. A quote of either kind inside the other is part of it, so neither can hide code."""
    out: list[tuple[str, str]] = []
    code, i, n = [], 0, len(text)
    while i < n:
        ch = text[i]
        if ch not in "\"'":
            code.append(ch)
            i += 1
            continue
        j, inside = i + 1, []
        while True:
            if j >= n:
                raise NotAnEdit(f"{where}: a quote that isn't closed")
            if text[j] == ch:
                if j + 1 < n and text[j + 1] == ch:
                    inside.append(ch)
                    j += 2
                    continue
                break
            inside.append(text[j])
            j += 1
        if ch == "'" and not text.startswith("!", j + 1):
            raise NotAnEdit(f"{where}: a ' only around a tab's name, as 'My tab'!A1")
        out.append(("code", "".join(code)))
        code = []
        out.append(("text" if ch == '"' else "tab", "".join(inside)))
        out.append(
            ("code", "0" if ch == '"' else "T")
        )  # a number where the text was, a name where the tab was
        i = j + 1
    out.append(("code", "".join(code)))
    return out


def formula(text: str, where: str) -> str:
    """A formula she may write: one line, its quoted text with no link, address or secret, and its functions only those
    in FUNCTIONS. Raises NotAnEdit, naming a function only when it is one of ours or of Sheets' own, never words."""
    if len(text) > FORMULA_MAX:
        raise NotAnEdit(f"{where}: a formula of at most {FORMULA_MAX} characters")
    if any(unicodedata.category(ch).startswith("C") for ch in text):
        raise NotAnEdit(f"{where}: a formula on one line, with no hidden character")
    if _REACHES.search(text):  # anywhere, quotes and all: however it is read, no such name is written
        raise NotAnEdit(
            f"{where}: no function that reaches a page, an image, a link or another spreadsheet, even in quotes"
        )
    parts = _tokens(text, where)
    for kind, part in parts:
        if kind == "text":
            _plain_text(part, f"{where}: the text in quotes", FORMULA_MAX)
        elif kind == "tab":
            _plain_text(part, f"{where}: a tab's name", TAB_MAX)
            if '"' in part:
                raise NotAnEdit(f"{where}: a tab's name without a double quote")
    bare = "".join(part for kind, part in parts if kind == "code")
    if not bare.isascii():  # a function's name in letters of another width or script is not one we know
        raise NotAnEdit(f"{where}: outside quotes, only plain letters, digits and signs")
    if _REACHES_NAMED.search(bare):  # passed by its name, as MAP(B1:B2, IMAGE)
        raise NotAnEdit(f"{where}: no function that reaches a page, an image, a link or another spreadsheet")
    if _LINK.search(bare):
        raise NotAnEdit(f"{where}: no link or email address")
    if "[" in bare or "]" in bare:
        raise NotAnEdit(f"{where}: no reference to another spreadsheet")
    for name in _FUNCTION.findall(bare):
        if name.upper() not in FUNCTIONS:
            known = name.upper() if re.fullmatch(r"[A-Z0-9_.]{1,30}", name.upper()) else "that one"
            raise NotAnEdit(
                f"{where}: the function {known} isn't one you may write: only functions that work on this "
                "spreadsheet's own cells, never one that reaches a page, an image, a link or another spreadsheet"
            )
    if any(sheetmap._long(m[0]) for m in sheetmap._DIGITS.finditer(bare)):
        raise NotAnEdit(f"{where}: no number of 9 digits or more")
    return text


def _formula_key(text: str) -> str:
    """A formula as compared with what Sheets keeps of it: capitals and spaces outside quotes don't count, as Sheets
    writes a function's name in capitals."""
    parts, last = [], 0
    for m in _STRING.finditer(text):
        parts.append(re.sub(r"\s+", "", text[last : m.start()]).upper())
        parts.append(m[0])
        last = m.end()
    parts.append(re.sub(r"\s+", "", text[last:]).upper())
    return "".join(parts)


# Places


def col_number(letters: str) -> int:
    """A column's letters as its number from 1: A is 1, AA is 27."""
    n = 0
    for ch in letters:
        n = n * 26 + ord(ch) - 64
    return n


def place(row: int, col: int) -> str:
    """A cell's name from its row and column, each from 1."""
    return cell_name(row - 1, col - 1)


def rectangle(text: str, where: str) -> tuple[int, int, int, int]:
    """A range such as B5 or B5:D9 as (first row, first column, last row, last column), each from 1."""
    m = _RANGE.fullmatch(text) if isinstance(text, str) else None
    if not m:
        raise NotAnEdit(f"{where}: range: a cell such as B5, or a block such as B5:D9")
    r1, c1 = int(m[2]), col_number(m[1])
    r2, c2 = (int(m[4]), col_number(m[3])) if m[3] else (r1, c1)
    if r2 < r1 or c2 < c1:
        raise NotAnEdit(f"{where}: range: its first cell top left and its last bottom right")
    if r2 > ROWS_LIMIT or c2 > COLS_LIMIT:
        raise NotAnEdit(f"{where}: range: within row {ROWS_LIMIT} and column AZ")
    return r1, c1, r2, c2


# The edits


@dataclass(frozen=True)
class Edit:
    """One edit as plain code read it. `row` is the first row it sets, puts in or takes out, and `col` the first
    column it sets, each from 1; `count` the rows a delete takes out. A set's values fill its rectangle row by row; an
    insert's or a new tab's start at column A of their first row."""

    do: str
    file: str
    tab: str
    row: int = 1
    col: int = 1
    count: int = 0
    values: tuple[tuple[Value, ...], ...] = ()

    @property
    def cells(self) -> int:
        return sum(len(r) for r in self.values)

    @property
    def width(self) -> int:
        return max((len(r) for r in self.values), default=0)

    def range(self) -> str:
        """The cells it writes (or the rows it takes out), as A1 names."""
        if self.do == "delete_rows":
            return f"{self.row}:{self.row + self.count - 1}"
        if not self.values:
            return ""
        last_row, last_col = self.row + len(self.values) - 1, self.col + self.width - 1
        first = place(self.row, self.col)
        return (
            first if (last_row, last_col) == (self.row, self.col) else f"{first}:{place(last_row, last_col)}"
        )

    def to_json(self) -> dict:
        out: dict = {"do": self.do, "file": self.file, "tab": self.tab}
        if self.do in ("set", "insert_rows", "delete_rows"):
            out["row"] = self.row
        if self.do == "set":
            out["col"] = self.col
        if self.do == "delete_rows":
            out["count"] = self.count
        else:
            out["values"] = [[v.to_json() for v in r] for r in self.values]
        return out

    @staticmethod
    def from_json(j: object, where: str = "edit") -> "Edit":
        """One as a card keeps it, every rule checked again. Raises NotAnEdit."""
        if not isinstance(j, dict):
            raise NotAnEdit(f"{where}: an object")
        do = j.get("do")
        keys = {"set": {"do", "file", "tab", "row", "col", "values"},
                "insert_rows": {"do", "file", "tab", "row", "values"},
                "delete_rows": {"do", "file", "tab", "row", "count"},
                "add_tab": {"do", "file", "tab", "values"}}.get(do)  # fmt: skip
        if keys is None or set(j) != keys:
            raise NotAnEdit(f"{where}: not an edit of a kind she may make")
        values = j.get("values", [])
        if not isinstance(values, list) or not all(isinstance(r, list) for r in values):
            raise NotAnEdit(f"{where}: values: rows of strings")
        e = Edit(
            do, j["file"], j["tab"], j.get("row", 1), j.get("col", 1), j.get("count", 0),
            tuple(tuple(value(v, f"{where}: values") for v in r) for r in values),
        )  # fmt: skip
        e.check(where)
        return e

    def check(self, where: str) -> None:
        """Every rule an edit keeps on its own, before any sheet is read. Raises NotAnEdit."""
        if self.file not in FILES:
            raise NotAnEdit(f"{where}: file: budget or planner")
        if not isinstance(self.tab, str) or not 1 <= len(self.tab) <= TAB_MAX or self.tab != self.tab.strip():
            raise NotAnEdit(f"{where}: tab: a tab's exact name")
        if self.file == "budget" and self.tab == LOG_TAB:
            raise NotAnEdit(f"{where}: tab: the {LOG_TAB} tab is your log, which only your log writes")
        for n in (self.row, self.col, self.count):
            if not isinstance(n, int) or isinstance(n, bool):
                raise NotAnEdit(f"{where}: rows and columns are whole numbers")
        if not 1 <= self.row <= ROWS_LIMIT or not 1 <= self.col <= COLS_LIMIT:
            raise NotAnEdit(f"{where}: row: from 1 to {ROWS_LIMIT}")
        if self.do == "delete_rows":
            if not 1 <= self.count <= ROWS_MAX or self.values:
                raise NotAnEdit(f"{where}: count: from 1 to {ROWS_MAX} rows, and no values")
            return
        if self.do == "set" and (not self.values or not all(self.values)):
            raise NotAnEdit(f"{where}: values: at least one row, each with at least one value")
        if self.do == "insert_rows" and not self.values:
            raise NotAnEdit(f"{where}: values: a list for each row to put in, [] for an empty one")
        if self.do == "set":
            if len({len(r) for r in self.values}) != 1 or self.cells > SET_MAX:
                raise NotAnEdit(f"{where}: values: one value for each cell of the range, at most {SET_MAX}")
            if self.row + len(self.values) - 1 > ROWS_LIMIT or self.col + self.width - 1 > COLS_LIMIT:
                raise NotAnEdit(f"{where}: range: within row {ROWS_LIMIT} and column AZ")
        else:
            if self.col != 1 or len(self.values) > ROWS_MAX or self.width > WIDTH_MAX:
                raise NotAnEdit(f"{where}: values: at most {ROWS_MAX} rows, each from column A to Z")
            if self.do == "add_tab":
                _plain_text(self.tab, f"{where}: tab", TAB_MAX)
                if self.row != 1 or any(ch in self.tab for ch in "'\"[]*?/\\:"):
                    raise NotAnEdit(f"{where}: tab: a name without ' \" [ ] * ? / \\ or :")
            if self.do == "insert_rows" and self.row + len(self.values) - 1 > ROWS_LIMIT:
                raise NotAnEdit(f"{where}: row: within row {ROWS_LIMIT}")


def edits(given: Sequence[Edit]) -> tuple[Edit, ...]:
    """A card's edits, checked together: EDITS_MAX at most, CELLS_MAX cells in all, and a new tab made once."""
    if not 1 <= len(given) <= EDITS_MAX:
        raise NotAnEdit(f"edits: from 1 to {EDITS_MAX} on one card")
    if sum(e.cells for e in given) > CELLS_MAX:
        raise NotAnEdit(f"edits: at most {CELLS_MAX} cells on one card")
    made = [(e.file, e.tab) for e in given if e.do == "add_tab"]
    if len(made) != len(set(made)):
        raise NotAnEdit("edits: a new tab is made once")
    return tuple(given)


# Grids: a tab's cells as Sheets gives them, a list of rows, each a list of cells; empty rows and cells at the end
# left out


Grid = list[list]


def at(grid: Sequence[Sequence[object]], row: int, col: int) -> object:
    """The cell at (row, col), each from 1, or "" beyond what was given."""
    if row - 1 >= len(grid):
        return ""
    r = grid[row - 1]
    return r[col - 1] if col - 1 < len(r) else ""


def row_of(grid: Sequence[Sequence[object]], row: int) -> list:
    """One row from 1, with its empty cells at the end left out."""
    cells = list(grid[row - 1]) if row - 1 < len(grid) else []
    while cells and cells[-1] in ("", None):
        cells.pop()
    return cells


def trimmed(grid: Sequence[Sequence[object]]) -> Grid:
    """The grid with empty cells and rows at the end left out, so the same cells give the same grid."""
    rows = [row_of(grid, n) for n in range(1, len(grid) + 1)]
    while rows and not rows[-1]:
        rows.pop()
    return rows


def seen_hash(grid: Sequence[Sequence[object]]) -> str:
    """A hash of a tab as typed, from its cells alone. Raises NotAnEdit for a tab too big for a card."""
    text = json.dumps(trimmed(grid), ensure_ascii=False, separators=(",", ":"))
    if len(text) > SEEN_MAX:
        raise NotAnEdit("that tab is too big for a card")
    return hashlib.sha256(text.encode()).hexdigest()


def same_row(a: Sequence[object], b: Sequence[object]) -> bool:
    """Whether two rows hold the same, where two formulas count as one: Sheets moves what a formula reads when rows
    above it come and go."""
    a, b = list(a), list(b)
    while a and a[-1] in ("", None):
        a.pop()
    while b and b[-1] in ("", None):
        b.pop()
    if len(a) != len(b):
        return False
    for x, y in zip(a, b, strict=True):
        if isinstance(x, str) and isinstance(y, str) and x.startswith("=") and y.startswith("="):
            continue
        if x != y and not (_is_number(x) and _is_number(y) and _decimal(x) == _decimal(y)):
            return False
    return True


def _is_number(x: object) -> bool:
    return isinstance(x, int | float) and not isinstance(x, bool)


def holds_row(grid: Sequence[Sequence[object]], row: int, values: Sequence[Value]) -> bool:
    """Whether a row holds exactly these values from column A, and nothing after them."""
    cells = row_of(grid, row)
    if len(cells) > len(values) and any(c not in ("", None) for c in cells[len(values) :]):
        return False
    return all(v.holds(at(grid, row, c)) for c, v in enumerate(values, 1))


def typed_value(typed: object) -> str:
    """A cell as Sheets held it as typed, as it is typed back to put it back: a formula as itself, text with ' first,
    a number or a date's serial number as its digits."""
    if typed is None or typed == "":
        return ""
    if isinstance(typed, bool):
        return "TRUE" if typed else "FALSE"
    if _is_number(typed):
        return format(_decimal(typed).normalize(), "f") if isinstance(typed, float) else str(typed)
    text = str(typed)
    return text if text.startswith("=") else "'" + text


def holds_typed(typed: object, was: object, moved: bool = False) -> bool:
    """Whether a cell as typed now holds what an earlier read of it held. With `moved`, when rows of its tab came and
    went since, any formula holds a formula, as Sheets moves what a formula reads and can't move it back."""
    if was in ("", None):
        return typed in ("", None)
    if _is_number(was) and _is_number(typed):
        return _decimal(was) == _decimal(typed)
    if isinstance(was, str) and was.startswith("=") and isinstance(typed, str):
        return _formula_key(was) == _formula_key(typed) or (moved and typed.startswith("="))
    return typed == was


# The card


@dataclass(frozen=True)
class Seen:
    """A tab a card touches, as plain code read it when the card was made: a hash of it as typed, or "" for a tab
    that wasn't there, which only a new tab may be."""

    file: str
    tab: str
    hash: str


@dataclass(frozen=True)
class Before:
    """What one edit changes as it stood when the card was made, as the owner saw it: for a set, each cell's text
    shown; for a delete, each row's cells shown; for an insert, the row it goes above, shown. Text from the sheet, kept
    for the owner to read, never read as an instruction."""

    cells: tuple[tuple[str, ...], ...] = ()


@dataclass(frozen=True)
class Card:
    card_id: str
    made_at: str
    why: str  # chat:ct_..., the turn she made it in
    edits: tuple[Edit, ...]
    before: tuple[Before, ...]
    seen: tuple[Seen, ...]

    def as_json(self) -> str:
        """Sorted keys and no spaces: the text the fingerprint is worked out from."""
        body = {
            "card_id": self.card_id, "made_at": self.made_at, "why": self.why,
            "edits": [e.to_json() for e in self.edits], "before": [[list(r) for r in b.cells] for b in self.before],
            "seen": [[s.file, s.tab, s.hash] for s in self.seen],
        }  # fmt: skip
        return json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False)

    def fingerprint(self) -> str:
        return hashlib.sha256(self.as_json().encode()).hexdigest()

    @property
    def cells(self) -> int:
        """Cells it writes, and rows it takes out, counted once each: what the owner says yes to, as a count."""
        return sum(e.cells for e in self.edits) + sum(e.count for e in self.edits)


def card(card_id: str, made_at: str, why: str, given: Sequence[Edit], before: Sequence[Before],
         seen: Sequence[Seen]) -> Card:  # fmt: skip
    """A card, every rule checked. Raises NotAnEdit."""
    out = Card(card_id, made_at, why, edits(given), tuple(before), tuple(seen))
    shaped(out)
    return out


def shaped(c: Card) -> None:
    """Every rule of a card's shape. Raises NotAnEdit."""
    if not _ID.fullmatch(c.card_id) or not _WHY.fullmatch(c.why):
        raise NotAnEdit("card: its ID and where it came from")
    if not isinstance(c.made_at, str) or len(c.made_at) > 40:
        raise NotAnEdit("card: when it was made")
    edits(c.edits)
    for n, e in enumerate(c.edits, 1):
        e.check(f"edit {n}")
    if len(c.before) != len(c.edits):
        raise NotAnEdit("card: what each edit changes")
    for b in c.before:
        if len(b.cells) > ROWS_MAX + SET_MAX or not all(
            isinstance(x, str) and len(x) <= TEXT_MAX for r in b.cells for x in r
        ):
            raise NotAnEdit("card: what an edit changes")
    touched = {(e.file, e.tab) for e in c.edits}
    seen = {(s.file, s.tab) for s in c.seen}
    if seen != touched or len(seen) != len(c.seen):
        raise NotAnEdit("card: each tab it touches, once")
    for s in c.seen:
        if not (s.hash == "" or re.fullmatch(r"[0-9a-f]{64}", s.hash)):
            raise NotAnEdit("card: a tab's hash")


def from_json(text: str) -> Card:
    """A card as her site keeps it, every rule checked again. Raises NotAnEdit."""
    try:
        j = json.loads(text)
    except ValueError:
        raise NotAnEdit("card: not JSON") from None
    if not isinstance(j, dict) or set(j) != {"card_id", "made_at", "why", "edits", "before", "seen"}:
        raise NotAnEdit("card: not a card")
    if not all(isinstance(j[k], list) for k in ("edits", "before", "seen")):
        raise NotAnEdit("card: not a card")
    try:
        before = tuple(Before(tuple(tuple(r) for r in b)) for b in j["before"])
        seen = tuple(Seen(*s) for s in j["seen"])
    except TypeError:
        raise NotAnEdit("card: not a card") from None
    out = Card(j["card_id"], j["made_at"], j["why"],
               tuple(Edit.from_json(e, f"edit {n}") for n, e in enumerate(j["edits"], 1)), before, seen)  # fmt: skip
    shaped(out)
    if out.as_json() != json.dumps(j, sort_keys=True, separators=(",", ":"), ensure_ascii=False):
        raise NotAnEdit("card: not as it was made")
    return out


# The sheet as a card leaves it, before any write: where each edit's cells are, so the card is checked whole first


def on_tab(grid: Grid | None, e: Edit, where: str, held: set[tuple[int, int]] = frozenset()) -> Grid:
    """The tab as `e` leaves it, from the tab as the edits before it left it (None for a tab not there), as typed:
    each value as it will be held. Refuses an edit that doesn't fit the tab: a tab to make that is there, a tab to
    change that isn't, rows to take out beyond its last, or a cell held back (`held`, (row, col) from 1, as they
    stood before this edit) written over or taken out. Raises NotAnEdit."""
    if e.do == "add_tab":
        if grid is not None:
            raise NotAnEdit(f"{where}: a tab of that name is there already")
        return [[_as_held(v) for v in r] for r in e.values]
    if grid is None:
        raise NotAnEdit(f"{where}: tab: no tab has that exact name; the names are in the first message")
    out = [list(r) for r in grid]
    if e.do == "set":
        for dr, r in enumerate(e.values):
            for dc, v in enumerate(r):
                row, col = e.row + dr, e.col + dc
                if (row, col) in held:
                    raise NotAnEdit(
                        f"{where}: {place(row, col)} is a cell held back, which you never write over"
                    )
                while len(out) < row:
                    out.append([])
                while len(out[row - 1]) < col:
                    out[row - 1].append("")
                out[row - 1][col - 1] = _as_held(v)
        return out
    if e.do == "insert_rows":
        if e.row > len(trimmed(out)) + 1:
            raise NotAnEdit(f"{where}: row: at most the row after the tab's last, {len(trimmed(out)) + 1}")
        while len(out) < e.row - 1:
            out.append([])
        return out[: e.row - 1] + [[_as_held(v) for v in r] for r in e.values] + out[e.row - 1 :]
    last = len(trimmed(out))
    if e.row + e.count - 1 > last:
        raise NotAnEdit(f"{where}: rows: the tab's last row with anything in it is {last}")
    if any(e.row <= r < e.row + e.count for r, _ in held):
        raise NotAnEdit(f"{where}: those rows hold a cell held back, which you never take out")
    return out[: e.row - 1] + out[e.row - 1 + e.count :]


def _as_held(v: Value) -> object:
    """A value as Sheets will hold it as typed, near enough to place it: a number as a number."""
    n = v.number()
    return v.text if n is None else (int(n) if n == n.to_integral_value() else float(n))


def moved_held(held: set[tuple[int, int]], e: Edit) -> set[tuple[int, int]]:
    """The cells held back, (row, col) from 1, where they are after `e`."""
    if e.do == "insert_rows":
        return {(r + len(e.values) if r >= e.row else r, c) for r, c in held}
    if e.do == "delete_rows":
        return {
            (r - e.count if r >= e.row + e.count else r, c)
            for r, c in held
            if not e.row <= r < e.row + e.count
        }
    if e.do == "set":
        return held
    return set()


def shown_before(shown: Sequence[Sequence[object]], e: Edit) -> Before:
    """What `e` changes as the owner sees it now, from the tab as shown after the edits before it, as text."""

    def text(row: int, col: int) -> str:
        return str(at(shown, row, col)).strip()[:TEXT_MAX]

    if e.do == "set":
        return Before(tuple(tuple(text(e.row + dr, e.col + dc) for dc in range(e.width)) for dr in
                            range(len(e.values))))  # fmt: skip
    if e.do == "delete_rows":
        return Before(tuple(tuple(str(x).strip()[:TEXT_MAX] for x in row_of(shown, r)[:WIDTH_MAX])
                            for r in range(e.row, e.row + e.count)))  # fmt: skip
    if e.do == "insert_rows" and e.row > 1:
        return Before((tuple(str(x).strip()[:TEXT_MAX] for x in row_of(shown, e.row - 1)[:WIDTH_MAX]),))
    return Before()


def shown_after(shown: Grid | None, e: Edit) -> Grid:
    """The tab as shown after `e`, near enough for the next edit's Before: a new value as she gave it."""
    grid = [list(r) for r in (shown or [])] if e.do != "add_tab" else []
    new = [[v.text for v in r] for r in e.values]
    if e.do == "delete_rows":
        return grid[: e.row - 1] + grid[e.row - 1 + e.count :]
    if e.do == "add_tab":
        return new
    while len(grid) < e.row - 1:
        grid.append([])
    if e.do == "insert_rows":
        return grid[: e.row - 1] + new + grid[e.row - 1 :]
    for dr, r in enumerate(new):
        while len(grid) < e.row + dr:
            grid.append([])
        cells = grid[e.row + dr - 1]
        while len(cells) < e.col + len(r) - 1:
            cells.append("")
        cells[e.col - 1 : e.col - 1 + len(r)] = r
    return grid


def days(serial: int) -> date:
    return SERIAL_ZERO + timedelta(days=serial)
