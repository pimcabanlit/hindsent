"""The budget plan reader and the goal rules, on small invented sheets (hindsent/domain/budget.py and goals.py)."""

import unittest
from datetime import date
from decimal import Decimal

from hindsent.domain.budget import Line, read_plan
from hindsent.domain.goals import due_day, months_after, read_goals
from hindsent.domain.planner import read_planner

PLAN = [
    ["Plan", "Amount", "Running Balance", "Type", "", "Total"],
    ["Salary", "50,000", "50,000", "", "Needs", "20000"],
    ["Rent", "15,000", "35,000", "Need"],
    ["Emergency fund", "5,000", "30,000", "Savings"],
    ["House fund", "2,000", "28,000", "Savings"],
    [],
    ["Notes below the plan", "1", "", "Want"],
]
HEADING = ["Goal", "Target", "Saved", "By when", "Progress"]


def goals(*rows, lines=None, on=date(2026, 6, 30), heading=HEADING):
    planner = read_planner({"Goals": [heading, *rows]})
    return read_goals(planner, read_plan(PLAN).lines if lines is None else lines, on)


class BudgetPlan(unittest.TestCase):
    def test_reads_the_pay_and_each_line(self):
        plan = read_plan(PLAN)
        self.assertEqual(plan.problems, [])
        self.assertEqual(plan.pay, Decimal(50000))
        self.assertEqual(
            plan.lines,
            [Line("Rent", Decimal(15000), "Need", 3), Line("Emergency fund", Decimal(5000), "Savings", 4),
             Line("House fund", Decimal(2000), "Savings", 5)],
        )  # fmt: skip

    def test_stops_at_the_first_row_with_no_name(self):
        self.assertNotIn("Notes below the plan", [x.name for x in read_plan(PLAN).lines])

    def test_a_tab_without_its_columns_reads_nothing(self):
        for heading in (["Plan", "Amount"], ["Plan", "Cost", "Type"], ["Amount", "Type"], []):
            plan = read_plan([heading, ["Rent", "15,000", "Need"]] if heading else [])
            self.assertEqual((plan.lines, [p.kind for p in plan.problems]), ([], ["no_heading"]), heading)

    def test_an_amount_that_is_not_one_number_is_a_problem(self):
        for text in ("about 5k", "4-5k", "~5,000", "five thousand", ""):
            plan = read_plan([PLAN[0], ["Rent", text, "", "Need"]])
            self.assertEqual(plan.lines, [], text)
            self.assertEqual([(p.cell, p.kind) for p in plan.problems], [("B2", "unread_amount")], text)

    def test_two_lines_of_one_name_are_neither(self):
        plan = read_plan([PLAN[0], ["Gifts", "1,000", "", "Want"], ["gifts", "2,000", "", "Want"]])
        self.assertEqual((plan.lines, [p.kind for p in plan.problems]), ([], ["same_name"]))

    def test_a_long_tab_is_not_read(self):
        plan = read_plan([PLAN[0]] + [[f"Line {n}", "1", "", "Need"] for n in range(300)])
        self.assertEqual((plan.lines, [p.kind for p in plan.problems]), ([], ["too_long"]))


