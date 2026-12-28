"""Reads a planner laid out the way people lay one out in Sheets: month blocks of day numbers with events typed under
them, and plain tables for a trip, a wishlist or goals.

Build plan, Phase 1 spike 3. The input is what the two Sheets reads return through Fly: the values read gives rows of
the text the owner sees, with empty cells at the end of a row left off, and the layout read gives the merged ranges and
which cells are crossed out. Without the layout read, an event merged across three days reads as one day and a
crossed-out event reads as still on, so both come in as arguments and a reader without them says what it can't see.

Prices are written in brackets, as in "Rent [12k]". This file works out amounts, dates and where each came from. It
decides nothing about money: what is coming and what has no budget line is the look-ahead's job.
"""

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation

MAX_CELLS = 20_000  # a planner bigger than this is read by no one: the reader stops and says so
MAX_TEXT = 200  # characters kept from one line of a cell
MAX_AMOUNT_TEXT = 40  # an amount is short: longer text is never read as one
MAX_DIGITS = 15  # digits before the point: up to 999 trillion pesos, far inside what Decimal holds exactly

_MONTHS = ("january", "february", "march", "april", "may", "june", "july", "august", "september", "october",
           "november", "december")  # fmt: skip
_DAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
_MONTH = (
    r"(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sept?(?:ember)?|oct(?:ober)?"
    r"|nov(?:ember)?|dec(?:ember)?)\.?"
)
_MONTH_HEADER = re.compile(rf"^{_MONTH},?(?:\s+((?:19|20)\d\d))?$", re.IGNORECASE)
_DAY_NUMBER = re.compile(rf"^(?:{_MONTH}\s+)?(\d{{1,2}})(?:st|nd|rd|th)?$", re.IGNORECASE)
_TEXT_DATE = re.compile(
    rf"^(?:(mon|tue|wed|thu|fri|sat|sun)\w*\.?,?\s+)?{_MONTH}\s+(\d{{1,2}})\b", re.IGNORECASE
)
_YEAR = re.compile(r"\b((?:19|20)\d\d)\b")
_BRACKETS = re.compile(r"\[([^\[\]]*)\]")
_AMOUNT = re.compile(
    r"^(?P<about>~|around|about|approx\.?|est\.?)?\s*(?:₱|php|p)?\s*"
    r"(?P<low>\d[\d,]*(?:\.\d+)?)\s*(?P<low_k>k)?(?:\s*(?:-|–|to)\s*(?:₱|php|p)?\s*(?P<high>\d[\d,]*(?:\.\d+)?)\s*(?P<k>k)?)?$",
    re.IGNORECASE,
)
_ERROR = re.compile(r"^#(?:VALUE!|REF!|DIV/0!|N/A|NAME\?|NUM!|NULL!|ERROR!|SPILL!|CALC!)")
_MONEY_HEADERS = {"est", "estimate", "estimated", "price", "cost", "amount", "actual", "budget", "target", "saved",
                  "spent"}  # fmt: skip


@dataclass(frozen=True)
class Price:
    """An amount in pesos. A range such as [2-3k] keeps both ends; [~500] is marked as a guess."""

    low: Decimal
    high: Decimal
    guess: bool = False


@dataclass(frozen=True)
class Merge:
    """A merged range from the layout read, as Sheets gives it: rows and columns counted from 0, ends excluded."""

    start_row: int
    end_row: int
    start_col: int
    end_col: int

    @classmethod
    def from_sheets(cls, grid_range: Mapping[str, int]) -> "Merge":
        return cls(
            grid_range.get("startRowIndex", 0),
            grid_range["endRowIndex"],
            grid_range.get("startColumnIndex", 0),
            grid_range["endColumnIndex"],
        )


@dataclass(frozen=True)
class Event:
    """One line of a calendar cell, with the day it sits under. `last_day` is later only when the cell is merged
    across days; `crossed_out` is None when the layout read wasn't given, because then nobody knows."""

    tab: str
    cell: str
    day: date
    last_day: date
    title: str
    price: Price | None
    words: tuple[str, ...]  # bracketed words that aren't amounts, such as "paid"
    crossed_out: bool | None


@dataclass(frozen=True)
class Row:
    """One row of a table tab. Money columns are read as amounts; `day` comes from a first column of dates, carried
    down over the rows under it."""

    tab: str
    line: int  # the row's number in the sheet, from 1
    cells: Mapping[str, str]
    amounts: Mapping[str, Price | None]
    day: date | None


@dataclass(frozen=True)
class Problem:
    """Something the reader could not read, or a place where the sheet disagrees with itself."""

    tab: str
    cell: str
    kind: str  # one of KINDS
    detail: str = ""


