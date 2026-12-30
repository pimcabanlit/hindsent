"""Her map of the owner's planner, every tab of it, whatever its layout (build plan, Phase 4, task 8, part 1; CLAUDE.md,
Core principle: any layout, any tab). Spike 3's reader (`planner.py`) reads one shape: a month heading, a row of day
names, then rows of day numbers. Pim's own planner has no row of day names, so it read nothing. So she reads the
planner's tabs once, and again when its layout changes, and names in fixed fields where its days are; plain code checks
every cell she names, the owner says yes, and from then on plain code reads the planner by that map (`read`).

- **What she is given** (`seen`): every tab, each cell that holds anything by its place and as the owner sees it, cut
  and capped as the budget's map is (`sheetmap.seen`, with more rows a tab), with a cell that looks like a password, a
  PIN or a full card or account number held back.
- **What she hands in** (`Given`), two kinds of thing, in any tab and as many as the planner holds:
  - a **month** of a calendar of any grid: the cell of its heading, which month and year it is (with the cell that
    says the year, when the heading doesn't), the cell of its 1st, the columns of its week in their order, and whether
    each day number sits in a cell of its own with the entries under it, or at the start of the cell its entries are
    in. Months side by side, one under another or one a tab are all the same to it, with or without day names.
  - a **dated list**: the column of its dates, the order a date is written in (a month first, a day first or a year
    first), the columns whose text makes an entry, a column of amounts when it has one, and the first row.
- **What plain code checks** (`check`): each cell she names was shown to her and holds what she says. A heading names
  her month and no other, and her year is said by it, by the cell she names or by the tab's name, and is within a year
  of any year the tab's name says. Counting from the 1st, every day of the month is found where the count puts it,
  week by week down the columns she named, and the cell after the last day doesn't go on counting, so a heading can't
  be paired with another month's days. With seven columns, the 1st falls on its weekday for a week that starts on a
  Sunday or a Monday, or under its own name in a row of day names, and the week starts on the same day in every month
  of a tab. No two months share a day's cells, though a week can hold the end of one month and the start of the next.
  Every date in a list reads in the order she gave, or most do and none could be read another way, and a date with no
  year has one she can point at. A refusal names fields and cells only, never text from the sheet.
- **What is kept** (`Map`): places, columns and numbers only, never the planner's text, and the layout's hash
  (`layout`): the tabs' names and every cell that reads as a month's heading. New entries typed in a day change
  nothing; a tab added, a month added or a heading moved makes the map unsure until she maps it again and the owner
  says yes, and so does a month whose days no longer count from its 1st.
- **The reading** (`read`) gives the same `planner.Planner` spike 3's reader gives, so the look-ahead, her follow-ups
  and her memory read it as before: each line of an entry as an event on its day, merged across days and crossed out
  as the layout read says; each dated list's rows as events, an amount from its column; and every tab that holds no
  mapped month read as a table, as before, for her goals (task 8, part 2 maps those too).

It decides nothing about money and writes nothing.
"""

import calendar
import hashlib
import json
import re
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date
from itertools import pairwise
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from . import sheetmap
from .planner import (
    _DAY_NUMBER,
    _DAYS,
    _MONTH,
    _MONTH_HEADER,
    MAX_CELLS,
    MAX_TEXT,
    Merge,
    Planner,
    Problem,
    _add_event,
    _clean,
    _last_day,
    _month_number,
    _read_table,
    _weekday_columns,
    cell_name,
    read_amount,
)
from .sheetmap import HELD, NotAMap, Quote, SeenTab, place

ROWS_SHOWN = 2_000  # rows of a tab she is shown: a year of weeks with room for entries is long
MONTHS_MAX = 60
LISTS_MAX = 10
WEEK_ROWS_MAX = 25  # rows from one week's day numbers to the next's
FIRST_ROWS_MAX = 8  # rows from a month's heading down to its 1st
YEARS = (1990, 2100)

