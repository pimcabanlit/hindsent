"""Lays out a practice set's budget sheet as it stood on a day, from the answer key alone, in the shape of an expenses
tracker kept in Sheets (docs/practice-test.md, Set A's budget sheet):

- `Budget`: a block for each payday, typed that evening: the pay date, the money she has then, and what she sets aside
  from that pay for each line, each with a running balance.
- `Recurring Allocations`: her plan for a month: the pay, each line with its amount, tag and a running balance, and
  what the Needs, Wants and Savings add up to and their share of the pay.
- `Spent by month`: what Fleur's tab holds for each line in each month, worked out by formulas from that tab.
- `Fleur`: her own tab, a heading row and the rows she appends. Nothing else in the sheet is hers to write.

The same layout serves twice, as the planner's does (`sheet.py`). As typed, formulas included, it is what was written
into the demo account's sheet (`budget.json`). As Sheets shows it, it is the budget sheet in a cut copy: a payday block
typed after the cutoff is left out, and her tab holds only the rows she logged before it. What Sheets shows follows the
demo account's sheet as it was read back through Fly on Dec 27.

The sheet holds no answers: no ID from the key, and no expense. The money she has on a payday is what her bank, her
wallet and her cash add up to then, so it counts spending that never reached email, as a real owner's balance does: it
says money went somewhere, never where.
"""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from .engine import PLANNER_END, START

TABS = ("Budget", "Recurring Allocations", "Spent by month", "Fleur")
LOG_HEADING = ("Date", "Shop", "What", "Amount", "Currency", "Pesos", "Line", "From")
SHEETS_EPOCH = date(1899, 12, 30)  # day 0 of a date in Sheets


@dataclass(frozen=True)
class Logged:
    """A row of Fleur's tab: what she appends for an expense, in fixed fields. `line` is a line's name, or empty."""

    day: date
    shop: str
    what: str
    amount: Decimal
    currency: str
    pesos: Decimal
    line: str
    source: str

    def typed(self) -> list:
        """As she appends it, with nothing for Sheets to read as a formula: the date as a number (the tab's date
        column is formatted to show it), the amounts as numbers and every word as plain text."""
        return [
            (self.day - SHEETS_EPOCH).days,
            self.shop,
            self.what,
            float(self.amount),
            self.currency,
            float(self.pesos),
            self.line,
            self.source,
        ]

    def shown(self) -> list[str]:
        return [
            self.day.isoformat(),
            self.shop,
            self.what,
            plain(self.amount),
            self.currency,
            plain(self.pesos),
            self.line,
            self.source,
        ]


def _day(text: str) -> date:
    return date.fromisoformat(text[:10])


def marks(x: Decimal) -> str:
    """An amount as she types it: thousands marks, and centavos only when there are some."""
    return f"{x:,.0f}" if x == x.to_integral_value() else f"{x:,.2f}"


def plain(x) -> str:
    """A number in a cell with no format of its own, as Sheets shows it: no thousands marks."""
    return f"{float(x):.10g}"