class GoalRules(unittest.TestCase):
    def test_a_goal_fed_by_its_line(self):
        found = goals(["Emergency fund (6 mos)", "60,000", "30,000", "Dec 2026", "0.5"])
        self.assertEqual(found.problems, [])
        (g,) = found.goals
        self.assertEqual(
            (g.target, g.saved, g.left, g.percent), (Decimal(60000), Decimal(30000), Decimal(30000), 50)
        )
        self.assertEqual((g.due, g.months_left, g.a_month), (date(2026, 12, 31), 6, Decimal("5000.00")))
        self.assertEqual(
            (g.line, g.line_monthly, g.short_a_month), ("Emergency fund", Decimal(5000), Decimal("0.00"))
        )
        self.assertEqual((g.tab, g.row, g.state), ("Goals", 2, "active"))

    def test_a_goal_no_line_feeds_is_short_all_it_needs(self):
        (g,) = goals(["Japan trip", "[80k]", "", "Mar 2027", "#VALUE!"]).goals
        self.assertEqual((g.saved, g.line, g.line_monthly), (Decimal(0), None, Decimal(0)))
        self.assertEqual(
            (g.months_left, g.a_month, g.short_a_month), (9, Decimal("8888.89"), Decimal("8888.89"))
        )

    def test_a_line_that_does_not_cover_it_leaves_it_short(self):
        (g,) = goals(["House fund", "100,000", "10,000", "2026-12-31"]).goals
        self.assertEqual(
            (g.line, g.a_month, g.short_a_month), ("House fund", Decimal("15000.00"), Decimal("13000.00"))
        )

    def test_only_a_savings_line_fed_by_its_whole_name(self):
        for title in ("Rent deposit", "Emergency", "My fund", "Funded house", "Rent"):
            (g,) = goals([title, "10,000", "0", "Dec 2026"]).goals
            self.assertIsNone(g.line, title)

    def test_two_lines_that_could_feed_it_feed_neither(self):
        found = goals(["Emergency fund and house fund", "10,000", "0", "Dec 2026"])
        self.assertIsNone(found.goals[0].line)
        self.assertEqual([(p.cell, p.kind) for p in found.problems], [("A2", "lines_match")])

    def test_the_percent_rounds_down_and_a_month_rounds_up(self):
        (g,) = goals(["Fund", "10,000", "9,999", "Sep 2026"]).goals
        self.assertEqual((g.percent, g.state, g.a_month), (99, "active", Decimal("0.34")))  # 1 over 3 months

    def test_reached_and_over(self):
        (g,) = goals(["Fund", "10,000", "12,500", "Sep 2026"]).goals
        self.assertEqual(
            (g.percent, g.left, g.a_month, g.state), (125, Decimal(0), Decimal("0.00"), "reached")
        )

    def test_this_month_counts_as_gone(self):
        self.assertEqual(months_after(date(2026, 6, 1), date(2026, 6, 30)), 0)
        self.assertEqual(months_after(date(2026, 6, 30), date(2026, 7, 1)), 1)
        self.assertEqual(months_after(date(2026, 12, 15), date(2027, 1, 31)), 1)
        self.assertEqual(months_after(date(2026, 6, 30), date(2025, 1, 31)), 0)
        (g,) = goals(["Fund", "10,000", "4,000", "Jun 2026"]).goals
        self.assertEqual((g.months_left, g.a_month), (0, Decimal("6000.00")), "due this month: all of it now")
        (g,) = goals(["Fund", "10,000", "4,000", "Jan 2026"]).goals
        self.assertEqual((g.months_left, g.a_month), (0, Decimal("6000.00")), "past due: all of it now")

    def test_dates_it_reads(self):
        for text, day in (("Dec 2026", date(2026, 12, 31)), ("December 2026", date(2026, 12, 31)),
                          ("Feb 2028", date(2028, 2, 29)), ("Sept 2026", date(2026, 9, 30)),
                          ("Dec 15, 2026", date(2026, 12, 15)), ("15 Dec 2026", date(2026, 12, 15)),
                          ("2026-12-15", date(2026, 12, 15)), (" dec. 2026 ", date(2026, 12, 31))):  # fmt: skip
            self.assertEqual(due_day(text), day, text)
        for text in (
            "",
            "soon",
            "Dec",
            "2026",
            "Feb 30, 2026",
            "2026-13-01",
            "12/15/2026",
            "Dec 1926",
            "Decem 2026",
        ):
            self.assertIsNone(due_day(text), text)

    def test_a_goal_it_cannot_read_is_left_out_and_named(self):
        found = goals(
            ["No target", "", "0", "Dec 2026"],
            ["Range", "[70-80k]", "0", "Dec 2026"],
            ["Saved text", "10,000", "some", "Dec 2026"],
            ["Saved range", "10,000", "1-2k", "Dec 2026"],
            ["No date", "10,000", "0", "someday"],
            ["Zero", "0", "0", "Dec 2026"],
            ["Good", "10,000", "0", "Dec 2026"],
        )
        self.assertEqual([g.title for g in found.goals], ["Good"])
        self.assertEqual(
            [(p.cell, p.kind) for p in found.problems],
            [("B2", "no_target"), ("B3", "no_target"), ("C4", "no_saved"), ("C5", "no_saved"), ("D6", "no_due"),
             ("B7", "no_target")],
        )  # fmt: skip

    def test_the_sheets_progress_is_checked_not_used(self):
        for shown, differs in (("0.5", False), ("50%", False), ("0.4999", True), ("49.99%", True), ("0.50", False), ("50.0%", False), ("0.6", True),
                               ("60%", True), ("0.51", True), ("#VALUE!", False), ("", False), ("half", False)):  # fmt: skip
            found = goals(["Fund", "10,000", "5,000", "Dec 2026", shown])
            self.assertEqual(found.goals[0].percent, 50, shown)
            self.assertEqual([(p.cell, p.kind) for p in found.problems], [("E2", "progress_differs")] if differs else [],
                             shown)  # fmt: skip

    def test_tables_that_are_not_goals_are_left_alone(self):
        planner = read_planner({"Trip": [["Day", "Item", "Est.", "Actual"], ["Fri, Mar 6", "Bus", "1k", ""]],
                                "Wishlist": [["Item", "Price", "Priority"], ["Bag", "2k", "Low"]]})  # fmt: skip
        self.assertEqual(read_goals(planner, [], date(2026, 6, 30)).goals, [])

    def test_a_huge_or_long_amount_is_a_problem_not_a_crash(self):
        """Anyone who can edit the sheet can type any text. Decimal keeps 28 digits, so a longer number would fail the
        sums; the amount reader refuses one over 15 digits, and text over 40 characters, before any sum."""
        for text in ("1" * 29, "1" * 27 + "k", "1" * 16, "about" + " " * 50_000 + "x"):
            plan = read_plan([PLAN[0], ["Rent", text, "", "Need"]])
            self.assertEqual([p.kind for p in plan.problems], ["unread_amount"], text[:30])
            found = goals(["Huge", text, "0", "Jun 2026"], ["Real goal", "180,000", "1,000", "Dec 2026"])
            self.assertEqual([g.title for g in found.goals], ["Real goal"], text[:30])
            self.assertEqual([p.kind for p in found.problems], ["no_target"], text[:30])
        (g,) = goals(["Biggest", "999,999,999,999,999k", "0.01", "Jun 2026"]).goals
        self.assertEqual((g.months_left, g.a_month), (0, Decimal("999999999999998999.99")))

    def test_too_many_goals_reads_none(self):
        found = goals(*[[f"Goal {n}", "1,000", "0", "Dec 2026"] for n in range(51)])
        self.assertEqual((found.goals, [p.kind for p in found.problems]), ([], ["too_many"]))


if __name__ == "__main__":
    unittest.main()