_MONTH_WORD = re.compile(rf"(?<![A-Za-z]){_MONTH}(?![A-Za-z])", re.IGNORECASE)
_YEAR_IN = re.compile(r"(?<!\d)((?:19|20)\d\d)(?!\d)")
_LEAD_DAY = re.compile(rf"^(?:{_MONTH}\s+)?(\d{{1,2}})(?:st|nd|rd|th)?(?=\s|$)", re.IGNORECASE)
_WEEKDAY = r"(mon|tue|wed|thu|fri|sat|sun)[a-z]*\.?,?\s+"
_NUMERIC_DATE = re.compile(
    rf"^(?:{_WEEKDAY})?(\d{{1,4}})[/.\-](\d{{1,2}})(?:[/.\-](\d{{1,4}}))?$", re.IGNORECASE
)
_MONTH_DAY = re.compile(
    rf"^(?:{_WEEKDAY})?{_MONTH}\s+(\d{{1,2}})(?:st|nd|rd|th)?(?:,?\s+((?:19|20)\d\d))?$", re.IGNORECASE
)
_DAY_MONTH = re.compile(
    rf"^(?:{_WEEKDAY})?(\d{{1,2}})(?:st|nd|rd|th)?[\s\-]+{_MONTH}(?:[\s,\-]+((?:19|20)?\d\d))?$",
    re.IGNORECASE,
)

Column = str  # A to ZZZ
Order = Literal["month_first", "day_first", "year_first"]


# What she hands in


class GivenMonth(BaseModel):
    model_config = ConfigDict(extra="forbid")
    tab: str = Field(max_length=100)
    heading: Quote
    month: int = Field(ge=1, le=12)
    year: int = Field(ge=YEARS[0], le=YEARS[1])
    year_from: Quote | None = None  # the cell that says the year, when the heading doesn't
    first: Quote  # the cell holding the month's 1st
    week: list[Column] = Field(min_length=5, max_length=7)  # the columns of a week, in their order
    numbers: Literal["own_cells", "with_entries"]


class GivenList(BaseModel):
    model_config = ConfigDict(extra="forbid")
    tab: str = Field(max_length=100)
    dates: Column
    order: Order
    entries: list[Column] = Field(min_length=1, max_length=3)
    amount: Column | None = None
    first_row: int = Field(ge=1, le=ROWS_SHOWN)
    year: int | None = Field(None, ge=YEARS[0], le=YEARS[1])  # for dates written with no year
    year_from: Quote | None = None


class Given(BaseModel):
    """Her map of the planner, in fixed fields."""

    model_config = ConfigDict(extra="forbid")
    months: list[GivenMonth] = Field(max_length=MONTHS_MAX)
    lists: list[GivenList] = Field(max_length=LISTS_MAX)


_COLUMN = re.compile(r"^[A-Z]{1,3}$")


def seen(tabs: Sequence[tuple[str, Sequence[Sequence[object]]]]) -> tuple[SeenTab, ...]:
    """What she is shown of the planner: (name, as shown) for each tab in its order. No tab is left out."""
    return sheetmap.seen([(name, shown, ()) for name, shown in tabs], rows_shown=ROWS_SHOWN, skip=None)


# What plain code keeps


@dataclass(frozen=True)
class MapMonth:
    tab: str
    heading: str  # cells, never their text
    month: int
    year: int
    year_from: str | None
    first: str
    week: tuple[int, ...]  # columns counted from 0
    numbers: str


@dataclass(frozen=True)
class MapList:
    tab: str
    dates: int
    order: str
    entries: tuple[int, ...]
    amount: int | None
    first_row: int  # from 1
    year: int | None
    year_from: str | None


@dataclass(frozen=True)
class Map:
    months: tuple[MapMonth, ...]
    lists: tuple[MapList, ...]

    def as_json(self) -> str:
        return json.dumps(
            {"months": [[m.tab, m.heading, m.month, m.year, m.year_from, m.first, list(m.week), m.numbers]
                        for m in self.months],
             "lists": [[x.tab, x.dates, x.order, list(x.entries), x.amount, x.first_row, x.year, x.year_from]
                       for x in self.lists]},
            ensure_ascii=False, separators=(",", ":"),
        )  # fmt: skip

    @classmethod
    def from_json(cls, text: str) -> "Map":
        j = json.loads(text)
        m = cls(
            tuple(MapMonth(str(t), h, int(mo), int(y), yf, f, tuple(int(c) for c in w), n)
                  for t, h, mo, y, yf, f, w, n in j["months"]),
            tuple(MapList(str(t), int(d), o, tuple(int(c) for c in e), None if a is None else int(a), int(r),
                          None if y is None else int(y), yf)
                  for t, d, o, e, a, r, y, yf in j["lists"]),
        )  # fmt: skip
        for x in m.months:
            for cell in (x.heading, x.first, *([x.year_from] if x.year_from else [])):
                place(cell)  # a stored map holds places only
            if (
                x.numbers not in ("own_cells", "with_entries")
                or not 1 <= x.month <= 12
                or not 5 <= len(x.week) <= 7
            ):
                raise ValueError("not a map plain code keeps")
        for x in m.lists:
            if x.year_from:
                place(x.year_from)
            if x.order not in ("month_first", "day_first", "year_first"):
                raise ValueError("not a map plain code keeps")
        if not 1 <= len(m.months) + len(m.lists) or len(m.months) > MONTHS_MAX or len(m.lists) > LISTS_MAX:
            raise ValueError("not a map plain code keeps")
        return m


