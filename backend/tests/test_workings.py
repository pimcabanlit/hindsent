"""Her code (Phase 9, task 4, part 2): the small Python plain code walks itself. What it can't reach, its limits, that it
runs the same every time, and that every number remembers the cells it came from and what she typed. No network."""

import unittest
from datetime import date
from decimal import Decimal as D

from hindsent.domain import workings as w
from hindsent.domain.chat import amount, price_range
from hindsent.domain.planner import cell_name

TRIP = [
    ["What", "Cost", "Paid"],
    ["Bus", "1,200", "yes"],
    ["Hotel", "₱6,400", "no"],
    ["Food", "around 2k", ""],
    ["Total", "7,600", ""],
]
GOALS = [["Goal", "Saved", "By"], ["Laptop", "15,000", "Jun 2027"], ["Baguio trip [15k]", "", "Fri, Feb 12"]]
SHEETS = {("budget", "Trip"): TRIP, ("planner", "Goals"): GOALS}


def read(file, tab, where):
    if (file, tab) not in SHEETS:
        raise w.Fault(f"no tab {tab}")
    rows = SHEETS[(file, tab)]
    got = [[(cell_name(r, c), v or None) for c, v in enumerate(row)] for r, row in enumerate(rows)]
    return f"A1:{cell_name(len(rows) - 1, len(rows[0]) - 1)}", got


TODAY = date(2026, 12, 28)


def run(code: str) -> w.Outcome:
    return w.run(code, read, list(SHEETS), amount, TODAY, price_range)


def refused(test, code: str, words: str) -> None:
    with test.assertRaises(w.Fault) as caught:
        run(code)
    test.assertIn(words, str(caught.exception))


def cells(*places: str, file="budget", tab="Trip") -> frozenset:
    return frozenset((file, tab, p) for p in places)


