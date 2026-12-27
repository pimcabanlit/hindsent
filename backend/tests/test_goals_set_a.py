"""Set A's two goals, read from its sheets at every cutoff and from the demo account's sheets (build plan, Phase 3,
task 1). Done when each goal's progress matches a count made by hand.

The numbers in HAND were counted by hand from the sheets as the cut copies show them, not by the code under test: the
Goals tab's Target, Saved and By when, the plan tab's "Emergency fund" line of ₱8,000 tagged Savings, and the rules in
`hindsent/domain/goals.py` (this month counts as gone; a month's need rounds up to the centavo; the percent rounds down).
For example on Jun 30: ₱143,000 of ₱180,000 is 79.4%, so 79; ₱37,000 left over Jul to Dec is ₱6,166.67 a month, which
the line's ₱8,000 covers. The Japan trip has ₱80,000 to go over Jul to Mar, ₱8,888.89 a month, and no line feeds it.
"""

import json
import unittest
from datetime import date
from decimal import Decimal
from pathlib import Path

from hindsent.domain.budget import read_plan
from hindsent.domain.goals import read_goals
from hindsent.domain.planner import Merge, read_planner
from practice.fleur import budget, sheet
from practice.fleur.engine import END
from practice.fleur.make import make

HERE = Path(__file__).parent
PLANNER = json.loads((HERE / "planner_set_a.json").read_text())["tabs"]
BUDGET = json.loads((HERE / "budget_set_a.json").read_text())["tabs"]

# on: (emergency fund: saved, percent, months left, a month), (Japan: months left, a month)
HAND = {
    date(2026, 1, 31): (("103000", 57, 11, "7000.00"), (14, "5714.29")),
    date(2026, 6, 30): (("143000", 79, 6, "6166.67"), (9, "8888.89")),
    date(2026, 7, 31): (("151000", 83, 5, "5800.00"), (8, "10000.00")),
    date(2026, 8, 31): (("159000", 88, 4, "5250.00"), (7, "11428.58")),
    date(2026, 9, 30): (("167000", 92, 3, "4333.34"), (6, "13333.34")),
    END: (("183000", 101, 1, "0.00"), (4, "20000.00")),
}


def planner_of(tabs: dict) -> object:
    return read_planner(
        {name: tab["values"] for name, tab in tabs.items()},
        {name: [Merge.from_sheets(m) for m in tab["merges"]] for name, tab in tabs.items()},
        {name: tab["struck"] for name, tab in tabs.items()},
    )


class SetAGoals(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        key, _, _ = make()
        cls.rows = [json.loads(line) for line in key.decode().splitlines()]

    def cut(self, when: date):
        """The planner and the budget's plan as she may see them on `when`, as Sheets shows them."""
        tabs = {
            name: {"values": sheet.shown(tab["values"]), "merges": tab["merges"], "struck": tab["struck"]}
            for name, tab in sheet.copy_at(self.rows, when).items()
        }
        return planner_of(tabs), read_plan(budget.copy_at(self.rows, when)["Recurring Allocations"])

    def check(self, planner, plan, on: date):
        self.assertEqual(plan.problems, [])
        found = read_goals(planner, plan.lines, on)
        self.assertEqual(found.problems, [], on)
        self.assertEqual([g.title for g in found.goals], ["Emergency fund (6 months)", "Japan w/ Migs"])
        fund, japan = found.goals
        (saved, percent, months, a_month), (japan_months, japan_a_month) = HAND[on]

        self.assertEqual((fund.target, fund.due, fund.line, fund.line_monthly),
                         (Decimal(180000), date(2026, 12, 31), "Emergency fund", Decimal(8000)))  # fmt: skip
        self.assertEqual((fund.saved, fund.percent, fund.months_left, fund.a_month),
                         (Decimal(saved), percent, months, Decimal(a_month)), on)  # fmt: skip
        self.assertEqual(fund.left, max(Decimal(180000) - Decimal(saved), Decimal(0)))
        self.assertEqual(fund.short_a_month, Decimal(0), "the line's 8,000 covers what it needs")
        self.assertEqual(fund.state, "reached" if on == END else "active")

        self.assertEqual((japan.target, japan.saved, japan.due, japan.percent, japan.left),
                         (Decimal(80000), Decimal(0), date(2027, 3, 31), 0, Decimal(80000)))  # fmt: skip
        self.assertEqual((japan.months_left, japan.a_month), (japan_months, Decimal(japan_a_month)), on)
        self.assertIsNone(japan.line, "no line feeds the Japan trip")
        self.assertEqual(japan.short_a_month, japan.a_month)
        return found

    def test_each_cut_copy_matches_the_hand_count(self):
        for when in HAND:
            with self.subTest(when=when):
                self.check(*self.cut(when), when)

    def test_the_demo_sheets_match_the_hand_count(self):
        found = self.check(planner_of(PLANNER), read_plan(BUDGET["Recurring Allocations"]), END)
        self.assertEqual(found.goals[0].percent, 101)

    def test_the_broken_progress_formula_hides_nothing(self):
        """The Japan target typed as [80k] makes the sheet's own progress #VALUE!. The planner reader reports it, and the
        goal's numbers come from the target and what is saved, never from that cell."""
        planner = planner_of(PLANNER)
        self.assertIn(("Goals", "E3", "formula_error"), {(p.tab, p.cell, p.kind) for p in planner.problems})
        self.assertEqual(read_goals(planner, [], END).goals[1].target, Decimal(80000))

    def test_what_is_saved_is_her_savings_payments(self):
        """The Saved cell is typed on the 1st of each month, so it holds the ₱95,000 she starts with and every payment to
        the Emergency fund line before that day: a count from the key, apart from the sheet."""
        start = Decimal(95000)
        for when in HAND:
            first = when.replace(day=1)
            paid = sum(
                (Decimal(r["amount"]) for r in self.rows
                 if r["kind"] == "expense" and r["line"] == "savings" and date.fromisoformat(r["paid_at"][:10]) < first),
                Decimal(0),
            )  # fmt: skip
            planner, plan = self.cut(when)
            self.assertEqual(read_goals(planner, plan.lines, when).goals[0].saved, start + paid, when)


if __name__ == "__main__":
    unittest.main()