def fingerprint(m: Map, layout_hash: str) -> str:
    """What the owner says yes to: the map and the layout it was made on."""
    return hashlib.sha256(f"{m.as_json()}\n{layout_hash}".encode()).hexdigest()


def heading_like(text: str) -> bool:
    """Whether a cell reads as a month's heading: a month's name, perhaps with a year, and nothing else."""
    return bool(_MONTH_HEADER.match(text.strip()))


def layout(tabs: Sequence[tuple[str, Sequence[Sequence[object]]]]) -> str:
    """A hash of the planner's tabs by name, in order, and every cell in them that reads as a month's heading, by its
    place and text. Entries typed in a day change nothing."""
    found = []
    for name, rows in tabs:
        cells = {}
        for r, row in enumerate(rows):
            for c, value in enumerate(row):
                text = "" if value is None else str(value).strip()
                if text and heading_like(text):
                    cells[cell_name(r, c)] = text
        found.append([name, cells])
    return hashlib.sha256(json.dumps(found, ensure_ascii=True, separators=(",", ":")).encode()).hexdigest()


# Counting a month's days


Get = Callable[[int, int], str]  # a cell's text by row and column, counted from 0; "" for an empty one


class Off(ValueError):
    """A month's days don't count from its 1st where the map puts them. Says which day, never the sheet's text."""


@dataclass(frozen=True)
class Week:
    row: int
    days: dict[int, int]  # column to day of the month


def day_of(text: str, numbers: str, month: int) -> int | None:
    """The day number a day box starts with: alone in its cell ("5", "5th", "Feb 5"), or, with entries beside it,
    at the start of its first line."""
    text = text.strip()
    if not text or text == HELD:
        return None
    if numbers == "own_cells":
        m = _DAY_NUMBER.match(text)
    else:
        m = _LEAD_DAY.match(text.splitlines()[0].strip())
    if not m or (m[1] and _month_number(m[1]) != month):
        return None
    day = int(m[2])
    return day if 1 <= day <= 31 else None


def _any_day(text: str, numbers: str) -> int | None:
    """A day number of any month, as the days before a month's 1st and after its last are."""
    text = text.strip()
    m = (_DAY_NUMBER.match(text) if numbers == "own_cells" else _LEAD_DAY.match(text.splitlines()[0].strip())) \
        if text and text != HELD else None  # fmt: skip
    return int(m[2]) if m else None


def rest_of(text: str) -> str:
    """With entries beside the day number: the text after it."""
    lines = text.strip().splitlines()
    m = _LEAD_DAY.match(lines[0].strip())
    first = lines[0].strip()[m.end() :].strip() if m else lines[0]
    return "\n".join([first, *lines[1:]]).strip()


