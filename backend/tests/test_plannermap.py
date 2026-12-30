"""Her map of the planner (build plan, Phase 4, task 8, part 1; domain/plannermap.py): the demo planner and three other
layouts, one shaped like Pim's own, each mapped and read with its key's entries and days; a map naming a wrong cell,
month, year, column or order refused; new entries keeping the map and a moved month making it unsure. No network."""

import calendar
import copy
import json
import re
import unittest
from datetime import date
from pathlib import Path

from hindsent.domain import plannermap as pm
from hindsent.domain.planner import Merge, read_planner
from practice.fleur.planners import DANA_TAB, planners

SHAPE = json.loads((Path(__file__).parent / "planner_shape.json").read_text())["tabs"]
CAL = "2027 Calendar"


def shape():
    tabs = {name: t["values"] for name, t in SHAPE.items()}
    merges = {name: [Merge.from_sheets(m) for m in t.get("merges", [])] for name, t in SHAPE.items()}
    struck = {name: t.get("struck", []) for name, t in SHAPE.items()}
    return tabs, merges, struck


SHAPE_MAP = {
    "months": [
        {"tab": CAL, "heading": "A1", "month": 1, "year": 2027, "first": "F3", "week": list("ABCDEFG"),
         "numbers": "own_cells"},
        {"tab": CAL, "heading": "A22", "month": 2, "year": 2027, "first": "B24", "week": list("ABCDEFG"),
         "numbers": "own_cells"},
    ],
    "lists": [{"tab": "Baguio trip", "dates": "A", "order": "month_first", "entries": ["B"], "amount": "C",
               "first_row": 5, "year": 2027, "year_from": "A2"}],
}  # fmt: skip


def given(m: dict, seen) -> pm.Given:
    """A map in its fixed fields, each cell with what she was shown in it, as she hands it in."""
    by = {t.name: t for t in seen}

    def q(tab, cell):
        return {"cell": cell, "holds": by[tab].cells[cell]}

    months = [
        dict(
            x,
            heading=q(x["tab"], x["heading"]),
            first=q(x["tab"], x["first"]),
            **({"year_from": q(x["tab"], x["year_from"])} if x.get("year_from") else {}),
        )
        for x in m["months"]
    ]
    lists = [
        dict(x, **({"year_from": q(x["tab"], x["year_from"])} if x.get("year_from") else {}))
        for x in m["lists"]
    ]
    return pm.Given.model_validate({"months": months, "lists": lists})  # fmt: skip


def entries(p):
    return sorted((e.tab, e.day, e.title) for e in p.events)


def key_entries(key):
    """A key's entries as the reader gives their titles: brackets taken out, spaces closed up."""
    return sorted((t, d, " ".join(re.sub(r"\[[^\]]*\]", " ", x).split())) for t, d, x in key)