class WhatItCanDo(unittest.TestCase):
    def test_it_subtracts_and_works_across_tabs(self):
        out = run(
            'trip = cells("budget", "Trip")\n'
            "spent = sum(r[1] for r in trip[1:4] if is_number(r[1]))\n"
            "show(spent, money=True)\n"
            'goal = cells("planner", "Goals")[1][1]\n'
            "show(goal - spent, money=True)\n"
        )
        self.assertEqual([s.value for s in out.shown], [D(7600), D(7400)])
        self.assertEqual(out.shown[0].cells, cells("B2", "B3"))
        self.assertEqual(out.shown[1].cells, cells("B2", "B3") | cells("B2", file="planner", tab="Goals"))
        self.assertEqual(out.shown[1].typed, ())
        self.assertTrue(out.shown[1].money)
        self.assertEqual(out.read, [("budget", "Trip", "A1:C5"), ("planner", "Goals", "A1:C3")])

    def test_an_amount_in_a_planner_entry_is_still_that_cells(self):
        out = run(
            'entry = cells("planner", "Goals")[2][0]\n'
            'price = amount(entry.split("[")[1].strip("]"))\n'
            "show(price, money=True)\n"
        )
        self.assertEqual(out.shown[0].value, D(15000))
        self.assertEqual(out.shown[0].cells, cells("A3", file="planner", tab="Goals"))

    def test_a_number_she_typed_is_named_with_the_value(self):
        out = run('show(10000 - cells("budget", "Trip")[4][1])\nshow(cells("budget", "Trip")[4][1] / 3)')
        self.assertEqual((out.shown[0].value, out.shown[0].typed), (D(2400), (D(10000),)))
        self.assertEqual(
            (out.shown[1].value, out.shown[1].typed, out.shown[1].rounded), (D("2533.33"), (D(3),), True)
        )

    def test_counts_remember_what_they_counted(self):
        out = run('rows = cells("budget", "Trip")\nshow(len([r for r in rows if r[2] == "no"]))')
        self.assertEqual(out.shown[0].value, D(1))
        self.assertEqual(out.shown[0].cells, cells("A3", "B3", "C3"))

    def test_a_cells_text_is_shown_whole_only(self):
        out = run('show(cells("budget", "Trip")[3][0])')
        self.assertEqual((out.shown[0].value, out.shown[0].cells), ("Food", cells("A4")))
        refused(self, 'show(cells("budget", "Trip")[3][0].lower())', "only as a cell holds it")
        refused(self, 'show("I think 5000")', "only as a cell holds it")

    def test_python_she_needs(self):
        out = run(
            'rows = cells("budget", "Trip")[1:4]\n'
            "costs = {}\n"
            "for name, cost, paid in rows:\n"
            "    if cost is None or not is_number(cost):\n"
            "        continue\n"
            "    costs[name.lower()] = cost\n"
            "top = max(costs.items(), key=lambda kv: kv[1])\n"
            'print(top[0], sorted(costs.values(), reverse=True), f"{len(costs)} costs")\n'
            "show(top[1])\n"
            "total = 0\n"
            "for c in costs.values():\n"
            "    total += c\n"
            "show(round(total / len(costs), 0))\n"
            "i = 0\n"
            "while i < 3:\n"
            "    i += 1\n"
            "show(min(r[1] for r in rows if is_number(r[1])) + 0)\n"
        )
        self.assertEqual(out.printed, "hotel [6400, 1200] 2 costs\n")
        self.assertEqual([s.value for s in out.shown], [D(6400), D(3800), D(1200)])
        self.assertEqual(out.shown[1].typed, ())  # dividing by a count of cells types nothing

    def test_dates_as_a_sheet_shows_them(self):
        out = run(
            'goals = cells("planner", "Goals")\n'
            "by = date(goals[1][2])\n"
            "trip = date(goals[2][2], year=2027)\n"
            "show(by - today())\n"
            "show(trip - today())\n"
            "months = (year_of(by) - year_of(today())) * 12 + month_of(by) - month_of(today())\n"
            "show(goals[1][1] / months, money=True)\n"
            "print(weekday_of(trip), month_name(add_months(trip, 11)), trip + 30, days_in_month(trip))\n"
            'show(trip - date("2026-12-28"))\n'
        )
        self.assertEqual([s.value for s in out.shown], [D(155), D(46), D(2500), D(46)])
        self.assertEqual(out.shown[0].cells, cells("C2", file="planner", tab="Goals"))
        self.assertEqual(out.shown[0].typed, ())
        self.assertEqual(out.shown[2].cells, cells("B2", "C2", file="planner", tab="Goals"))
        self.assertEqual(out.shown[3].typed, (date(2026, 12, 28),))  # a date she typed is named as hers
        self.assertEqual(out.printed, "Friday January 2027-03-14 28\n")
        for text, want in (("2027-02-12", date(2027, 2, 12)), ("Feb 12, 2027", date(2027, 2, 12)),
                           ("12 February 2027", date(2027, 2, 12)), ("Jun 2027", date(2027, 6, 1)),
                           ("Feb 30", None), ("soon", None), ("Fri, Feb 12", date(2026, 2, 12))):  # fmt: skip
            self.assertEqual(w.read_date(text, 2026), want, text)
        refused(self, "x = today() * 2", "dates take")
        refused(self, "x = date(5)", "reads text")

    def test_powers_for_growth(self):
        out = run(
            'saved = cells("planner", "Goals")[1][1]\nshow(round(saved * (1 + 0.005) ** 12, 2), money=True)'
        )
        self.assertEqual(out.shown[0].value, D("15925.17"))
        self.assertEqual(out.shown[0].typed, (D("0.005"), D(1), D(12)))
        refused(self, "x = 2 ** 1000", "a power of at most")
        refused(self, "x = (0 - 2) ** 0.5", "raised to a part")

    def test_a_range_of_prices_keeps_both_ends_from_its_cell(self):
        out = run(
            'food = cells("budget", "Trip")[3][1]\nlow, high = price_range(food)\nshow(low)\nshow(high)'
        )
        self.assertEqual([(s.value, s.cells, s.typed) for s in out.shown],
                         [(D(2000), cells("B4"), ()), (D(2000), cells("B4"), ())])  # fmt: skip
        out = run('t = cells("budget", "Trip")[1][1]\nlow, high = price_range("7-8k")\nshow(t + high)')
        self.assertEqual(out.shown[0].typed, (D(8000),))

    def test_her_names_may_shadow_a_function_and_keep_to_her_code(self):
        out = run('day = cells("budget", "Trip")[1][1]\nshow(day)')
        self.assertEqual(out.shown[0].value, D(1200))

    def test_an_empty_cell_is_none_and_says_so(self):
        refused(self, 'x = cells("budget", "Trip")[3][2] + 1', "an empty cell is None")