def walk(
    get: Get, first: tuple[int, int], week: Sequence[int], days_in: int, numbers: str, month: int
) -> list[Week]:
    """The month's weeks, counted from the cell of its 1st: each week's row and the day in each of its columns.
    Raises Off when a day isn't where the count puts it, or the days go on past the month's last."""
    r0, c0 = first
    if c0 not in week:
        raise Off("the 1st isn't in a column of the week")

    def num(r: int, c: int) -> int | None:
        return day_of(get(r, c), numbers, month)

    def after_last(
        r: int, cols: Sequence[int]
    ) -> None:  # the cells after the last day: empty, or the next month's
        for c in cols:
            n = _any_day(get(r, c), numbers)
            if n is None and numbers == "own_cells" and get(r, c).strip():
                raise Off(f"the cell after day {days_in} holds something else")
            if n is not None and n > 7:
                raise Off(f"the days go on after day {days_in}")

    weeks, day, start = [], 1, week.index(c0)
    days = {}
    for i, c in enumerate(week[start:], start):
        if day > days_in:
            after_last(r0, week[i:])
            break
        if num(r0, c) != day:
            raise Off(f"day {day} isn't where the count puts it")
        days[c], day = day, day + 1
    weeks.append(Week(r0, days))
    r = r0
    while day <= days_in:
        found = None
        for r2 in range(r + 1, r + 1 + WEEK_ROWS_MAX):
            if num(r2, week[0]) == day and all(
                num(r2, c) == day + i for i, c in enumerate(week) if day + i <= days_in
            ):
                found = r2
                break
        if found is None:
            raise Off(f"day {day} isn't where the count puts it")
        days = {}
        for i, c in enumerate(week):
            if day > days_in:
                after_last(found, week[i:])
                break
            days[c], day = day, day + 1
        weeks.append(Week(found, days))
        r = found
    if len(weeks[-1].days) == len(
        week
    ):  # a month that ends on a week's last day: the next week isn't its days
        for r2 in range(r + 1, r + 1 + WEEK_ROWS_MAX):
            if num(r2, week[0]) == days_in + 1:
                raise Off(f"the days go on after day {days_in}")
    return weeks


def last_row(
    get: Get, weeks: Sequence[Week], width: int, week: Sequence[int] = (), numbers: str = "own_cells"
) -> int:
    """The last row of a month's entries: its last week is as tall as its tallest other week, and ends before a row
    holding a month's heading or a week's day numbers (the next month's, when a heading between them made a week
    look taller)."""
    height = max(b.row - a.row for a, b in pairwise(weeks))
    end = weeks[-1].row
    for r in range(weeks[-1].row + 1, weeks[-1].row + height):
        if any(heading_like(get(r, c)) for c in range(width)) or _a_week(get, r, week, numbers):
            break
        end = r
    return end


def box_end(get: Get, row: int, to: int, width: int) -> int:
    """Where a week's day boxes end: at the next week's row, or before a month's heading under them, which is never
    an entry."""
    return next((r for r in range(row + 1, to) if any(heading_like(get(r, c)) for c in range(width))), to)


def _a_week(get: Get, r: int, week: Sequence[int], numbers: str) -> bool:
    """Whether a row holds a whole week's day numbers, each the day after the one before, or the 1st after a last."""
    days = [_any_day(get(r, c), numbers) for c in week]
    if len(days) < 5 or None in days:
        return False
    return all(b == a + 1 or (b == 1 and a >= 28) for a, b in pairwise(days))


# The check


@dataclass(frozen=True)
class Placed:
    """A month as its check placed it: its weeks, and the last row of its entries."""

    month: MapMonth
    weeks: tuple[Week, ...]
    end: int


def _col(letters: str) -> int:
    if not _COLUMN.fullmatch(letters):
        raise NotAMap("a column is one to three capital letters")
    return place(f"{letters}1")[1]


def _getter(tab: SeenTab) -> Get:
    return lambda r, c: tab.cells.get(cell_name(r, c), "")


def _width(tab: SeenTab) -> int:
    return max((place(c)[1] for c in tab.cells), default=0) + 1