class Layouts(unittest.TestCase):
    def test_the_demo_planner_reads_as_spike_3s_reader_reads_it(self):
        tabs, merges, struck = shape()
        seen = pm.seen(list(tabs.items()))
        m = pm.check(given(SHAPE_MAP, seen), seen)
        p = pm.read(m, tabs, merges, struck, pm.layout(list(tabs.items())))
        old = read_planner(tabs, merges, struck)
        mine = [e for e in p.events if e.tab == CAL]
        self.assertEqual(len(old.events), 27)
        self.assertEqual(
            sorted(mine, key=repr), sorted(old.events, key=repr)
        )  # days, merges, prices, crossed out
        self.assertEqual(p.rows, old.rows)  # her goals read the tables as before
        self.assertEqual(
            {(x.tab, x.cell, x.kind) for x in p.problems}, {(x.tab, x.cell, x.kind) for x in old.problems}
        )
        trip = [(e.day, e.title, e.price.low) for e in p.events if e.tab == "Baguio trip"]
        self.assertEqual(trip[0], (date(2027, 2, 12), "Bus to Baguio", 1500))
        self.assertEqual([d for d, _, _ in trip], [date(2027, 2, d) for d in (12, 12, 12, 13, 13, 14)])
        self.assertEqual(
            sum(x for _, _, x in trip), 13_700
        )  # amounts from the list's column, typed as text or not

    def test_each_invented_layout_reads_as_its_key(self):
        for name, (tabs, key, m) in planners().items():
            with self.subTest(name):
                seen = pm.seen(list(tabs.items()))
                checked = pm.check(given(m, seen), seen)
                p = pm.read(checked, tabs, {}, {}, pm.layout(list(tabs.items())))
                self.assertEqual(entries(p), key_entries(key))
                self.assertEqual(pm.left_out(checked, seen), {"dana": 0, "eli": 0, "fe": 3}[name])

    def test_spike_3s_reader_finds_nothing_in_them(self):
        for name, (tabs, _, _) in planners().items():
            with self.subTest(name):
                self.assertEqual(read_planner(tabs, {}, {}).events, [])

    def test_pims_shape_has_days_of_the_months_around_it(self):
        tabs, _, m = planners()["dana"]
        rows = tabs[DANA_TAB]
        self.assertEqual(
            rows[1], ["29", "30", "1", "2", "3", "4", "5"]
        )  # Dec 2026's first week, no day names
        self.assertFalse(any(re.fullmatch(r"(?i)sun|mon|su", c) for r in rows for c in r))
        self.assertEqual(len(m["months"]), 13)

    def test_a_list_reads_dates_in_its_order_and_carries_a_date_down(self):
        tabs, _, m = planners()["fe"]
        seen = pm.seen(list(tabs.items()))
        p = pm.read(pm.check(given(m, seen), seen), tabs, {}, {}, pm.layout(list(tabs.items())))
        days = {e.title: e.day for e in p.events}
        self.assertEqual(days["Lunch with the barkada"], date(2027, 1, 2))  # 1/2 is Jan 2, month first
        self.assertEqual(days["Movie after"], date(2027, 1, 2))  # carried down
        self.assertEqual(days["Island hopping"], date(2027, 3, 16))  # 16/03, day first
        self.assertNotIn("Reunion", days)  # TBD is no date: said, never guessed
        self.assertIn(("Events", "A12", "unread_date"), {(x.tab, x.cell, x.kind) for x in p.problems})


def month_rows(year: int, month: int) -> list[list[str]]:
    """A month with its heading and a row of day numbers a week, Sunday first, the days around it left empty."""
    weeks = calendar.Calendar(calendar.SUNDAY).monthdatescalendar(year, month)
    return [[f"{calendar.month_name[month]} {year}"]] + [
        [str(d.day) if d.month == month else "" for d in week] for week in weeks
    ]


def dana():
    tabs, _, m = planners()["dana"]
    return tabs, m, pm.seen(list(tabs.items()))