KINDS = {
    "too_big": "The tab is larger than the reader takes, so nothing in it was read",
    "no_year": "A month heading has no year, and the tab's name has none either",
    "wrong_weekday": "A day number sits under the wrong day of the week for its month and year",
    "out_of_order": "A day number doesn't follow the one before it",
    "no_day": "Text sits under an empty day box",
    "outside": "Text sits outside the seven day columns",
    "unread_price": "Something in brackets looks like an amount but couldn't be read",
    "text_amount": "A money column holds text that isn't an amount",
    "total_differs": "A Total row doesn't match the amounts above it",
    "formula_error": "A formula shows an error instead of a number",
    "date_differs": "A date written in the text doesn't match the day it sits under",
    "no_layout": "The layout read wasn't given, so merged days and crossed-out text can't be seen",
    "no_weekdays": "A month has no row of day names under its heading, so none of its days could be placed",
}


@dataclass
class Planner:
    events: list[Event] = field(default_factory=list)
    rows: list[Row] = field(default_factory=list)
    problems: list[Problem] = field(default_factory=list)


def cell_name(row: int, col: int) -> str:
    """A1-style name for a cell counted from 0: (9, 6) is G10."""
    letters = ""
    col += 1
    while col:
        col, rest = divmod(col - 1, 26)
        letters = chr(65 + rest) + letters
    return f"{letters}{row + 1}"


def read_amount(text: str) -> Price | None:
    """2k, 1.5k, P8,200, ₱6,400, ~500, 2-3k or around 7-8k. Anything else is not an amount, and neither is text over
    MAX_AMOUNT_TEXT characters or a number over MAX_DIGITS digits before its point, so nothing typed in a cell can make
    the sums that follow lose a digit or fail."""
    text = text.strip()
    m = _AMOUNT.match(text) if len(text) <= MAX_AMOUNT_TEXT else None
    if not m or any(len(n.replace(",", "").split(".")[0]) > MAX_DIGITS for n in (m["low"], m["high"] or "")):
        return None
    try:
        low, high = Decimal(m["low"].replace(",", "")), Decimal((m["high"] or m["low"]).replace(",", ""))
        thousand = Decimal(1000)
        if m["high"]:  # in 2-3k the k belongs to both ends; in 1.5k-2k each has its own
            high *= thousand if m["k"] else 1
            low *= thousand if (m["low_k"] or m["k"]) else 1
        elif m["low_k"]:
            low = high = low * thousand
        return Price(_whole(low), _whole(high), bool(m["about"]))
    except InvalidOperation:
        return None


def _whole(amount: Decimal) -> Decimal:
    """1.5k is 1500, not 1500.0."""
    return amount.quantize(Decimal(1)) if amount == amount.to_integral_value() else amount.normalize()


def read_planner(
    tabs: Mapping[str, Sequence[Sequence[object]]],
    merges: Mapping[str, Iterable[Merge]] | None = None,
    crossed_out: Mapping[str, Iterable[tuple[int, int]]] | None = None,
) -> Planner:
    """Read every tab. A tab with a month heading is a calendar; any other tab is a table.

    `merges` and `crossed_out` come from the layout read, by tab name, with rows and columns counted from 0. Leave them
    out when that read wasn't made, and each calendar says so with a `no_layout` problem.
    """
    planner = Planner()
    for name, values in tabs.items():
        rows = _clean(values)
        if sum(len(r) for r in rows) > MAX_CELLS:
            planner.problems.append(Problem(name, "A1", "too_big", f"more than {MAX_CELLS} cells"))
            continue
        tab_merges = None if merges is None else list(merges.get(name, ()))
        tab_struck = None if crossed_out is None else {(int(r), int(c)) for r, c in crossed_out.get(name, ())}
        if any(_month_heading(r) for r in rows):
            _read_calendar(planner, name, rows, tab_merges, tab_struck)
        else:
            _read_table(planner, name, rows)
    return planner


def _clean(values: Sequence[Sequence[object]]) -> list[list[str]]:
    """Every row as text, as wide as the widest. Sheets leaves off empty cells at the end of a row."""
    rows = [["" if v is None else str(v).strip() for v in row] for row in values]
    width = max((len(r) for r in rows), default=0)
    return [r + [""] * (width - len(r)) for r in rows]


def _month_heading(row: Sequence[str]) -> tuple[int, int | None] | None:
    """(month, year) when the row holds only a month name, perhaps with a year."""
    filled = [v for v in row if v]
    if len(filled) != 1:
        return None
    m = _MONTH_HEADER.match(filled[0])
    if not m:
        return None
    return _month_number(m[1]), (int(m[2]) if m[2] else None)