def check(given: Given, tabs: Sequence[SeenTab]) -> Map | None:
    """Her map, checked against what she was shown; None when she says the planner holds no month and no list."""
    if not given.months and not given.lists:
        return None
    by_name = {t.name: t for t in tabs}

    def tab_of(name: str, where: str) -> SeenTab:
        if name not in by_name:
            raise NotAMap(f"{where} tab: no tab you were shown has that exact name")
        return by_name[name]

    def quoted(tab: SeenTab, q: Quote, where: str) -> str:
        text = tab.cells.get(q.cell)
        if text is None:
            raise NotAMap(f"{where}: {q.cell} isn't a cell you were shown that holds anything")
        if text == HELD:
            raise NotAMap(f"{where}: {q.cell} is held back, so it can't be named")
        if q.holds.strip() != text:
            raise NotAMap(f"{where}: {q.cell} doesn't hold what the map says")
        return text

    def year_said(tab: SeenTab, year: int, said: str, year_from: Quote | None, where: str) -> None:
        years = set(map(int, _YEAR_IN.findall(said)))
        if years and years != {year}:
            raise NotAMap(f"{where} year: the heading says another year")
        if years:
            return
        if year_from is not None:
            if year not in set(map(int, _YEAR_IN.findall(quoted(tab, year_from, f"{where} year_from")))):
                raise NotAMap(f"{where} year_from: {year_from.cell} doesn't say that year")
            return
        if year not in set(map(int, _YEAR_IN.findall(tab.name))):
            raise NotAMap(f"{where} year: nothing you were shown says it, so name the cell that does")

    def near_tab_year(tab: SeenTab, year: int, where: str) -> None:
        # A tab whose name says a year holds that year's months, and its edges: a December before, a January after
        named = set(map(int, _YEAR_IN.findall(tab.name)))
        if named and not any(abs(year - y) <= 1 for y in named):
            raise NotAMap(f"{where} year: the tab's name says another year")

    months, placed, taken, starts = [], [], {}, {}
    seen_months = set()
    for n, x in enumerate(given.months, 1):
        where = f"month {n}"
        tab = tab_of(x.tab, where)
        text = quoted(tab, x.heading, f"{where} heading")
        named = {_month_number(m[1]) for m in _MONTH_WORD.finditer(text)}
        if named != {x.month}:
            raise NotAMap(f"{where} heading: {x.heading.cell} doesn't name that month alone")
        year_said(tab, x.year, text, x.year_from, where)
        near_tab_year(tab, x.year, where)
        if (x.year, x.month) in seen_months:
            raise NotAMap(f"{where}: another month of the map is the same month")
        seen_months.add((x.year, x.month))
        week = [_col(c) for c in x.week]
        if len(set(week)) != len(week):
            raise NotAMap(f"{where} week: a column is named twice")
        quoted(tab, x.first, f"{where} first")
        hr, hc = place(x.heading.cell)
        fr, fc = place(x.first.cell)
        if not hr < fr <= hr + FIRST_ROWS_MAX:
            raise NotAMap(
                f"{where} first: {x.first.cell} isn't within {FIRST_ROWS_MAX} rows under its heading"
            )
        if not min(week) - 2 <= hc <= max(week):
            raise NotAMap(f"{where} heading: {x.heading.cell} isn't over the columns of its week")
        get = _getter(tab)
        for r in range(hr + 1, fr):  # no other month's heading between this one and its 1st
            if any(heading_like(get(r, c)) for c in range(min(week) - 2, max(week) + 1) if c >= 0):
                raise NotAMap(f"{where} heading: another month's heading sits between it and its 1st")
        days_in = calendar.monthrange(x.year, x.month)[1]
        try:
            weeks = walk(get, (fr, fc), week, days_in, x.numbers, x.month)
        except Off as off:
            raise NotAMap(f"{where}: {off}") from None
        weekday = date(x.year, x.month, 1).weekday()  # Monday is 0
        named_days = False
        for r in range(hr + 1, fr):  # a row of day names over the week, when there is one
            names = _weekday_columns([get(r, c) for c in range(max(week) + 1)])
            if names and names.get(fc) != weekday:
                raise NotAMap(f"{where} first: the 1st isn't under the name of its weekday")
            named_days = named_days or bool(names)
        if (
            len(week) == 7
        ):  # the day a week starts on, the same in every month of a tab, so a year can't be wrong
            start = (weekday - week.index(fc)) % 7
            if not named_days and start not in (
                0,
                6,
            ):  # with no day names, a week starts on a Sunday or a Monday
                raise NotAMap(f"{where} first: the 1st isn't on its weekday for a week from Sunday or Monday")
            starts.setdefault(x.tab, set()).add(start)
            if len(starts[x.tab]) > 1:
                raise NotAMap(
                    f"{where} first: its 1st doesn't fall where the other months of its tab say it should"
                )
        end = last_row(get, weeks, _width(tab), week, x.numbers)
        # Each day's box is the month's alone: its column, from its week's row to the next week's. A week can be
        # shared with the month before or after, its own days in some columns and theirs in the rest, as in a
        # calendar that runs on and puts a month's heading where the month changes (Pim's planner, Dec 28)
        for i, w in enumerate(weeks):
            for r in range(
                w.row, box_end(get, w.row, weeks[i + 1].row if i + 1 < len(weeks) else end + 1, _width(tab))
            ):
                for c in w.days:
                    if (x.tab, r, c) in taken:
                        raise NotAMap(
                            f"{where}: {cell_name(r, c)} is already in month {taken[(x.tab, r, c)]}"
                        )
                    taken[(x.tab, r, c)] = n
        m = MapMonth(x.tab, x.heading.cell, x.month, x.year, None if x.year_from is None else x.year_from.cell,
                     x.first.cell, tuple(week), x.numbers)  # fmt: skip
        months.append(m)
        placed.append(Placed(m, tuple(weeks), end))

    lists = []
    for n, x in enumerate(given.lists, 1):
        where = f"list {n}"
        tab = tab_of(x.tab, where)
        dates, entries = _col(x.dates), [_col(c) for c in x.entries]
        amount = None if x.amount is None else _col(x.amount)
        cols = [dates, *entries, *([amount] if amount is not None else [])]
        if len(set(cols)) != len(cols):
            raise NotAMap(f"{where}: a column is named twice")
        if any((y.tab, y.dates) == (x.tab, x.dates) for y in lists):
            raise NotAMap(f"{where}: another list reads the same dates")
        get = _getter(tab)
        last = max((place(c)[0] for c in tab.cells), default=0)
        read = wrong = no_year = 0
        others = [o for o in ("month_first", "day_first", "year_first") if o != x.order]
        for r in range(x.first_row - 1, last + 1):
            text = get(r, dates).strip()
            if not text or text == HELD:
                continue
            if read_date(text, x.order, x.year or YEARS[0]) is None:
                numeric = _NUMERIC_DATE.match(" ".join(text.split()))
                if numeric and any(read_date(text, o, x.year or YEARS[0]) for o in others):
                    raise NotAMap(f"{where} order: {cell_name(r, dates)} reads only in another order")
                wrong += 1
                continue
            read += 1
            no_year += read_date(text, x.order, None) is None
        if read == 0 or wrong > read:
            raise NotAMap(f"{where} dates: most of the column doesn't read as dates in that order")
        if read_date(get(x.first_row - 1, dates), x.order, x.year or YEARS[0]) is None:
            raise NotAMap(f"{where} first_row: its date cell holds no date")
        if no_year:
            if x.year is None:
                raise NotAMap(f"{where} year: dates with no year need one")
            year_said(tab, x.year, "", x.year_from, where)
        if not any(get(r, c).strip() for r in range(x.first_row - 1, last + 1) for c in entries):
            raise NotAMap(f"{where} entries: no row holds an entry")
        lists.append(MapList(x.tab, dates, x.order, tuple(entries), amount, x.first_row, x.year,
                             None if x.year_from is None else x.year_from.cell))  # fmt: skip
    return Map(tuple(months), tuple(lists))


