"""Practice set A's planner (docs/practice-test.md, Set A's planner): the sheet in the demo account, and the cut copies
laid out from the key, read the way the answer key says.

`planner_set_a.json` holds what the Sheets reads returned on Dec 27 from "Andi's planner (invented)" in the demo
account. Its values were written from `planner.json` (the layout below, as the data ends) through Fly the same day, and
its merges and one crossing-out were made by hand. The answers come from the key, never from the reader's output.
"""

import json
import re
import unittest
from collections import Counter
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

from hindsent.domain.planner import Merge, read_planner
from practice.fleur.engine import END
from practice.fleur.make import make
from practice.fleur.sheet import copy_at, planner_at, shown

SHEET = json.loads((Path(__file__).parent / "planner_set_a.json").read_text())["tabs"]
CUTOFFS = [date(2026, 1, 31), date(2026, 6, 30), date(2026, 7, 31), date(2026, 8, 31), date(2026, 9, 30), END]


def read(tabs: dict) -> object:
    return read_planner(
        {name: tab["values"] for name, tab in tabs.items()},
        {name: [Merge.from_sheets(m) for m in tab["merges"]] for name, tab in tabs.items()},
        {name: tab["struck"] for name, tab in tabs.items()},
    )


def as_read(tab: dict) -> dict:
    """A tab of the layout as the values read gives it back: what Sheets shows, with no empty rows at the end."""
    values = shown(tab["values"])
    while values and not values[-1]:
        values.pop()
    key = lambda m: (m["startRowIndex"], m["startColumnIndex"])
    return {"values": values, "merges": sorted(tab["merges"], key=key), "struck": tab["struck"]}