def _month_number(name: str) -> int:
    name = name.lower().rstrip(".")
    return next(i for i, full in enumerate(_MONTHS, 1) if full.startswith(name[:3]))


def _weekday_columns(row: Sequence[str]) -> dict[int, int]:
    """Column to day of the week (Monday is 0) when the row is a line of day names, such as SUN MON TUE."""
    found = {}
    for col, text in enumerate(row):
        word = text.lower().rstrip(".")
        if not word:
            continue
        match = [i for i, d in enumerate(_DAYS) if len(word) >= 3 and d.startswith(word)]
        if not match:
            return {}
        found[col] = match[0]
    return found if len(found) >= 5 else {}


def _read_calendar(
    planner: Planner,
    tab: str,
    rows: list[list[str]],
    merges: list[Merge] | None,
    struck: set[tuple[int, int]] | None,
) -> None:
    if merges is None or struck is None:
        planner.problems.append(Problem(tab, "A1", "no_layout"))
    tab_year = _YEAR.search(tab)
    month = year = None
    weekdays: dict[int, int] = {}
    days: dict[int, date] = {}
    unplaced: str | None = None  # the heading of a month whose row of day names hasn't been found yet

    def no_weekdays() -> None:
        # A month read with no row of day names places nothing: said, so an empty month is never taken as a quiet one
        if unplaced is not None:
            planner.problems.append(Problem(tab, unplaced, "no_weekdays"))

    for r, row in enumerate(rows):
        heading = _month_heading(row)
        if heading:
            no_weekdays()
            month, year = heading
            unplaced = cell_name(r, row.index(next(v for v in row if v)))
            if year is None and tab_year:
                year = int(tab_year[1])
            if year is None:
                planner.problems.append(Problem(tab, unplaced, "no_year"))
                unplaced = None  # said once, as no_year
            weekdays, days = {}, {}
            continue
        if month is None or year is None:
            continue
        if not weekdays:
            weekdays = _weekday_columns(row)
            if weekdays:
                unplaced = None
            continue
        numbers = _day_numbers(row, weekdays, month)
        if numbers:
            days = _check_days(planner, tab, r, numbers, weekdays, year, month, days)
            continue
        for c, text in enumerate(row):
            if not text:
                continue
            if c not in weekdays:
                planner.problems.append(Problem(tab, cell_name(r, c), "outside", text[:MAX_TEXT]))
            elif c not in days:
                planner.problems.append(Problem(tab, cell_name(r, c), "no_day", text[:MAX_TEXT]))
            else:
                last = _last_day(r, c, days, merges)
                crossed = None if struck is None else (r, c) in struck
                for line in text.splitlines():
                    if line.strip():
                        _add_event(planner, tab, cell_name(r, c), days[c], last, line, crossed)
    no_weekdays()


def _day_numbers(row: Sequence[str], weekdays: Mapping[int, int], month: int) -> dict[int, int]:
    """Column to day of the month when every filled day box holds a day number ("5", "5th" or "Feb 5")."""
    found = {}
    for c in weekdays:
        text = row[c] if c < len(row) else ""
        if not text:
            continue
        m = _DAY_NUMBER.match(text)
        if not m or not 1 <= int(m[2]) <= 31 or (m[1] and _month_number(m[1]) != month):
            return {}
        found[c] = int(m[2])
    return found


def _check_days(
    planner: Planner,
    tab: str,
    r: int,
    numbers: Mapping[int, int],
    weekdays: Mapping[int, int],
    year: int,
    month: int,
    before: Mapping[int, date],
) -> dict[int, date]:
    """The dates of a row of day numbers, and a problem for each one on the wrong weekday or out of order."""
    days = {}
    previous = max(before.values(), default=None)
    for c, number in sorted(numbers.items()):
        try:
            day = date(year, month, number)
        except ValueError:
            planner.problems.append(
                Problem(tab, cell_name(r, c), "wrong_weekday", f"{number} isn't a day of the month")
            )
            continue
        if day.weekday() != weekdays[c]:
            planner.problems.append(
                Problem(
                    tab, cell_name(r, c), "wrong_weekday", f"{day.isoformat()} is a {_DAYS[day.weekday()]}"
                )
            )
        if previous and day != previous + timedelta(days=1):
            planner.problems.append(Problem(tab, cell_name(r, c), "out_of_order", day.isoformat()))
        previous = day
        days[c] = day
    return days


def _last_day(r: int, c: int, days: Mapping[int, date], merges: list[Merge] | None) -> date:
    """The last day a cell covers: its own day, or the day of the last column it is merged across."""
    for m in merges or ():
        if m.start_row == r and m.start_col == c:
            covered = [days[col] for col in range(c, m.end_col) if col in days]
            return max(covered, default=days[c])
    return days[c]