def placed(m: Map, tabs: Sequence[SeenTab]) -> list[Placed]:
    """Each month of a checked map as the check placed it, for the owner to see."""
    by_name = {t.name: t for t in tabs}
    out = []
    for x in m.months:
        tab = by_name[x.tab]
        get = _getter(tab)
        weeks = walk(get, place(x.first), x.week, calendar.monthrange(x.year, x.month)[1], x.numbers, x.month)
        out.append(Placed(x, tuple(weeks), last_row(get, weeks, _width(tab), x.week, x.numbers)))
    return out


# Dates in a list


def read_date(text: str, order: str, year: int | None) -> date | None:
    """A date as a list writes it: 1/5/2027, 05.01.27, 2027-01-05, Jan 5, January 5, 2027, 5 Jan, Fri, Feb 12. A
    number's order is the list's; a month's name is read as it is. With no year in it, `year`; with none, None. A
    weekday that isn't the date's makes it None too."""
    text = " ".join(text.split())
    weekday = None
    if m := _NUMERIC_DATE.match(text):
        weekday, a, b, c = m[1], m[2], m[3], m[4]
        if len(a) == 4:  # 2027-01-05 is year first, whatever the list's order
            if c is None:
                return None
            y, mo, d = int(a), int(b), int(c)
        elif order == "year_first":
            if c is None or len(a) != 2 or len(c) > 2:
                return None
            y, mo, d = 2000 + int(a), int(b), int(c)
        else:
            if c is not None and len(c) not in (2, 4):
                return None
            mo, d = (int(a), int(b)) if order == "month_first" else (int(b), int(a))
            y = year if c is None else int(c) + (2000 if len(c) == 2 else 0)
    elif m := (_MONTH_DAY.match(text)):
        weekday, mo, d = m[1], _month_number(m[2]), int(m[3])
        y = int(m[4]) if m[4] else year
    elif m := (_DAY_MONTH.match(text)):
        weekday, d, mo = m[1], int(m[2]), _month_number(m[3])
        y = (int(m[4]) + (2000 if len(m[4]) == 2 else 0)) if m[4] else year
    else:
        return None
    if y is None or not YEARS[0] <= y <= YEARS[1]:
        return None
    try:
        day = date(y, mo, d)
    except ValueError:
        return None
    if weekday and not _DAYS[day.weekday()].startswith(weekday.lower()[:3]):
        return None
    return day


