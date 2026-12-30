"""Her log: the rows she writes to her own tab, as plain code checks them before and after (docs/architecture.md, The
daily run, and Approve, apply, undo).

A row is one checked expense from `receipts.outcome`, in fixed fields. It goes to the sheet typed, never as a formula:
the date as a serial number (the tab's date column shows it as 2026-11-20), the amounts as numbers and every word as
plain text. What Sheets gives back is turned into the same cells, so plain code can tell, row by row, whether a row
still holds exactly what she wrote. Only a hash of each row is kept beside the place it was written, so the record of
a write holds no words of an email.
"""

import hashlib
import json
import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation

from .receipts import AMOUNT_MAX, CURRENCIES, HOME, SHOP_MAX, WHAT_MAX
from .standing import LOG_HEADING, LOG_TAB, ROWS_MAX

__all__ = ["COLUMNS", "LOG_HEADING", "LOG_TAB", "LOOK", "ROWS_MAX", "LogRow", "Look", "NotARow"]

COLUMNS = len(LOG_HEADING)  # A to H: Date, Shop, What, Amount, Currency, Pesos, Line, From
LINE_MAX = 80
SHEETS_EPOCH = date(1899, 12, 30)  # day 0 of a date in Sheets
_SOURCE = re.compile(r"[A-Za-z0-9_.:!#-]{1,80}")  # a Gmail ID, as every ID in owner.db
_STARTS_LIKE_A_FORMULA = ("=", "+", "-", "@", "'")  # ' too: Sheets hides a leading one when it is typed


@dataclass(frozen=True)
class Look:
    """How her tab looks, as far as it matters on a phone, where the Sheets app shows about four columns of 100
    pixels: what stays on screen when the owner scrolls, each column's width, whether the heading is bold, and how
    the cells of row 2, the first of hers, show a number, as (type, pattern) or None for Sheets' own. Never a value."""

    frozen_rows: int
    frozen_columns: int
    widths: tuple[int, ...]  # pixels, A to H
    heading_bold: bool
    formats: tuple[tuple[str, str] | None, ...]  # row 2, A to H


# The look she gives her tab (Phase 6, task 4). The heading stays on screen, and so do the Date and Shop, in 204 of a
# phone's 360 to 430 pixels, so a row scrolled to its Pesos and Line still says what it was. A date shows as
# 2026-11-20 and an amount as 1,234.50. Values are untouched: she writes them raw, and reads them unformatted
DATE_FORMAT = ("DATE", "yyyy-mm-dd")
AMOUNT_FORMAT = ("NUMBER", "#,##0.00")
LOOK = Look(
    frozen_rows=1,
    frozen_columns=2,
    widths=(84, 120, 150, 84, 64, 84, 120, 96),
    heading_bold=True,
    formats=(DATE_FORMAT, None, None, AMOUNT_FORMAT, None, AMOUNT_FORMAT, None, None),
)
LOOK_PARTS = ("frozen", "widths", "heading", "dates", "amounts")  # what she sets, each on its own
DATE_COLUMNS, AMOUNT_COLUMNS = (0,), (3, 5)  # A; D and F, from 0


def missing(look: Look) -> tuple[str, ...]:
    """The parts of her look that her tab doesn't have, in LOOK_PARTS' order. A format she doesn't set is left as
    the owner made it."""
    out = []
    if (look.frozen_rows, look.frozen_columns) != (LOOK.frozen_rows, LOOK.frozen_columns):
        out.append("frozen")
    if look.widths != LOOK.widths:
        out.append("widths")
    if look.heading_bold != LOOK.heading_bold:
        out.append("heading")
    if any(look.formats[c] != DATE_FORMAT for c in DATE_COLUMNS):
        out.append("dates")
    if any(look.formats[c] != AMOUNT_FORMAT for c in AMOUNT_COLUMNS):
        out.append("amounts")
    return tuple(out)


class NotARow(ValueError):
    """Why a row can't be written or can't be read, in field names only, never what the field held."""