def _add_event(
    planner: Planner, tab: str, cell: str, day: date, last: date, line: str, crossed: bool | None
) -> None:
    price, words = None, []
    for inside in _BRACKETS.findall(line):
        amount = read_amount(inside)
        if amount and price is None:
            price = amount
        elif amount or re.search(r"\d", inside):
            planner.problems.append(Problem(tab, cell, "unread_price", inside[:MAX_TEXT]))
        elif inside.strip():
            words.append(inside.strip().lower())
    title = " ".join(_BRACKETS.sub(" ", line).split())[:MAX_TEXT]
    written = _TEXT_DATE.match(title)
    if written and (_month_number(written[2]), int(written[3])) != (day.month, day.day):
        planner.problems.append(Problem(tab, cell, "date_differs", f"{written[0]} under {day.isoformat()}"))
    planner.events.append(Event(tab, cell, day, last, title, price, tuple(words), crossed))


def _read_table(planner: Planner, tab: str, rows: list[list[str]]) -> None:
    """A heading row (three or more labels and no amounts), then one row per item. A row whose first cell is
    "Total" is checked against the amounts above it instead of being read as an item."""
    start = next((i for i, r in enumerate(rows) if _is_heading(r)), None)
    if start is None:
        return
    year_match = next((_YEAR.search(v) for r in rows[:start] for v in r if _YEAR.search(v)), None)
    year = int(year_match[1]) if year_match else None
    names = [h or f"column {i + 1}" for i, h in enumerate(rows[start])]
    money = [i for i, h in enumerate(names) if re.sub(r"[^a-z]", "", h.lower()) in _MONEY_HEADERS]
    carried = ""
    items: list[Row] = []
    for r in range(start + 1, len(rows)):
        row = rows[r]
        if not any(row):
            continue
        for c, text in enumerate(row):
            if _ERROR.match(text):
                planner.problems.append(Problem(tab, cell_name(r, c), "formula_error", text[:MAX_TEXT]))
        if row[0].lower().startswith("total"):
            _check_total(planner, tab, r, row, [(c, names[c]) for c in money], items)
            continue
        if row[0]:
            carried = row[0]
            _check_weekday(planner, tab, r, carried, year)
        cells = {names[c]: (carried if c == 0 else text)[:MAX_TEXT] for c, text in enumerate(row)}
        amounts = {names[c]: _table_amount(planner, tab, r, c, row[c]) for c in money}
        items.append(Row(tab, r + 1, cells, amounts, _table_day(carried, year)))
    planner.rows.extend(items)


def _is_heading(row: Sequence[str]) -> bool:
    filled = [v for v in row if v]
    return len(filled) >= 3 and not any(read_amount(v) or re.search(r"\d", v) for v in filled)


def _table_amount(planner: Planner, tab: str, r: int, c: int, text: str) -> Price | None:
    if not text or _ERROR.match(text):
        return None
    inside = _BRACKETS.fullmatch(text)
    amount = read_amount(inside[1] if inside else text)
    if amount is None:
        planner.problems.append(Problem(tab, cell_name(r, c), "text_amount", text[:MAX_TEXT]))
    return amount


def _table_day(text: str, year: int | None) -> date | None:
    m = _TEXT_DATE.match(text)
    if not m or year is None:
        return None
    try:
        return date(year, _month_number(m[2]), int(m[3]))
    except ValueError:
        return None


def _check_weekday(planner: Planner, tab: str, r: int, text: str, year: int | None) -> None:
    """In "Fri, Feb 12", Friday has to be the day Feb 12 falls on."""
    m, day = _TEXT_DATE.match(text), _table_day(text, year)
    if m and m[1] and day and not _DAYS[day.weekday()].startswith(m[1].lower()):
        planner.problems.append(
            Problem(tab, cell_name(r, 0), "wrong_weekday", f"{day.isoformat()} is a {_DAYS[day.weekday()]}")
        )


def _check_total(
    planner: Planner, tab: str, r: int, row: Sequence[str], money: list[tuple[int, str]], items: list[Row]
) -> None:
    for c, name in money:
        stated = read_amount(row[c]) if row[c] else None
        if stated is None:
            continue
        found = [item.amounts.get(name) for item in items]
        low = sum((p.low for p in found if p), Decimal(0))
        high = sum((p.high for p in found if p), Decimal(0))
        if not low <= stated.low <= high:
            span = f"{low:,}" if low == high else f"{low:,} to {high:,}"
            planner.problems.append(
                Problem(
                    tab,
                    cell_name(r, c),
                    "total_differs",
                    f"the sheet says {stated.low:,}; the items add to {span}",
                )
            )
