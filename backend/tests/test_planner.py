"""The planner reader on the invented planner read through Fly (build plan, Phase 1 spike 3), and on small made-up
grids for each thing it checks.

`planner_shape.json` holds what the two Sheets reads returned on Dec 26 from "Planner shape test (invented)" in the
demo account. The answer key below was written from what was typed into that sheet, not from the reader's output.
"""

import json
import unittest
from datetime import date
from decimal import Decimal
from pathlib import Path

from hindsent.domain.planner import MAX_CELLS, Merge, Price, cell_name, read_amount, read_planner

SHAPE = json.loads((Path(__file__).parent / "planner_shape.json").read_text())["tabs"]
VALUES = {name: tab["values"] for name, tab in SHAPE.items()}
MERGES = {name: [Merge.from_sheets(m) for m in tab["merges"]] for name, tab in SHAPE.items()}
STRUCK = {name: tab.get("struck", []) for name, tab in SHAPE.items()}

J, F = 1, 2  # months of 2027


def d(month: int, day: int) -> date:
    return date(2027, month, day)


# cell, first day, last day, title, low, high, a guess, bracketed words, crossed out
CALENDAR = [
    ("F4", d(J, 1), d(J, 1), "New Year lunch at Lola's", None, None, False, (), False),
    ("G4", d(J, 2), d(J, 2), "Grab home", 450, 450, False, (), False),
    ("B7", d(J, 4), d(J, 4), "Gym renewal", 2000, 2000, False, (), False),
    ("C7", d(J, 5), d(J, 5), "Rent", 12000, 12000, False, (), False),
    ("C7", d(J, 5), d(J, 5), "Water bill", 400, 400, False, (), False),
    ("F7", d(J, 8), d(J, 8), "Dentist cleaning", 1500, 1500, False, (), False),
    ("G8", d(J, 9), d(J, 9), "Mia's bday dinner", 3000, 3000, False, (), False),
    ("D10", d(J, 13), d(J, 13), "Netflix", 549, 549, False, (), False),
    ("F10", d(J, 15), d(J, 15), "Payday", None, None, False, (), False),
    ("G10", d(J, 16), d(J, 16), "Concert w/ Ana", 4000, 4000, False, (), True),
    ("F11", d(J, 15), d(J, 15), "Credit card due", 8200, 8200, False, (), False),
    ("B13", d(J, 18), d(J, 20), "Mom visiting", None, None, False, (), False),
    ("G13", d(J, 23), d(J, 23), "Haircut", 500, 500, True, (), False),
    ("F14", d(J, 22), d(J, 22), "Jan 22 - pay internet", 1699, 1699, False, (), False),
    ("C16", d(J, 26), d(J, 26), "Team dinner", 2000, 3000, False, (), False),
    ("F16", d(J, 29), d(J, 29), "Payday", None, None, False, (), False),
    ("G16", d(J, 30), d(J, 30), "Ninong duties (gift)", 1000, 1000, False, (), False),
    ("A19", d(J, 31), d(J, 31), "Meal prep groceries", 2500, 2500, False, (), False),
    ("C25", d(F, 2), d(F, 2), "Rent", 12000, 12000, False, (), False),
    ("F25", d(F, 5), d(F, 5), "Electric bill", 3000, 3000, True, (), False),
    ("D28", d(F, 10), d(F, 10), "Netflix", 549, 549, False, (), False),
    ("F28", d(F, 12), d(F, 13), "Baguio trip", 15000, 15000, False, (), False),
    ("A31", d(F, 14), d(F, 14), "Valentine's (stay home)", None, None, False, (), False),
    ("B31", d(F, 15), d(F, 15), "Payday", None, None, False, (), False),
    ("B34", d(F, 22), d(F, 22), "Car registration", 1800, 1800, False, (), False),
    ("F34", d(F, 26), d(F, 26), "Tita Rose's 60th", None, None, False, ("paid",), False),
    ("A37", d(F, 28), d(F, 28), "Payday", None, None, False, (), False),
]
# tab, sheet row, day, what, money column, low, high, a guess
TABLES = [
    ("Baguio trip", 5, d(F, 12), "Bus to Baguio", "Est.", 1500, 1500, False),
    ("Baguio trip", 6, d(F, 12), "Airbnb (2 nights)", "Est.", 6400, 6400, False),
    ("Baguio trip", 7, d(F, 12), "Dinner at Good Taste", "Est.", 2000, 2000, False),
    ("Baguio trip", 8, d(F, 13), "Strawberry farm + pasalubong", "Est.", 1500, 1500, False),
    ("Baguio trip", 9, d(F, 13), "Cafe hopping", "Est.", 800, 800, False),
    ("Baguio trip", 10, d(F, 14), "Bus home", "Est.", 1500, 1500, False),
    ("Wishlist", 2, None, "Air fryer", "Price", 3500, 3500, False),
    ("Wishlist", 3, None, "Running shoes", "Price", 4995, 4995, False),
    ("Wishlist", 4, None, "Kindle", "Price", 7000, 8000, True),
    ("Wishlist", 5, None, "Phone case", "Price", 650, 650, False),
    ("Goals", 2, None, "Emergency fund", "Target", 60000, 60000, False),
    ("Goals", 3, None, "Japan trip fund", "Target", 80000, 80000, False),
    ("Goals", 4, None, "Pay off credit card", "Target", 25000, 25000, False),
]
SHEET_PROBLEMS = [
    ("Baguio trip", "C12", "total_differs", "the sheet says 10,200; the items add to 13,700"),
    ("Goals", "E3", "formula_error", "#VALUE!"),
]