class Refused(unittest.TestCase):
    def refused(self, m, seen, says):
        with self.assertRaises(pm.NotAMap) as e:
            pm.check(given(m, seen), seen)
        self.assertIn(says, str(e.exception))

    def test_a_heading_paired_with_another_months_days(self):
        tabs = {"2027": month_rows(2027, 2) + month_rows(2027, 3)}
        seen = pm.seen(list(tabs.items()))
        march_first = next(c for c, v in seen[0].cells.items() if v == "1" and pm.place(c)[0] > 5)
        m = {"months": [{"tab": "2027", "heading": "A1", "month": 2, "year": 2027, "first": march_first,
                         "week": list("ABCDEFG"), "numbers": "own_cells"}], "lists": []}  # fmt: skip
        self.refused(m, seen, "another month's heading sits between")
        _, dana_map, dana_seen = dana()
        far = copy.deepcopy(dana_map)
        far["months"][2]["first"] = far["months"][3]["first"]  # a 1st far under another heading
        self.refused(far, dana_seen, "isn't within 8 rows under its heading")

    def test_the_wrong_month_or_year(self):
        _, m, seen = dana()
        for field, value, says in (
            ("month", 3, "doesn't name that month"),
            ("year", 2028, "says another year"),
        ):
            bad = copy.deepcopy(m)
            bad["months"][1][field] = value
            with self.subTest(field):
                self.refused(bad, seen, says)

    def test_a_first_that_isnt_the_1st(self):
        _, m, seen = dana()
        bad = copy.deepcopy(m)
        r, c = pm.place(bad["months"][1]["first"])
        bad["months"][1]["first"] = pm.cell_name(r, c + 1)  # the 2nd
        self.refused(bad, seen, "day 1 isn't where the count puts it")

    def test_a_column_left_out_of_the_week(self):
        _, m, seen = dana()
        bad = copy.deepcopy(m)
        bad["months"][1]["week"] = list("ABCDEF")
        self.refused(bad, seen, "isn't where the count puts it")

    def test_a_february_read_on_into_march(self):
        """With its own heading and 1st, a month named as one with fewer days is refused: its days go on."""
        rows = [
            ["February 2027"],
            *[[str(d) for d in range(w, w + 7)] for w in (1, 8, 15, 22)],
            ["29", "30", "31"],
        ]
        tabs = {"2027": rows}  # March's days typed on under February's
        seen = pm.seen(list(tabs.items()))
        m = {"months": [{"tab": "2027", "heading": "A1", "month": 2, "year": 2027, "first": "A2",
                         "week": list("ABCDEFG"), "numbers": "own_cells"}], "lists": []}  # fmt: skip
        self.refused(m, seen, "the days go on after day 28")

    def test_a_quote_that_doesnt_match_or_a_cell_never_shown(self):
        _, m, seen = dana()
        g = given(m, seen)
        g.months[0].heading.holds = "December 2025"
        with self.assertRaises(pm.NotAMap):
            pm.check(g, seen)
        g = given(m, seen)
        g.months[0].first.cell = "Z900"
        with self.assertRaises(pm.NotAMap):
            pm.check(g, seen)

    def test_the_same_month_twice_or_months_sharing_cells(self):
        _, m, seen = dana()
        bad = copy.deepcopy(m)
        bad["months"].append(bad["months"][0])
        self.refused(bad, seen, "the same month")

    def test_a_year_nothing_says(self):
        rows = month_rows(2027, 3)
        rows[0] = ["MARCH"]
        tabs = {"Planner": rows}
        seen = pm.seen(list(tabs.items()))
        m = {"months": [{"tab": "Planner", "heading": "A1", "month": 3, "year": 2027, "first": "B2",
                         "week": list("ABCDEFG"), "numbers": "own_cells"}], "lists": []}  # fmt: skip
        self.refused(m, seen, "nothing you were shown says it")
        tabs = {"Planner 2027": rows}
        seen = pm.seen(list(tabs.items()))
        m["months"][0]["tab"] = "Planner 2027"
        self.assertIsNotNone(pm.check(given(m, seen), seen))  # the tab's name says it

    def test_a_year_from_an_entry_that_the_tabs_name_says_against(self):
        """A cell typed in the planner can't move a month to a year its tab's name doesn't say, nor its week."""
        rows = [["January"], ["Goals for 2028"]]
        for wk in calendar.Calendar(firstweekday=6).monthdayscalendar(2026, 1):  # Sunday first
            rows += [[str(d) if d else "" for d in wk], [""] * 7]
        first = next(
            f"{chr(65 + c)}{r + 1}" for r, row in enumerate(rows) for c, v in enumerate(row) if v == "1"
        )
        m = {"months": [{"tab": "Planner 2026", "heading": "A1", "month": 1, "year": 2028, "year_from": "A2",
                         "first": first, "week": list("ABCDEFG"), "numbers": "own_cells"}], "lists": []}  # fmt: skip
        seen = pm.seen([("Planner 2026", rows)])
        self.refused(m, seen, "the tab's name says another year")
        m["months"][0]["tab"] = "Planner"
        seen = pm.seen(
            [("Planner", rows)]
        )  # no year in the name: 2028's 1st is a Saturday, not this grid's Thursday
        self.refused(m, seen, "a week from Sunday or Monday")
        m["months"][0].update(tab="Planner 2026", year=2026)
        m["months"][0].pop("year_from")
        seen = pm.seen([("Planner 2026", rows)])
        self.assertIsNotNone(pm.check(given(m, seen), seen))

    def test_a_week_that_starts_on_another_day_than_its_tabs_other_months(self):
        """Seven columns: each month's 1st falls where one week's start says, so a year can't be wrong in one month."""
        _, m, seen = dana()
        bad = copy.deepcopy(m)
        x = bad["months"][1]  # Jan 2027 starts on a Friday
        x["week"] = x["week"][1:] + x["week"][:1]  # read as if Monday came first
        with self.assertRaises(pm.NotAMap):
            pm.check(given(bad, seen), seen)

    def test_a_list_in_the_wrong_order(self):
        tabs, _, m = planners()["fe"]
        seen = pm.seen(list(tabs.items()))
        bad = copy.deepcopy(m)
        bad["lists"][1]["order"] = "month_first"  # 15/03/2027
        self.refused(bad, seen, "reads only in another order")

    def test_a_list_with_no_year_needs_one_she_can_point_at(self):
        tabs = {"Events": [["When", "What"], ["Jan 5", "Dentist"], ["Jan 9", "Gym"]]}
        seen = pm.seen(list(tabs.items()))
        m = {"months": [], "lists": [{"tab": "Events", "dates": "A", "order": "month_first", "entries": ["B"],
                                      "first_row": 2}]}  # fmt: skip
        self.refused(m, seen, "dates with no year need one")
        m["lists"][0]["year"] = 2027
        self.refused(m, seen, "nothing you were shown says it")

    def test_nothing_to_map_is_no_map(self):
        _, _, seen = dana()
        self.assertIsNone(pm.check(pm.Given(months=[], lists=[]), seen))

    def test_a_held_back_cell_cant_be_named(self):
        tabs, m, seen = dana()
        tabs = copy.deepcopy(tabs)
        tabs[DANA_TAB][0] = ["December 2026 pin 4321"]
        seen = pm.seen(list(tabs.items()))
        self.assertEqual(seen[0].cells["A1"], pm.HELD)
        g = given(m, pm.seen(list(planners()["dana"][0].items())))
        with self.assertRaises(pm.NotAMap):
            pm.check(g, seen)