class WhatItCantReach(unittest.TestCase):
    def test_no_imports_attributes_or_functions_of_pythons(self):
        for code, words in [
            ("import os", "isn't allowed"),
            ("from os import system", "isn't allowed"),
            ("x = ().__class__", "attributes are only methods"),
            ('x = "a".__len__()', "no method __len__"),
            ('x = "a".format(1)', "no method format"),
            ("open('x')", "name open isn't set"),
            ("eval('1')", "name eval isn't set"),
            ("getattr(1, 'x')", "name getattr isn't set"),
            ("__builtins__", "isn't allowed"),
            ("def f():\n    pass", "isn't allowed"),
            ("class A:\n    pass", "isn't allowed"),
            ("try:\n    x = 1\nexcept Exception:\n    pass", "isn't allowed"),
            ("with x:\n    pass", "isn't allowed"),
            ("x = {1, 2}", "Set isn't allowed"),
            ("x = (lambda: 1).__code__", "attributes are only methods"),
            ("_x = 1", "can't be set"),
            ("x = [1] * 10", "can't be put together"),
            ("x = 1j", "only numbers, text"),
            ("x = b'a'", "only numbers, text"),
            ("x = f'{1:>10}'", "with no format"),
            ('x = cells("budget", "Secrets")', "no tab Secrets"),
        ]:
            with self.subTest(code=code):
                refused(self, code, words)

    def test_her_own_tuple_is_never_called_as_a_function(self):
        refused(self, 'f = ("builtin", "cells")\nf()', "can't be called")
        refused(self, 'f = ("method", "x", "__class__")\nf()', "can't be called")

    def test_a_number_from_no_cell_is_never_shown(self):
        for code in ["show(5000)", 'show(len("aaaaa"))', "show(sum(range(3)))", "show(len([]))"]:
            with self.subTest(code=code):
                refused(self, code, "from no cell")
        out = run('show(len("aaaaa") + cells("budget", "Trip")[1][1] * 0)')
        self.assertEqual(out.shown[0].typed, (D(0), D(5)))  # laundered through a cell, it is still named

    def test_no_number_she_types_is_free(self):
        # the security review's three: a number built from 0, 1 and 100, a count of one cell made many times, and a
        # count kept by adding 1. Each is shown, and each names what she typed into it
        trip = 'c = cells("budget", "Trip")[1][1]\n'
        for code, typed in [
            (trip + "show(c * 0 + 100 * 100 * 100 / (1 + 1), money=True)", (D(0), D(1), D(100))),
            (trip + "show(len([c for i in range(12345)]), money=True)", (D(12345),)),
            (trip + "n = c - c\nfor i in range(4321):\n    n += 1\nshow(n, money=True)", (D(1),)),
            (trip + "show(c * 100 / 4)", (D(4), D(100))),
        ]:
            with self.subTest(code=code):
                self.assertEqual(run(code).shown[0].typed, typed)
        # a total started at 0 owes nothing to that 0, and a count of cells of their own is the cells'
        out = run('t = 0\nfor r in cells("budget", "Trip")[1:3]:\n    t += amount(r[1])\nshow(t)')
        self.assertEqual(out.shown[0].typed, ())
        out = run('show(len([r for r in cells("budget", "Trip")[1:] if r[1] is not None]))')
        self.assertEqual(out.shown[0].typed, ())
        out = run(
            'show(len(cells("budget", "Trip")[1:] + cells("budget", "Trip")[1:]))'
        )  # the same rows twice
        self.assertTrue(out.shown[0].typed)


class ItsLimits(unittest.TestCase):
    def test_steps_sizes_and_depth(self):
        refused(self, "while True:\n    pass", "steps")
        refused(self, "x = []\nfor i in range(20000):\n    x.append(list(range(20000)))", "steps")
        refused(self, "x = list(range(30000))", "a range of more than")
        refused(self, 'x = "a"\nfor i in range(20):\n    x = x + x', "a text grew past")
        refused(self, "f = lambda n: f(n)\nf(1)", "too deep")
        refused(self, "x = 1" + " + 1" * 70, "nests too deep")
        refused(self, "x = 10000000000 * 10000000000", "too large")
        refused(self, "x = 1 / 0", "divided by zero")
        refused(self, "x = 1\n" * w.LINES_MAX, "lines")
        refused(self, "break", "inside a loop")
        refused(self, "x = (", "isn't Python")
        refused(self, "   ", "no code")

    def test_at_most_twenty_values_shown(self):
        refused(self, 'v = cells("budget", "Trip")[1][1]\nfor i in range(21):\n    show(v)', "at most 20")

    def test_a_fault_names_its_line(self):
        refused(self, "x = 1\ny = z", "line 2: name z isn't set")


class TheSameEveryTime(unittest.TestCase):
    def test_two_runs_show_the_same_values_in_the_same_order(self):
        code = (
            'by = {}\nfor r in cells("budget", "Trip")[1:]:\n    by[r[0]] = r[1]\n'
            "for k in by:\n    if is_number(by[k]):\n        show(by[k])\n"
        )
        self.assertEqual(run(code).shown, run(code).shown)
        self.assertEqual([s.value for s in run(code).shown], [D(1200), D(6400), D(7600)])


class Spans(unittest.TestCase):
    def test_cells_as_short_ranges(self):
        self.assertEqual(w.spans(["D5", "D6", "D7", "E5", "E6", "E7", "F3", "A1"]), ["A1", "F3", "D5:E7"])
        self.assertEqual(w.spans(["B2", "B4"]), ["B2", "B4"])


if __name__ == "__main__":
    unittest.main()