def months() -> list[date]:
    """The first day of each month the sheet sums by: from the month the data starts to the month the planner ends.
    Each is typed as 2026-03-01, which Sheets takes as a date in any locale. Typed as "Mar 2026", only March and May
    became dates on the demo sheet (Philippine locale) and the rest stayed text, which the formulas can't compare."""
    out, day = [], START.replace(day=1)
    while day <= PLANNER_END:
        out.append(day)
        day = date(day.year + day.month // 12, day.month % 12 + 1, 1)
    return out


def paydays(rows: list[dict]) -> list[date]:
    return sorted({_day(r["day"]) for r in rows if r["kind"] == "income" and r["what"] == "Salary"})


def on_hand(rows: list[dict], day: date) -> Decimal:
    """The money she has at the end of `day`: her accounts at the start, less the ones she keeps apart, plus every pay,
    refund and payback since, less every payment since. A card payment counts the day she makes it, because she pays
    the card in full; moving money to her savings is a payment like any other."""
    person = next(r for r in rows if r["kind"] == "person")
    total = sum(
        (Decimal(v) for k, v in person["accounts_at_start"].items() if k not in person["kept_apart"]),
        Decimal(0),
    )
    for r in rows:
        if r["kind"] == "income" and _day(r["day"]) <= day:
            total += Decimal(r["amount"])
        elif r["kind"] == "expense" and _day(r["paid_at"]) <= day:
            total -= Decimal(r["php"] if r["php"] is not None else r["amount"])
        elif r["kind"] == "trap" and r["type"] in ("refund", "split") and _day(r["at"]) <= day:
            if r["currency"] != "PHP":
                raise ValueError(f"money back in {r['currency']} has no peso amount: {r['id']}")
            total += Decimal(r["amount"])
    return total


@dataclass
class _Tab:
    """A tab as typed and as shown, cell for cell."""

    typed: list[list]
    shown: list[list[str]]

    def add(self, *cells: tuple) -> int:
        """Adds a row of (typed, shown) pairs and gives its row number in A1 form."""
        self.typed.append([c[0] for c in cells])
        self.shown.append([c[1] for c in cells])
        return len(self.typed)


def _same(text: str) -> tuple[str, str]:
    return text, text


def budget_at(rows: list[dict], when: date, log: tuple[Logged, ...] | list[Logged] = ()) -> dict[str, _Tab]:
    """Every tab as it stood at the end of `when`, with `log` as the rows of her tab."""
    if when < START:
        raise ValueError(f"the sheet starts on {START}")
    lines = [r for r in rows if r["kind"] == "line"]
    return {
        "Budget": _budget(rows, lines, when),
        "Recurring Allocations": _plan(rows, lines),
        "Spent by month": _spent(lines, log),
        "Fleur": _log(log),
    }


def copy_at(rows: list[dict], when: date, log=()) -> dict[str, list[list[str]]]:
    """The sheet as she may see it: each tab as Sheets shows it at the end of `when`, the way the values read gives it
    back (empty cells at a row's end and empty rows at the end left off). For a cut copy, `when` is the day before the
    cutoff, and `log` holds only what she logged before it."""
    return {name: trimmed(tab.shown) for name, tab in budget_at(rows, when, log).items()}


def typed_at(rows: list[dict], when: date) -> dict[str, list[list]]:
    """The sheet as typed, formulas included: what goes into the demo account's sheet. Her tab holds its heading only,
    because rows there are hers to append."""
    return {name: tab.typed for name, tab in budget_at(rows, when).items()}


def trimmed(values: list[list[str]]) -> list[list[str]]:
    out = []
    for row in values:
        row = list(row)
        while row and row[-1] == "":
            row.pop()
        out.append(row)
    while out and not out[-1]:
        out.pop()
    return out


def _budget(rows: list[dict], lines: list[dict], when: date) -> _Tab:
    """One block for each payday by then, oldest first, so a later block never moves an earlier one."""
    tab = _Tab([], [])
    tab.add(_same("Expenses allocation"), _same(""), _same(""), _same("Salary period/Notes"))
    tab.add()
    for pay in (d for d in paydays(rows) if d <= when):
        mid_month = pay.day < 20
        tab.add(_same("Expense"), _same("Budget"), _same("Running Balance"), _same(pay.isoformat()))
        left = on_hand(rows, pay)
        r = tab.add(_same("Starting money"), _same(""), _same(f"{left:,.2f}"))
        for line in lines:
            part = (
                Decimal(line["from_15th"])
                if mid_month
                else Decimal(line["monthly"]) - Decimal(line["from_15th"])
            )
            if part:
                left -= part
                r = tab.add(_same(line["name"]), _same(marks(part)), (f"=C{r}-B{r + 1}", f"{left:,.2f}"))
        tab.add()
    return tab


def _plan(rows: list[dict], lines: list[dict]) -> _Tab:
    first = START.replace(day=1)
    pay = sum(
        (Decimal(r["amount"]) for r in rows if r["kind"] == "income" and r["what"] == "Salary"
         and _day(r["day"]).replace(day=1) == first),
        Decimal(0),
    )  # fmt: skip
    tab = _Tab([], [])
    tab.add(
        _same(f"{START.year} Expenses Starting {START:%B}"),
        _same("Amount"),
        _same("Running Balance"),
        _same("Type"),
        _same(""),
        _same("Total"),
        _same("Of pay"),
    )
    tab.add(_same("Salary"), _same(marks(pay)), ("=B2", marks(pay)))
    left, last = pay, 2 + len(lines)
    for n, line in enumerate(lines, 3):
        left -= Decimal(line["monthly"])
        tab.add(_same(line["name"]), _same(marks(Decimal(line["monthly"]))), (f"=C{n - 1}-B{n}", marks(left)),
                _same(line["tag"]))  # fmt: skip
    for n, (label, kind) in enumerate((("Needs", "Need"), ("Wants", "Want"), ("Savings", "Savings")), 2):
        total = sum((Decimal(x["monthly"]) for x in lines if x["tag"] == kind), Decimal(0))
        row = tab.typed[n - 1], tab.shown[n - 1]
        for side, cells in zip(
            row,
            (
                [label, f'=SUMIF(D$3:D${last},"{kind}",B$3:B${last})', f"=F{n}/B$2"],
                [label, plain(total), plain(total / pay)],  # a SUMIF shows no thousands marks
            ),
        ):
            side.extend([""] * (4 - len(side)) + cells)
    return tab


def _spent(lines: list[dict], log) -> _Tab:
    heads = months()
    tab = _Tab([], [])
    tab.add(_same("Line"), _same("Budget"), *(_same(m.isoformat()) for m in heads))  # a date: see months()

    def sumifs(col: str, line: str | None, month: date, row: int) -> str:
        what = f",Fleur!$G:$G,$A{row}" if line is not None else ""
        return f'=SUMIFS(Fleur!$F:$F{what},Fleur!$A:$A,">="&{col}$1,Fleur!$A:$A,"<"&EDATE({col}$1,1))'

    def spent(line: str | None, month: date) -> Decimal:
        end = date(month.year + month.month // 12, month.month % 12 + 1, 1)
        return sum(
            (
                x.pesos
                for x in log
                if month <= x.day < end and (line is None or x.line.lower() == line.lower())
            ),
            Decimal(0),
        )

    letters = [_letter(2 + i) for i in range(len(heads))]
    for n, line in enumerate(lines, 2):
        tab.add(
            _same(line["name"]),
            (f"='Recurring Allocations'!B{n + 1}", marks(Decimal(line["monthly"]))),
            *((sumifs(c, line["name"], m, n), plain(spent(line["name"], m))) for c, m in zip(letters, heads)),
        )
    last, total = 1 + len(lines), 3 + len(lines)
    tab.add(
        _same("No line"),
        _same(""),
        *(
            (
                f"={c}{total}-SUM({c}2:{c}{last})",
                plain(spent(None, m) - sum(spent(x["name"], m) for x in lines)),
            )
            for c, m in zip(letters, heads)
        ),
    )
    tab.add(
        _same("Total"),
        (f"=SUM(B2:B{last})", marks(sum((Decimal(x["monthly"]) for x in lines), Decimal(0)))),
        *((sumifs(c, None, m, total), plain(spent(None, m))) for c, m in zip(letters, heads)),
    )
    return tab


def _log(log) -> _Tab:
    tab = _Tab([], [])
    tab.add(*(_same(h) for h in LOG_HEADING))
    for x in log:
        tab.typed.append(x.typed())
        tab.shown.append(x.shown())
    return tab


def _letter(col: int) -> str:
    """A column's letters, counted from 0."""
    letters, col = "", col + 1
    while col:
        col, rest = divmod(col - 1, 26)
        letters = chr(65 + rest) + letters
    return letters