# Reading by a confirmed map


def read(
    m: Map,
    tabs: Mapping[str, Sequence[Sequence[object]]],
    merges: Mapping[str, Iterable[Merge]] | None,
    crossed_out: Mapping[str, Iterable[tuple[int, int]]] | None,
    layout_hash: str,
) -> Planner:
    """The planner by a map the owner confirmed. A layout that changed since (`layout_changed` at A1 of the first
    tab), a month whose days no longer count from its 1st (`layout_changed` at its heading), or a tab gone
    (`tab_gone`) each say so; what still reads is given."""
    out = Planner()
    rows = {name: _clean(values) for name, values in tabs.items()}
    if layout(list(tabs.items())) != layout_hash:
        out.problems.append(Problem(next(iter(tabs), ""), "A1", "layout_changed"))
    too_big = {n for n, r in rows.items() if sum(len(x) for x in r) > MAX_CELLS}
    for name in too_big:
        out.problems.append(Problem(name, "A1", "too_big", f"more than {MAX_CELLS} cells"))
    if merges is None or crossed_out is None:
        out.problems.append(Problem(next(iter(tabs), ""), "A1", "no_layout"))
    tab_merges = {n: list(v) for n, v in (merges or {}).items()}
    tab_struck = {n: {(int(r), int(c)) for r, c in v} for n, v in (crossed_out or {}).items()}

    def getter(name: str) -> Get:
        grid = rows[name]
        return lambda r, c: grid[r][c] if 0 <= r < len(grid) and 0 <= c < len(grid[r]) else ""

    for x in m.months:
        if x.tab not in rows:
            out.problems.append(Problem(x.tab, x.heading, "tab_gone"))
            continue
        if x.tab in too_big:
            continue
        get = getter(x.tab)
        days_in = calendar.monthrange(x.year, x.month)[1]
        try:
            if not _still_says(x, get):
                raise Off("the heading changed")
            weeks = walk(get, place(x.first), x.week, days_in, x.numbers, x.month)
        except Off:
            out.problems.append(Problem(x.tab, x.heading, "layout_changed"))
            continue
        width = max(len(r) for r in rows[x.tab]) if rows[x.tab] else 0
        end = last_row(get, weeks, width, x.week, x.numbers)
        merged = tab_merges.get(x.tab) if merges is not None else None
        struck = tab_struck.get(x.tab, set()) if crossed_out is not None else None
        for w, week in enumerate(weeks):
            to = box_end(get, week.row, weeks[w + 1].row if w + 1 < len(weeks) else end + 1, width)
            days = {c: date(x.year, x.month, d) for c, d in week.days.items()}
            for c, day in days.items():
                cells = []
                if x.numbers == "with_entries":
                    cells.append((week.row, rest_of(get(week.row, c))))
                cells += [(r, get(r, c)) for r in range(week.row + 1, to)]
                for r, text in cells:
                    if not text:
                        continue
                    last = _last_day(r, c, days, merged)
                    crossed = None if struck is None else (r, c) in struck
                    for line in text.splitlines():
                        if line.strip():
                            _add_event(out, x.tab, cell_name(r, c), day, last, line, crossed)
    for x in m.lists:
        if x.tab not in rows:
            out.problems.append(Problem(x.tab, cell_name(x.first_row - 1, x.dates), "tab_gone"))
            continue
        if x.tab in too_big:
            continue
        _read_list(out, x, rows[x.tab], tab_struck.get(x.tab) if crossed_out is not None else None)
    calendars = {x.tab for x in m.months}
    for name, grid in rows.items():  # every other tab as a table, as spike 3's reader reads it, for her goals
        if name not in calendars and name not in too_big:
            _read_table(out, name, grid)
    return out