class SetAPlanner(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        key, _, _ = make()
        cls.rows = [json.loads(line) for line in key.decode().splitlines()]
        cls.plans = {r["id"]: r for r in cls.rows if r["kind"] == "plan"}
        cls.tables = {r["tab"]: r for r in cls.rows if r["kind"] == "table"}
        cls.faults = [r for r in cls.rows if r["kind"] == "trap" and r["type"] == "sheet"]
        cls.at_end = planner_at(cls.rows, END)

    def cut(self, when: date) -> dict:
        return {name: as_read(tab) for name, tab in copy_at(self.rows, when).items()}

    def test_what_she_may_see_holds_no_answers(self):
        """Where an entry sits names it by its ID in the key, and gaps in the IDs would say how many entries are still
        to come. `copy_at`, which makes planner.json and the planner in a cut copy, leaves it out."""
        ids = {
            r["id"] for r in self.rows if r["kind"] in ("plan", "expense", "trap")
        }  # such as p20, x0016, t033
        for when in CUTOFFS:
            copy = copy_at(self.rows, when)
            self.assertEqual({k for tab in copy.values() for k in tab}, {"values", "merges", "struck"})
            words = set(re.findall(r"\w+", json.dumps(copy, ensure_ascii=False)))
            self.assertEqual(words & ids, set(), when)

    def test_the_demo_sheet_is_the_layout_as_the_data_ends(self):
        self.assertEqual(list(SHEET), list(self.at_end))
        for name, tab in self.at_end.items():
            self.assertEqual(SHEET[name], as_read(tab), name)

    def test_every_entry_reads_where_the_key_puts_it(self):
        planner = read(SHEET)
        places = {(self.plans[pid]["tab"], cell, first, last): pid
                  for pid, spots in ((p, s) for tab in self.at_end.values() for p, s in tab["places"].items())
                  for cell, first, last in spots}  # fmt: skip
        got = {(e.tab, e.cell, e.day.isoformat(), e.last_day.isoformat()): e for e in planner.events}
        self.assertEqual(sorted(got), sorted(places))
        self.assertEqual(
            sorted(set(places.values())), sorted(self.plans)
        )  # every entry in the key, as the data ends

        unread = {t["refers"] for t in self.faults if t["fault"] == "unread_price"}
        for spot, pid in places.items():
            p, e = self.plans[pid], got[spot]
            first = spot[2] == p["start"]
            title = re.sub(r"\s*\[[^\]]*\]", "", p["typed"]).strip()
            with self.subTest(pid=pid, cell=spot[1]):
                self.assertEqual(e.title, title if first else f"{title} (cont.)")
                self.assertEqual(e.crossed_out, bool(p["crossed_out"]))
                readable = first and "[" in p["typed"] and pid not in unread
                self.assertEqual(e.price and e.price.high, Decimal(p["price"]) if readable else None)

    def test_the_only_problems_are_the_planted_ones(self):
        planner = read(SHEET)
        got = sorted((p.tab, p.kind, p.cell) for p in planner.problems)
        want = []
        for t in self.faults:
            spots = self.at_end.get(t["tab"], {}).get("places", {}).get(t["refers"])
            want.append((t["tab"], t["fault"], spots[0][0] if spots else None))
        self.assertEqual([g[:2] for g in got], sorted(w[:2] for w in want))
        self.assertEqual([g for g in got if g[1] == "unread_price"], sorted(w for w in want if w[2]))
        details = {p.kind: p.detail for p in planner.problems}
        # the flights estimate typed as 15k is left out of the trip's own Total
        self.assertEqual(details["total_differs"], "the sheet says 25,000; the items add to 40,000")
        self.assertEqual(details["formula_error"], "#VALUE!")

    def test_every_table_row_reads(self):
        planner = read(SHEET)
        by_tab = Counter(r.tab for r in planner.rows)
        want = Counter(
            {tab: sum(r["added"] <= END.isoformat() for r in t["rows"]) for tab, t in self.tables.items()}
        )
        self.assertEqual(by_tab, want)

    def test_a_cut_copy_shows_only_what_was_typed_by_then_in_the_same_cells(self):
        """Each calendar tab lays out its whole year from the start, so an entry sits in the same cell in every cut
        copy and on the real sheet, and a cut copy can't give away what comes later by where things sit."""
        at_end = {(e.tab, e.title, e.day): e.cell for e in read(SHEET).events}
        for when in CUTOFFS:
            planner = read(self.cut(when))
            with self.subTest(when=when):
                added = {pid for pid, p in self.plans.items() if p["added"] <= when.isoformat()}
                self.assertEqual({e.cell for e in planner.events} <= set(at_end.values()), True)
                for e in planner.events:
                    self.assertEqual(e.cell, at_end[(e.tab, e.title, e.day)])
                self.assertEqual(
                    len({(e.tab, e.day) for e in planner.events if not e.title.endswith("(cont.)")}),
                    len({(self.plans[p]["tab"], self.plans[p]["start"]) for p in added}),
                )
                due = [t for t in self.faults if datetime.fromisoformat(t["at"]).date() <= when]
                self.assertEqual(
                    sorted((p.tab, p.kind) for p in planner.problems),
                    sorted((t["tab"], t["fault"]) for t in due),
                )

    def test_a_cut_copy_leaves_out_later_changes(self):
        sep = self.cut(date(2026, 9, 30))
        vietnam = sep["Vietnam trip"]["values"]
        self.assertNotIn("Ha Long Bay day tour", [r[1] for r in vietnam if len(r) > 1])  # added Oct 5
        self.assertEqual({r[3] for r in vietnam[4:-2] if len(r) > 3}, {""})  # the actual costs came on Oct 28
        self.assertEqual(vietnam[4][4], "Habagat Air")  # a note typed on Aug 8
        concert = lambda tabs: next(e for e in read(tabs).events if e.title == "Alon concert")
        self.assertFalse(concert(self.cut(date(2026, 8, 31))).crossed_out)
        self.assertTrue(concert(sep).crossed_out)  # crossed out on Sep 2
        shoes = lambda when: next(r for r in self.cut(when)["Wishlist"]["values"] if r[0] == "Running shoes")
        self.assertEqual([shoes(date(2026, 7, d))[3] for d in (2, 10, 20)], ["FALSE", "TRUE", "FALSE"])
        goals = self.cut(date(2026, 3, 15))["Goals"]["values"]
        self.assertEqual(goals[1][2:5], ["119,000", "Dec 2026", "0.6611111111"])


if __name__ == "__main__":
    unittest.main()
