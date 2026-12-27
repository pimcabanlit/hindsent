"""Practice set A's budget sheet (docs/practice-test.md, Set A's budget sheet): the sheet in the demo account, its
formulas once Fleur has appended rows to her tab, and the cut copies laid out from the key.

`budget_set_a.json` holds what the Sheets values read returned on Dec 27 from "Andi's budget (invented)" in the demo
account. Its values were written from `budget.json` (the layout below, as the data ends) through Fly the same day. Three
test rows were then appended to Fleur's tab through Fly, read back, and cleared. The answers come from the key.
"""

import json
import re
import unittest
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

from practice.fleur.budget import SHEETS_EPOCH, Logged, copy_at, paydays, typed_at
from practice.fleur.check import budget_problems
from practice.fleur.engine import END, START
from practice.fleur.make import make

FIXTURE = json.loads((Path(__file__).parent / "budget_set_a.json").read_text())
SHEET = FIXTURE["tabs"]
# the days before the cutoffs, and the day the data ends
CUTOFFS = [date(2026, 6, 30), date(2026, 7, 31), date(2026, 8, 31), date(2026, 9, 30), END]


def amount(text: str) -> Decimal:
    return Decimal(text.replace(",", ""))


def blocks(budget: list[list[str]]) -> list[dict]:
    """The Budget tab read the way a person reads it: each payday's date, starting money, what it sets aside for each
    line, and the running balance on its last row."""
    out, block = [], None
    for row in budget:
        if row[:3] == ["Expense", "Budget", "Running Balance"]:
            block = {"payday": date.fromisoformat(row[3]), "lines": {}, "last": None}
            out.append(block)
        elif block and row and row[0] == "Starting money":
            block["start"] = amount(row[2])
        elif block and row:
            block["lines"][row[0]] = amount(row[1])
            block["last"] = amount(row[2])
    return out


class SetABudget(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        key, _, _ = make()
        cls.rows = [json.loads(line) for line in key.decode().splitlines()]
        cls.lines = [r for r in cls.rows if r["kind"] == "line"]
        cls.log = [
            Logged(
                SHEETS_EPOCH + timedelta(days=d), shop, what, Decimal(str(a)), cur, Decimal(str(p)), line, src
            )
            for d, shop, what, a, cur, p, line, src in FIXTURE["after_append"]["log"]
        ]

    def test_the_demo_sheet_is_the_layout_as_the_data_ends(self):
        self.assertEqual(SHEET, copy_at(self.rows, END))

    def test_the_formulas_count_the_rows_she_appends(self):
        """Her rows went in as raw input, so nothing in them was read as a formula, and the sums by month and line,
        the rows with no line and a line typed in small letters included, came out as the layout works them out."""
        self.assertEqual([x.typed() for x in self.log], FIXTURE["after_append"]["log"])
        after = FIXTURE["after_append"]["tabs"]
        self.assertEqual(after, copy_at(self.rows, END, self.log))
        spent = {row[0]: row for row in after["Spent by month"]}
        nov, dec = spent["Line"].index("2026-11-01"), spent["Line"].index("2026-12-01")
        self.assertEqual(
            [spent[k][nov] for k in ("Groceries", "No line", "Total")], ["123.45", "7505.72", "7629.17"]
        )
        self.assertEqual([spent["Eating out"][dec], spent["Total"][dec]], ["1200", "1200"])
        self.assertEqual(after["Fleur"][2][1], "=1+1")  # stayed text
        for name in ("Budget", "Recurring Allocations"):
            self.assertEqual(after[name], SHEET[name])  # nothing outside her tab and its sums moved

    def test_every_date_is_a_date_to_sheets(self):
        """The formulas compare days, so the paydays and the month headings must be dates, not text that looks like one."""
        for name, cells in FIXTURE["dates"].items():
            for row, col, raw in cells:
                self.assertEqual(
                    raw, (date.fromisoformat(SHEET[name][row][col]) - SHEETS_EPOCH).days, (name, row)
                )
        self.assertEqual(len(FIXTURE["dates"]["Budget"]), len(paydays(self.rows)))

    def test_each_month_sets_aside_the_plan(self):
        by_month = defaultdict(lambda: defaultdict(Decimal))
        for b in blocks(SHEET["Budget"]):
            for name, part in b["lines"].items():
                by_month[b["payday"].replace(day=1)][name] += part
        monthly = {x["name"]: Decimal(x["monthly"]) for x in self.lines}
        self.assertEqual(len(by_month), 12)
        for month, parts in by_month.items():
            self.assertEqual(dict(parts), monthly, month)

    def test_each_running_balance_ends_at_what_is_left(self):
        for b in blocks(SHEET["Budget"]):
            self.assertEqual(b["last"], b["start"] - sum(b["lines"].values()), b["payday"])

    def test_the_money_she_has_comes_from_the_key(self):
        """Worked out here from the rows themselves, and on Dec 27 by a separate script for practice-test.md."""
        start = {b["payday"]: b["start"] for b in blocks(SHEET["Budget"])}
        self.assertEqual(start[date(2026, 4, 30)], Decimal("113434.88"))
        self.assertEqual(start[date(2026, 11, 30)], Decimal("28981.20"))
        first = date(2025, 12, 15)
        spent = sum(
            Decimal(r["php"] or r["amount"])
            for r in self.rows
            if r["kind"] == "expense" and r["paid_at"][:10] <= first.isoformat()
        )
        pay = Decimal(31000 + 62000)  # her pay on the 15th and her 13th month pay, both that day
        self.assertEqual(start[first], Decimal(42300 + 2000) + pay - spent)  # her bank and her cash

    def test_a_cut_copy_shows_only_the_paydays_typed_by_then_in_the_same_cells(self):
        at_end = SHEET["Budget"]
        for when in CUTOFFS:
            copy = copy_at(self.rows, when)
            with self.subTest(when=when):
                budget = copy["Budget"]
                self.assertEqual(budget, at_end[: len(budget)])
                typed = [b["payday"] for b in blocks(budget)]
                self.assertEqual(typed, [d for d in paydays(self.rows) if d <= when])
                for name in ("Recurring Allocations", "Spent by month", "Fleur"):
                    self.assertEqual(copy[name], SHEET[name])

    def test_what_she_may_see_holds_no_answers(self):
        """No ID from the key and no shop she paid: the sheet says how much money she has, never where it went."""
        ids = {r["id"] for r in self.rows if r["kind"] in ("plan", "expense", "trap", "line")}
        shops = {r["merchant"] for r in self.rows if r["kind"] == "expense"}
        for when in CUTOFFS:
            text = json.dumps([copy_at(self.rows, when), typed_at(self.rows, when)], ensure_ascii=False)
            self.assertEqual(set(re.findall(r"[\w-]+", text)) & ids, set(), when)
            self.assertEqual({s for s in shops if s in text}, set(), when)

    def test_the_key_check_reads_what_the_sheet_is_made_from(self):
        self.assertEqual(budget_problems(self.rows), [])
        bad = [dict(r) for r in self.rows]
        line = next(r for r in bad if r["kind"] == "line")
        line["tag"], line["from_15th"] = "Fun", "99999.00"
        self.assertEqual(len(budget_problems(bad)), 2)

    def test_it_starts_with_the_data(self):
        with self.assertRaises(ValueError):
            copy_at(self.rows, START - timedelta(days=1))


if __name__ == "__main__":
    unittest.main()