@dataclass(frozen=True)
class LogRow:
    """One expense on her tab. `pesos` is None when the payment wasn't in pesos and no rate is known."""

    day: date
    shop: str
    what: str
    amount: Decimal
    currency: str
    pesos: Decimal | None
    line: str  # a line of the plan exactly, or "" for none
    source: str  # the receipt's Gmail ID

    def __post_init__(self):
        if not isinstance(self.day, date) or not date(2000, 1, 1) <= self.day <= date(2100, 1, 1):
            raise NotARow("the day is out of range")
        for field, text, most, needed in (
            ("shop", self.shop, SHOP_MAX, True),
            ("what", self.what, WHAT_MAX, False),
            ("line", self.line, LINE_MAX, False),
        ):
            if not isinstance(text, str) or len(text) > most or (needed and not text):
                raise NotARow(f"{field} is empty or too long")
            if text != text.strip() or text.startswith(_STARTS_LIKE_A_FORMULA):
                raise NotARow(f"{field} starts like a formula or with a space")
            if any(unicodedata.category(c)[0] == "C" for c in text):
                raise NotARow(f"{field} holds a control character")
        if self.currency not in CURRENCIES:
            raise NotARow("the currency isn't one that can be logged")
        for field, value in (("amount", self.amount), ("pesos", self.pesos)):
            if value is None and field == "pesos":
                continue
            if not isinstance(value, Decimal) or not value.is_finite() or not 0 < value < AMOUNT_MAX:
                raise NotARow(f"{field} is out of range")
            if value != value.quantize(Decimal("0.01")):
                raise NotARow(f"{field} has more than two decimals")
        if self.currency == HOME and self.pesos != self.amount:
            raise NotARow("a payment in pesos has its amount as its pesos")
        if not isinstance(self.source, str) or not _SOURCE.fullmatch(self.source):
            raise NotARow("the source isn't an ID")

    def typed(self) -> list:
        """As it is sent, raw: nothing for Sheets to read as a formula."""
        return [
            (self.day - SHEETS_EPOCH).days,
            self.shop,
            self.what,
            float(self.amount),
            self.currency,
            "" if self.pesos is None else float(self.pesos),
            self.line,
            self.source,
        ]

    def cells(self) -> tuple[str, ...]:
        return cells(self.typed())

    @property
    def centavos(self) -> int:
        return int(self.amount * 100)


def from_outcome(row: Sequence[str]) -> LogRow:
    """A row of `receipts.outcome`: Date, Shop, What, Amount, Currency, Pesos, Line, From, as text."""
    if len(row) != COLUMNS or not all(isinstance(c, str) for c in row):
        raise NotARow(f"a row has {COLUMNS} cells of text")
    day, shop, what, amount, currency, pesos, line, source = row
    try:
        return LogRow(
            date.fromisoformat(day), shop, what, Decimal(amount), currency, Decimal(pesos) if pesos else None,
            line, source,
        )  # fmt: skip
    except (ValueError, InvalidOperation):
        raise NotARow("the day or an amount can't be read") from None


def from_sheet(row: Sequence[object]) -> LogRow:
    """A row as Sheets holds it, read back. Refused unless it is a row she could have written."""
    row = list(row) + [""] * (COLUMNS - len(row))
    day, shop, what, amount, currency, pesos, line, source = row[:COLUMNS]
    if len(row) > COLUMNS or not isinstance(day, int | float) or isinstance(day, bool) or day != int(day):
        raise NotARow("the date isn't a day")
    if not all(isinstance(v, str) for v in (shop, what, currency, line, source)):
        raise NotARow("a word cell holds a number")
    if not _number(amount) or not (pesos == "" or _number(pesos)):
        raise NotARow("an amount cell holds text")
    return LogRow(
        SHEETS_EPOCH + timedelta(days=int(day)), shop, what, _decimal(amount), currency,
        None if pesos == "" else _decimal(pesos), line, source,
    )  # fmt: skip


def cells(row: Sequence[object]) -> tuple[str, ...]:
    """A row of her tab as plain code compares it: each cell with its kind, a number to two decimals, so that the row
    she typed and the row Sheets gives back are equal exactly when they hold the same."""
    row = list(row) + [""] * (COLUMNS - len(row))
    out = []
    for value in row:
        if isinstance(value, bool):
            out.append(f"b:{value}")
        elif isinstance(value, int | float):
            try:
                out.append(f"n:{_decimal(value)}")
            except NotARow:  # a number no row of hers holds
                out.append(f"x:{value!r}")
        elif value is None or value == "":
            out.append("")
        else:
            out.append(f"t:{value}")
    return tuple(out)


def fingerprint(row: Sequence[object]) -> str:
    """The hash kept for a row she wrote: its cells, never its words."""
    return hashlib.sha256(json.dumps(cells(row), ensure_ascii=False).encode()).hexdigest()


def is_empty(row: Sequence[object]) -> bool:
    return not any(cells(row))


def next_row(tab: Sequence[Sequence[object]]) -> int:
    """The first row after the last one that holds anything. A row emptied in the middle stays empty, so a write
    never lands between rows already there."""
    last = max((n for n, row in enumerate(tab, 1) if not is_empty(row)), default=1)
    return last + 1


def sources(tab: Sequence[Sequence[object]]) -> set[str]:
    """Every receipt her tab already holds, from its From column, the heading left out."""
    return {str(row[COLUMNS - 1]) for row in tab[1:] if len(row) >= COLUMNS and row[COLUMNS - 1] != ""}


def runs(numbers: Sequence[int]) -> list[tuple[int, int]]:
    """Row numbers as runs of rows next to each other, first to last."""
    out: list[tuple[int, int]] = []
    for n in sorted(set(numbers)):
        if out and out[-1][1] == n - 1:
            out[-1] = (out[-1][0], n)
        else:
            out.append((n, n))
    return out


def _number(value: object) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool)


def _decimal(value: float) -> Decimal:
    """A number as Sheets gives it back, to two decimals. A float's shortest form is what was typed."""
    number = Decimal(repr(value) if isinstance(value, float) else value)
    if not number.is_finite() or abs(number) >= AMOUNT_MAX * 1000:
        raise NotARow("a number is out of range")
    return number.quantize(Decimal("0.01"))