class Reading(unittest.TestCase):
    def test_a_calendar_that_runs_on_with_a_heading_where_the_month_changes(self):
        """A week shared by two months: July's last days in August's first week, under August's heading, as in a
        calendar that runs on (Pim's planner, Dec 28). Each day's cells are its own month's, and nothing is read twice."""
        rows = [[""] * 8]

        def block(year, month, weeks):
            rows.append(["", f"{calendar.month_name[month]} {year}"] + [""] * 6)
            for wk in weeks:
                rows.append([""] + [str(d.day) for d in wk])
                rows.extend([[""] * 8 for _ in range(4)])

        cal = calendar.Calendar(firstweekday=6)  # Sunday first
        july, august = cal.monthdatescalendar(2026, 7), cal.monthdatescalendar(2026, 8)
        block(2026, 7, july[:-1])  # July's last week is August's first
        block(2026, 8, august)
        r = next(i for i, row in enumerate(rows) if row[1:3] == ["26", "27"])
        rows[r + 1][2] = "Rent [100]"  # Mon, July 27, in August's first week
        rows[r + 1][7] = "Trip"  # Sat, August 1
        tabs = {"Calendar": rows}
        seen = pm.seen(list(tabs.items()))
        heads = [f"B{i + 1}" for i, row in enumerate(rows) if row[1].endswith(" 2026")]
        firsts = [next(f"{chr(66 + c)}{i + 1}" for i in range(int(h[1:]), len(rows)) for c in range(7)
                       if rows[i][1 + c] == "1") for h in heads]  # fmt: skip
        m = {"months": [{"tab": "Calendar", "heading": h, "month": mo, "year": 2026, "first": f,
                         "week": list("BCDEFGH"), "numbers": "own_cells"}
                        for h, mo, f in zip(heads, (7, 8), firsts, strict=True)], "lists": []}  # fmt: skip
        checked = pm.check(given(m, seen), seen)
        self.assertEqual(len(checked.months), 2)
        p = pm.read(checked, tabs, {}, {}, pm.layout(list(tabs.items())))
        self.assertEqual(
            entries(p), [("Calendar", date(2026, 7, 27), "Rent"), ("Calendar", date(2026, 8, 1), "Trip")]
        )
        bad = copy.deepcopy(m)
        bad["months"][1]["first"] = bad["months"][0]["first"]  # August's heading paired with July's 1st
        with self.assertRaises(pm.NotAMap):
            pm.check(given(bad, seen), seen)

    def setUp(self):
        self.tabs, m, seen = dana()
        self.map = pm.check(given(m, seen), seen)
        self.layout = pm.layout(list(self.tabs.items()))

    def read(self, tabs):
        return pm.read(self.map, tabs, {}, {}, self.layout)

    def test_new_entries_keep_the_map(self):
        tabs = copy.deepcopy(self.tabs)
        rows = tabs[DANA_TAB]
        r = (
            next(i for i, row in enumerate(rows) if row[:1] == ["January 2027"]) + 2
        )  # the row under Jan's first week
        rows[r] = rows[r] + [""] * (7 - len(rows[r]))
        rows[r][6] = "Movie night [500]"  # Saturday, Jan 2
        self.assertEqual(pm.layout(list(tabs.items())), self.layout)
        p = self.read(tabs)
        self.assertEqual([x.kind for x in p.problems if x.kind == "layout_changed"], [])
        self.assertIn((DANA_TAB, date(2027, 1, 2), "Movie night"), entries(p))

    def test_a_moved_month_or_an_added_tab_makes_it_unsure(self):
        tabs = copy.deepcopy(self.tabs)
        tabs[DANA_TAB].insert(0, ["My plans"])  # every month a row down
        p = self.read(tabs)
        kinds = [x.kind for x in p.problems]
        self.assertIn("layout_changed", kinds)
        self.assertEqual(p.events, [])  # no month is read where it no longer is
        tabs = copy.deepcopy(self.tabs) | {"Japan trip": [["Flights", "30k"]]}
        self.assertNotEqual(pm.layout(list(tabs.items())), self.layout)
        self.assertIn("layout_changed", [x.kind for x in self.read(tabs).problems])

    def test_a_tab_gone(self):
        p = self.read({"Notes": self.tabs["Notes"]})
        self.assertIn("tab_gone", [x.kind for x in p.problems])

    def test_the_map_keeps_places_never_text(self):
        body = self.map.as_json()
        self.assertNotIn("Rent", body)
        self.assertNotIn("January", body)
        self.assertEqual(pm.Map.from_json(body), self.map)
        self.assertEqual(len(pm.fingerprint(self.map, self.layout)), 64)