def _years(text: str) -> set[int]:
    return set(map(int, _YEAR_IN.findall(text)))


def _still_says(x: MapMonth, get: Get) -> bool:
    """Whether a month's heading still names its month alone, and its year is still said where it was."""
    heading = get(*place(x.heading))
    if {_month_number(w[1]) for w in _MONTH_WORD.finditer(heading)} != {x.month}:
        return False
    years = _years(heading)
    if years:
        return years == {x.year}
    if x.year_from:
        return x.year in _years(get(*place(x.year_from)))
    return x.year in _years(x.tab)


def _read_list(out: Planner, x: MapList, grid: Sequence[Sequence[str]], struck: set | None) -> None:
    carried = None
    for r in range(x.first_row - 1, len(grid)):
        row = grid[r]

        def at(c: int, row: Sequence[str] = row) -> str:
            return row[c] if c < len(row) else ""

        written = at(x.dates)
        texts = [at(c) for c in x.entries if at(c)]
        if written:
            day = read_date(written, x.order, x.year)
            if day is None:
                if texts:
                    out.problems.append(
                        Problem(x.tab, cell_name(r, x.dates), "unread_date", written[:MAX_TEXT])
                    )
                carried = None
                continue
            carried = day
        if not texts:
            continue
        if carried is None:
            out.problems.append(Problem(x.tab, cell_name(r, x.entries[0]), "no_day", texts[0][:MAX_TEXT]))
            continue
        cell = cell_name(r, next(c for c in x.entries if at(c)))
        line = " - ".join(" ".join(t.split()) for t in texts)
        crossed = None if struck is None else any((r, c) in struck for c in x.entries)
        before = len(out.events)
        _add_event(out, x.tab, cell, carried, carried, line, crossed)
        if x.amount is not None and at(x.amount) and len(out.events) > before:
            price = read_amount(at(x.amount).strip("[] "))
            if price is None:
                out.problems.append(
                    Problem(x.tab, cell_name(r, x.amount), "text_amount", at(x.amount)[:MAX_TEXT])
                )
            else:
                out.events[-1] = replace(out.events[-1], price=price)


def left_out(m: Map, tabs: Sequence[SeenTab]) -> int:
    """How many cells in a mapped tab hold what looks like an entry, and no month or list reads: for the owner to weigh
    before saying yes. An entry under a day of the month before, or beside a week, counts; the tabs read as tables
    don't."""
    read: set[tuple[str, str]] = set()
    by_name = {t.name: t for t in tabs}
    for p in placed(m, tabs):
        x = p.month
        read |= {(x.tab, x.heading), *([(x.tab, x.year_from)] if x.year_from else [])}
        get, width = _getter(by_name[x.tab]), _width(by_name[x.tab])
        for w, week in enumerate(p.weeks):
            to = box_end(get, week.row, p.weeks[w + 1].row if w + 1 < len(p.weeks) else p.end + 1, width)
            for c in week.days:
                read |= {(x.tab, cell_name(r, c)) for r in range(week.row, to)}
    for x in m.lists:
        tab = by_name[x.tab]
        cols = {x.dates, *x.entries, *([x.amount] if x.amount is not None else [])}
        read |= {(x.tab, c) for c in tab.cells if place(c)[0] >= x.first_row - 1 and place(c)[1] in cols}
    mapped = {x.tab for x in m.months} | {x.tab for x in m.lists}

    def entry(text: str) -> bool:  # not a heading, a day's number, a day's name, a year or a date
        word = text.lower().rstrip(".")
        return not (heading_like(text) or _DAY_NUMBER.match(text) or _YEAR_IN.fullmatch(text) or text == HELD
                    or any(len(word) >= 2 and d.startswith(word) for d in _DAYS)
                    or read_date(text, "month_first", YEARS[0]) or read_date(text, "day_first", YEARS[0]))  # fmt: skip

    above = {}  # a list's heading rows, above its first row, aren't entries
    for x in m.lists:
        above[x.tab] = min(above.get(x.tab, x.first_row - 1), x.first_row - 1)
    calendars = {x.tab for x in m.months}

    def counted(tab: str, cell: str) -> bool:
        return tab in calendars or place(cell)[0] >= above.get(tab, 0)

    return sum(1 for t in tabs if t.name in mapped for c, v in t.cells.items()
               if (t.name, c) not in read and counted(t.name, c) and entry(v))  # fmt: skip