def events_as_rows(planner):
    return [
        (
            e.cell,
            e.day,
            e.last_day,
            e.title,
            e.price and int(e.price.low),
            e.price and int(e.price.high),
            bool(e.price and e.price.guess),
            e.words,
            e.crossed_out,
        )
        for e in planner.events
    ]


def problems_as_rows(planner):
    return [(p.tab, p.cell, p.kind, p.detail) for p in planner.problems]


class InventedPlanner(unittest.TestCase):
    def test_every_item_reads_right_with_the_layout_read(self):
        planner = read_planner(VALUES, MERGES, STRUCK)
        self.assertEqual(events_as_rows(planner), CALENDAR)
        rows = []
        for row, (*_, money, _, _, _) in zip(planner.rows, TABLES, strict=True):
            price = row.amounts[money]
            what = row.cells.get("What") or next(iter(row.cells.values()))
            rows.append(
                (row.tab, row.line, row.day, what, money, int(price.low), int(price.high), price.guess)
            )
        self.assertEqual(rows, TABLES)
        self.assertEqual(problems_as_rows(planner), SHEET_PROBLEMS)

    def test_the_values_read_alone_misses_spans_and_crossed_out_text_and_says_so(self):
        planner = read_planner(VALUES)
        # Crossed out is unknown for every event, not False: the crossed-out concert would count as a coming cost
        self.assertEqual({e.crossed_out for e in planner.events}, {None})
        # Apart from that, only the two events merged across days differ: each reads as its first day alone
        got = events_as_rows(planner)
        wrong = [(w[0], w[3], g[2]) for g, w in zip(got, CALENDAR, strict=True) if g[:-1] != w[:-1]]
        self.assertEqual(wrong, [("B13", "Mom visiting", d(J, 18)), ("F28", "Baguio trip", d(F, 12))])
        self.assertEqual(
            problems_as_rows(planner), [("2027 Calendar", "A1", "no_layout", ""), *SHEET_PROBLEMS]
        )

    def test_a_sheet_in_us_english_turns_trip_days_into_this_years_dates(self):
        """Typed into a US English sheet, "Fri, Feb 12" became Feb 12 of the year it was typed in, shown as "Thu, Feb 12",
        and "JANUARY 2027" became "January 2027". The reader reads the same items and says which days moved."""
        us = json.loads((Path(__file__).parent / "planner_shape_us.json").read_text())["tabs"]
        self.assertEqual((us["Sheet2"][4][0], us["Sheet1"][0][0]), ("Thu, Feb 12", "January 2027"))
        planner, fil = read_planner(us), read_planner(VALUES)
        self.assertEqual(
            [(e.cell, e.day, e.title, e.price) for e in planner.events],
            [(e.cell, e.day, e.title, e.price) for e in fil.events],
        )
        self.assertEqual(
            [(r.line, r.day, r.amounts) for r in planner.rows], [(r.line, r.day, r.amounts) for r in fil.rows]
        )
        self.assertEqual(
            problems_as_rows(planner),
            [
                ("Sheet1", "A1", "no_layout", ""),
                ("Sheet2", "A5", "wrong_weekday", "2027-02-12 is a friday"),
                ("Sheet2", "A8", "wrong_weekday", "2027-02-13 is a saturday"),
                ("Sheet2", "A10", "wrong_weekday", "2027-02-14 is a sunday"),
                # The peso amounts stayed text in a US sheet, so its own Total left out even more
                ("Sheet2", "C12", "total_differs", "the sheet says 3,800; the items add to 13,700"),
                ("Sheet4", "E3", "formula_error", "#VALUE!"),
            ],
        )

    def test_reads_numbers_as_well_as_text(self):
        """The unformatted read gives day numbers as numbers."""
        values = {
            "Cal": [
                ["JANUARY 2027"],
                ["SUN", "MON", "TUE", "WED", "THU", "FRI", "SAT"],
                [None, "", "", "", "", 1, 2],
            ]
            + [["", "", "", "", "", "Lunch [1k]"]]
        }
        planner = read_planner(values, {}, {})
        self.assertEqual([(e.day, e.title) for e in planner.events], [(d(J, 1), "Lunch")])