class Dates(unittest.TestCase):
    def test_dates_as_lists_write_them(self):
        cases = [
            ("1/5/2027", "month_first", None, date(2027, 1, 5)),
            ("1/5/2027", "day_first", None, date(2027, 5, 1)),
            ("05.01.27", "day_first", None, date(2027, 1, 5)),
            ("2027-01-05", "day_first", None, date(2027, 1, 5)),
            ("27/1/5", "year_first", None, date(2027, 1, 5)),
            ("Jan 5", "month_first", 2027, date(2027, 1, 5)),
            ("January 5, 2027", "day_first", None, date(2027, 1, 5)),
            ("5 Jan 2027", "month_first", None, date(2027, 1, 5)),
            ("5-Jan", "month_first", 2027, date(2027, 1, 5)),
            ("Fri, Feb 12", "month_first", 2027, date(2027, 2, 12)),
            ("Thu, Feb 12", "month_first", 2027, None),  # the wrong weekday
            ("Jan 5", "month_first", None, None),  # no year
            ("13/5/2027", "month_first", None, None),
            ("TBD", "month_first", 2027, None),
        ]
        for text, order, year, want in cases:
            with self.subTest(text, order=order):
                self.assertEqual(pm.read_date(text, order, year), want)


if __name__ == "__main__":
    unittest.main()