WEEK = ["SUN", "MON", "TUE", "WED", "THU", "FRI", "SAT"]


def calendar(heading: str, *rows: list[str], tab: str = "Calendar"):
    return read_planner({tab: [[heading], WEEK, *rows]}, {}, {})


class Checks(unittest.TestCase):
    def test_amounts(self):
        for text, price in (
            ("2k", Price(Decimal(2000), Decimal(2000))),
            ("1.5k", Price(Decimal(1500), Decimal(1500))),
            ("P8,200", Price(Decimal(8200), Decimal(8200))),
            ("₱6,400", Price(Decimal(6400), Decimal(6400))),
            ("PHP 1,250.50", Price(Decimal("1250.5"), Decimal("1250.5"))),
            ("~500", Price(Decimal(500), Decimal(500), guess=True)),
            ("2-3k", Price(Decimal(2000), Decimal(3000))),
            ("1.5k-2k", Price(Decimal(1500), Decimal(2000))),
            ("500 - 800", Price(Decimal(500), Decimal(800))),
            ("around 7-8k", Price(Decimal(7000), Decimal(8000), guess=True)),
            ("paid", None),
            ("2kk", None),
            ("", None),
        ):
            with self.subTest(text):
                self.assertEqual(read_amount(text), price)
        self.assertEqual(str(read_amount("1.5k").low), "1500")

    def test_cell_names(self):
        self.assertEqual(
            [cell_name(0, 0), cell_name(9, 6), cell_name(0, 25), cell_name(4, 26)], ["A1", "G10", "Z1", "AA5"]
        )

    def test_a_day_on_the_wrong_weekday(self):
        # Jan 1, 2026 was a Thursday, so a 2026 heading over a 2027 layout is caught
        planner = calendar("JANUARY 2026", ["", "", "", "", "", "1", "2"])
        self.assertEqual([p.kind for p in planner.problems], ["wrong_weekday", "wrong_weekday"])
        self.assertEqual(planner.problems[0].detail, "2026-01-01 is a thursday")

    def test_days_out_of_order(self):
        planner = calendar(
            "JANUARY 2027", ["", "", "", "", "", "1", "2"], ["4", "5", "6", "7", "8", "9", "10"]
        )
        self.assertIn(("A4", "out_of_order"), [(p.cell, p.kind) for p in planner.problems])

    def test_the_year_can_come_from_the_tab_name(self):
        with_year = calendar(
            "JANUARY", ["", "", "", "", "", "1"], ["", "", "", "", "", "Lunch"], tab="2027 Plans"
        )
        self.assertEqual([(e.day, e.title) for e in with_year.events], [(d(J, 1), "Lunch")])
        without = calendar("JANUARY", ["", "", "", "", "", "1"], ["", "", "", "", "", "Lunch"])
        self.assertEqual(([p.kind for p in without.problems], without.events), (["no_year"], []))

    def test_a_month_with_no_row_of_day_names_says_so(self):
        # As in a planner whose months start with their day numbers (the private run, Dec 28): nothing can be placed,
        # and the reader says why for each such month, so an empty month is never read as a quiet one
        rows = [
            ["DECEMBER 2026"],
            ["", "", "1", "2", "3", "4", "5"],
            ["", "", "Rent [12k]"],
            ["JANUARY 2027"],
            WEEK,
            ["", "", "", "", "", "1", "2"],
            ["", "", "", "", "", "Lunch"],
        ]
        planner = read_planner({"Plans": rows}, {}, {})
        self.assertEqual([(p.cell, p.kind) for p in planner.problems], [("A1", "no_weekdays")])
        self.assertEqual([(e.day, e.title) for e in planner.events], [(d(J, 1), "Lunch")])
        last = read_planner({"Plans": rows[3:] + rows[:3]}, {}, {})
        self.assertEqual([(p.cell, p.kind) for p in last.problems], [("A5", "no_weekdays")])
        self.assertEqual(
            [p.kind for p in calendar("JANUARY", ["", "", "", "", "", "1"]).problems], ["no_year"]
        )

    def test_text_under_no_day_or_outside_the_week(self):
        planner = calendar(
            "JANUARY 2027", ["", "", "", "", "", "1", "2"], ["Lunch", "", "", "", "", "", "", "note"]
        )
        self.assertEqual(
            [(p.cell, p.kind, p.detail) for p in planner.problems],
            [("A4", "no_day", "Lunch"), ("H4", "outside", "note")],
        )

    def test_a_date_in_the_text_that_disagrees(self):
        planner = calendar(
            "JANUARY 2027", ["", "", "", "", "", "1"], ["", "", "", "", "", "Jan 2 - lunch [1k]"]
        )
        self.assertEqual([(p.cell, p.kind) for p in planner.problems], [("F4", "date_differs")])
        self.assertEqual(
            planner.events[0].day, d(J, 1)
        )  # where it sits wins; the problem says it may be wrong

    def test_a_price_it_cannot_read(self):
        planner = calendar(
            "JANUARY 2027", ["", "", "", "", "", "1"], ["", "", "", "", "", "Gift [2kk] [paid]"]
        )
        self.assertEqual([(p.kind, p.detail) for p in planner.problems], [("unread_price", "2kk")])
        self.assertEqual((planner.events[0].price, planner.events[0].words), (None, ("paid",)))

    def test_a_trip_day_on_the_wrong_weekday(self):
        trip = [["TRIP 2027"], ["Day", "What", "Est."], ["Thu, Feb 12", "Bus", "1,500"]]
        planner = read_planner({"Trip": trip})
        self.assertEqual([(p.cell, p.kind) for p in planner.problems], [("A3", "wrong_weekday")])

    def test_text_in_a_money_column(self):
        planner = read_planner({"Wish": [["Item", "Price", "Where"], ["Lamp", "ask Mia", "mall"]]})
        self.assertEqual([(p.cell, p.kind) for p in planner.problems], [("B2", "text_amount")])

    def test_a_tab_too_big_to_read(self):
        planner = read_planner({"Big": [["x"] * 100] * (MAX_CELLS // 100 + 1)})
        self.assertEqual(([p.kind for p in planner.problems], planner.rows), (["too_big"], []))


if __name__ == "__main__":
    unittest.main()
