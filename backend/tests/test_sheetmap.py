"""Her map of the owner's sheet (build plan, Phase 4, task 7). Done when: Andi's sheet and two other invented layouts,
one of them messy, are each mapped and read with the same lines and amounts as their answer keys, and a map that names
a wrong cell is refused. Here plain code's part, on the key's own maps; her maps from the live run are in
test_sheetmap_live.py. No network."""

import json
import unittest
from decimal import Decimal
from pathlib import Path

from hindsent.core.settings import ModelSettings
from hindsent.domain import proposal, sheetmap, standing
from hindsent.domain.budget import read_plan
from hindsent.domain.sheetmap import HELD, Given, GivenLine, Map, NotAMap, Quote
from hindsent.services import rehearsal
from practice.fleur import layouts
from practice.fleur.make import make

from .fake_claude import FakeClaude, answer, calls

FIXTURE = json.loads((Path(__file__).parent / "budget_set_a.json").read_text())


def sheets():
    """Each layout: its tabs as (shown, typed), its key and the key's map."""
    rows = [json.loads(line) for line in make()[0].decode().splitlines()]
    andi = layouts.andi_key(rows)
    return {
        "andi": (layouts.andi(rows, FIXTURE), andi, layouts.andi_map(andi)),
        "bea": (layouts.bea(), layouts.BEA, layouts.BEA_MAP),
        "cris": (layouts.cris(), layouts.CRIS, layouts.CRIS_MAP),
    }


def seen(tabs):
    return sheetmap.seen([(n, s, t) for n, (s, t) in tabs.items()])


def given(m: Map, tabs) -> Given:
    """A map handed in as she would hand it in: each cell with what she was shown in it."""
    return quoted(m, seen(tabs))


def quoted(m: Map, seen_tabs) -> Given:
    cells = next(
        (t for t in seen_tabs if t.name == m.tab), sheetmap.SeenTab(m.tab, {}, frozenset(), False)
    ).cells

    def q(cell):
        return Quote(cell=cell, holds=cells.get(cell, ""))

    return Given(tab=m.tab, pay=[q(c) for c in m.pay],
                 lines=[GivenLine(name=q(x.name), monthly=[q(c) for c in x.monthly], tag=x.tag,
                                  tag_from=None if x.tag_from is None else q(x.tag_from)) for x in m.lines])  # fmt: skip


def as_key(plan):
    return plan.pay, tuple((x.name, x.monthly, x.tag) for x in plan.lines)


class KeysMaps(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.sheets = sheets()

    def test_each_layout_read_by_its_map_gives_its_key(self):
        for name, (tabs, key, m) in self.sheets.items():
            shown, typed = tabs[m.tab]
            plan = sheetmap.read(m, shown, typed, sheetmap.layout(m, typed))
            self.assertEqual(plan.problems, [], name)
            self.assertEqual(as_key(plan), (key.pay, key.lines), name)
            self.assertEqual(plan.tab, m.tab)

    def test_the_keys_maps_pass_the_check(self):
        for name, (tabs, _, m) in self.sheets.items():
            self.assertEqual(sheetmap.check(given(m, tabs), seen(tabs)), m, name)

    def test_andi_by_her_map_is_andi_by_the_old_layout(self):
        tabs, _, m = self.sheets["andi"]
        shown, typed = tabs[m.tab]
        by_map = sheetmap.read(m, shown, typed, sheetmap.layout(m, typed))
        by_layout = read_plan(shown)
        self.assertEqual((by_map.pay, by_map.lines), (by_layout.pay, by_layout.lines))
        self.assertEqual([x.cell for x in by_map.lines], [x.cell for x in by_layout.lines])

    def test_a_month_split_by_the_15th_and_the_30th_adds_up(self):
        tabs, _, m = self.sheets["bea"]
        shown, typed = tabs[m.tab]
        plan = sheetmap.read(m, shown, typed, sheetmap.layout(m, typed))
        groceries = next(x for x in plan.lines if x.name == "Groceries")
        self.assertEqual(
            (groceries.monthly, groceries.cell), (Decimal(6000), "")
        )  # two cells, so no one cell
        self.assertEqual(next(x for x in plan.lines if x.name == "Rent").cell, "C8")

    def test_what_she_left_out_between_the_lines(self):
        for name, cells in (("bea", ["B14", "C14", "B20", "C20"]), ("cris", ["B11", "F11"]), ("andi", [])):
            tabs, _, m = self.sheets[name]
            self.assertEqual(sheetmap.left_out(m, tabs[m.tab][0]), cells, name)


class WhatSheSees(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.sheets = sheets()

    def test_her_tab_is_left_out(self):
        tabs, _, _ = self.sheets["andi"]
        self.assertIn("Fleur", tabs)
        self.assertEqual([t.name for t in seen(tabs)], ["Budget", "Recurring Allocations", "Spent by month"])

    def test_an_account_number_and_a_password_are_held_back(self):
        tabs, _, _ = self.sheets["cris"]
        money = seen(tabs)[0]
        self.assertEqual((money.cells["A19"], money.cells["A20"]), (HELD, HELD))
        text = sheetmap.to_json(seen(tabs))
        self.assertNotIn("1234567890", text)
        self.assertNotIn("hunter2", text)
        for typed in (
            "my PIN: 4321",
            "Password",
            "card 4111 1111 1111 1111",
            "acct 0012-3456-789",
            "cvv 123",
            "PIN 4821",
            "pin - 4321",
            "Gmail pw hunter2",
            "Login: pim / hunter2",
            "Card: 4111.1111.1111.1111",
            "1,234,567,890",
            "123,456,789.50",
            "0917 123 4567",
        ):
            self.assertTrue(sheetmap.secret(typed), typed)
        for fine in (
            "₱38,000",
            "2,000.00",
            "1,000,000.00",
            "₱9,999,999.99",
            "0.6660967742",
            "mp2",
            "japan trip 2027",
            "2027-01-02",
            "passport fee",
            "bus pass",
            "spin class",
            "Pinoy food",
            "user fees",
        ):
            self.assertFalse(sheetmap.secret(fine), fine)

    def test_what_a_label_names_beside_or_under_it_is_held_back(self):
        shown = [
            ["Netflix password", "hunter2", "Rent", "9500"],
            ["BDO PIN", "4821", "", ""],
            ["", "", "", ""],
            ["Gmail", "", "OTP", ""],
            ["", "", "582913", "1500"],
        ]
        (tab,) = sheetmap.seen([("Notes", shown, shown)])
        self.assertEqual(
            tab.cells,
            {"A1": HELD, "B1": HELD, "C1": "Rent", "D1": "9500", "A2": HELD, "B2": HELD, "A4": "Gmail", "C4": HELD,
             "C5": HELD, "D5": "1500"},
        )  # fmt: skip
        text = sheetmap.to_json((tab,))
        for kept_out in ("hunter2", "4821", "582913"):
            self.assertNotIn(kept_out, text)

    def test_a_cell_worked_out_from_other_cells_is_marked(self):
        for typed in ("=B4+C4", "=SUM(B8:B13)", "='Recurring Allocations'!B3", "=Fleur!$F:$F", "=C2-B3",
                      '=SUMIF(D$3:D$18,"Need",B$3:B$18)', "=$B$4"):  # fmt: skip
            self.assertTrue(sheetmap.worked_out(typed), typed)
        for typed in ("=2500*2", "=1200/2", "2500", "", 9500, '="B4"', "=ROUND(1234.5,0)"):
            self.assertFalse(sheetmap.worked_out(typed), typed)
        bea = seen(self.sheets["bea"][0])[0]
        self.assertIn("D8", bea.worked_out)
        self.assertNotIn("C8", bea.worked_out)
        cris = seen(self.sheets["cris"][0])[0]
        self.assertEqual(sorted(cris.worked_out), ["B11", "F11"])  # =2500*2 is typed, not worked out

    def test_the_task_file_round_trips(self):
        for tabs, _, _ in self.sheets.values():
            text = sheetmap.to_json(seen(tabs))
            self.assertEqual(sheetmap.from_json(text), seen(tabs))

    def test_a_long_sheet_is_cut_and_says_so(self):
        big = {"Log": ([[f"item {n}", str(n)] for n in range(5000)], [[f"item {n}", n] for n in range(5000)]),
               "Plan": ([["Rent", "1,000"]], [["Rent", 1000]])}  # fmt: skip
        log, _ = seen(big)
        self.assertTrue(log.cut)
        self.assertEqual(len(log.cells), sheetmap.ROWS_SHOWN * 2)
        wide = {"Wide": ([["x"] * 30], [["x"] * 30])}
        (w,) = seen(wide)
        self.assertTrue(w.cut)
        self.assertEqual(len(w.cells), sheetmap.COLS_SHOWN)
        many = {
            "A": ([["x"] * 26 for _ in range(400)], [["x"] * 26 for _ in range(400)]),
            "Plan": plan_tabs(),
        }
        a, p = seen(many)
        self.assertEqual(len(a.cells) + len(p.cells), sheetmap.CELLS_SHOWN)
        self.assertTrue(p.cut)
        self.assertEqual(sheetmap.CELL_TEXT, 80)
        (long,) = seen({"T": ([["y" * 200]], [["y" * 200]])})
        self.assertEqual(len(long.cells["A1"]), 80)


def plan_tabs():
    return [["Rent", "1,000"]], [["Rent", 1000]]


class WrongCells(unittest.TestCase):
    """Every way a map can name a wrong cell is refused, and the refusal names fields and cells, never the sheet's
    text."""

    @classmethod
    def setUpClass(cls):
        cls.sheets = sheets()

    def refused(self, layout, change) -> str:
        tabs, _, m = self.sheets[layout]
        g = given(m, tabs)
        change(g)
        with self.assertRaises(NotAMap) as caught:
            sheetmap.check(g, seen(tabs))
        message = str(caught.exception)
        for t in seen(tabs):
            for text in t.cells.values():
                if len(text) > 3 and text != HELD:
                    self.assertNotIn(text, message)
        return message

    def test_a_cell_that_holds_something_else(self):
        def swap(g):
            g.lines[0].name.cell = "A4"  # Water's cell, with Rent's name

        self.assertIn("doesn't hold what the map says", self.refused("andi", swap))

        def wrong_amount(g):
            g.lines[2].monthly[0].holds = "2,000"

        self.assertIn("doesn't hold", self.refused("andi", wrong_amount))

    def test_a_cell_she_wasnt_shown_or_that_is_empty(self):
        def empty(g):
            g.lines[0].monthly[0] = Quote(cell="B8", holds="")  # Bea's rent has no 15th part

        self.assertIn("isn't a cell you were shown", self.refused("bea", empty))

        def beyond(g):
            g.lines[0].monthly[0] = Quote(cell="AA3", holds="18,000")

        self.assertIn("isn't a cell you were shown", self.refused("andi", beyond))

    def test_a_held_back_cell(self):
        def held(g):
            g.lines[0].name = Quote(cell="A19", holds=HELD)

        self.assertIn("held back", self.refused("cris", held))

    def test_a_total_or_a_copy(self):
        def monthly_column(g):
            g.lines[0].monthly = [Quote(cell="D8", holds="12,000.00")]  # =B8+C8

        self.assertIn("worked out from other cells", self.refused("bea", monthly_column))

        def a_total(g):
            g.lines[0].monthly = [Quote(cell="B11", holds="18748")]

        self.assertIn("worked out", self.refused("cris", a_total))

    def test_an_amount_that_isnt_one(self):
        def tbd(g):
            g.lines.append(
                GivenLine(name=Quote(cell="E8", holds="concerts??"), monthly=[Quote(cell="F8", holds="TBD")])
            )

        self.assertIn("isn't one plain amount", self.refused("cris", tbd))

        def a_name(g):
            g.pay = [Quote(cell="A2", holds="sahod")]

        self.assertIn("isn't one plain amount", self.refused("cris", a_name))

    def test_a_name_that_isnt_one(self):
        def amount_as_name(g):
            g.lines[0].name = Quote(cell="B2", holds="62,000")

        self.assertIn("holds no name", self.refused("andi", amount_as_name))

    def test_a_cell_named_twice(self):
        def twice(g):
            g.lines[1].monthly = [g.lines[0].monthly[0]]

        self.assertIn("already named", self.refused("andi", twice))

        def pay_is_a_line(g):
            g.pay.append(g.lines[0].monthly[0])

        self.assertIn("already named", self.refused("andi", pay_is_a_line))

        def same_part(g):
            g.lines[4].monthly = [g.lines[4].monthly[0], g.lines[4].monthly[0]]

        self.assertIn("named twice", self.refused("bea", same_part))

        def tag_from_an_amount(g):
            g.lines[0].tag_from = Quote(cell="B3", holds="18,000")

        self.assertIn("tag_from", self.refused("andi", tag_from_an_amount))

    def test_two_lines_with_one_name(self):
        tabs, _, m = self.sheets["andi"]
        g = given(m, tabs)
        g.lines.append(GivenLine(name=g.lines[0].name, monthly=[Quote(cell="B2", holds="62,000")]))
        g.pay = []
        with self.assertRaises(NotAMap) as caught:
            sheetmap.check(g, seen(tabs))
        self.assertIn("same name", str(caught.exception))

    def test_a_tab_she_wasnt_shown_or_hers(self):
        def other(g):
            g.tab = "Fleur"

        self.assertIn("no tab you were shown", self.refused("andi", other))

        def old(g):
            g.tab = "2025 (old)"  # a real tab, but these cells aren't in it

        self.assertIn("pay 1: B2 doesn't hold what the map says", self.refused("cris", old))

    def test_no_tab_means_no_plan(self):
        tabs, _, _ = self.sheets["bea"]
        self.assertIsNone(sheetmap.check(Given(tab=None, pay=[], lines=[]), seen(tabs)))
        with self.assertRaises(NotAMap):
            sheetmap.check(Given(tab="2027 Budget", pay=[], lines=[]), seen(tabs))
        with self.assertRaises(ValueError):  # a tag needs the cell that says it
            GivenLine(
                name=Quote(cell="A8", holds="Rent"), monthly=[Quote(cell="C8", holds="12,000.00")], tag="need"
            )


class Layout(unittest.TestCase):
    """An amount the owner changes keeps the map; anything else typed in the tab makes it unsure."""

    def setUp(self):
        tabs, self.key, self.m = sheets()["bea"]
        self.shown, self.typed = (json.loads(json.dumps(x)) for x in tabs[self.m.tab])
        self.layout = sheetmap.layout(self.m, self.typed)

    def read(self):
        return sheetmap.read(self.m, self.shown, self.typed, self.layout)

    def test_an_amount_changed_is_read(self):
        self.typed[7][2], self.shown[7][2] = 13000, "13,000.00"  # Rent, C8
        plan = self.read()
        self.assertEqual(plan.problems, [])
        self.assertEqual(plan.lines[0].monthly, Decimal(13000))

    def test_a_row_put_in_makes_it_unsure(self):
        self.typed.insert(8, ["Insurance", 500, 500, "=B9+C9"])
        self.shown.insert(8, ["Insurance", "500.00", "500.00", "1,000.00"])
        self.assertEqual([p.kind for p in self.read().problems][:1], ["layout_changed"])

    def test_a_line_renamed_or_a_note_typed_makes_it_unsure(self):
        for r, c, text in ((7, 0, "Rent (new place)"), (26, 4, "save more!")):
            typed = json.loads(json.dumps(self.typed))
            while len(typed[r]) <= c:
                typed[r].append("")
            typed[r][c] = text
            plan = sheetmap.read(self.m, self.shown, typed, self.layout)
            self.assertIn("layout_changed", [p.kind for p in plan.problems])

    def test_a_cell_that_no_longer_reads(self):
        self.typed[7][2], self.shown[7][2] = "TBD", "TBD"
        plan = self.read()
        self.assertEqual([(p.kind, p.cell) for p in plan.problems], [("unread_amount", "C8")])
        self.assertNotIn("Rent", [x.name for x in plan.lines])

    def test_a_row_ending_early_changes_nothing(self):
        typed = [list(row) + [""] for row in self.typed]
        self.assertEqual(sheetmap.layout(self.m, typed), self.layout)

    def test_a_stored_map_holds_places_only(self):
        text = self.m.as_json()
        self.assertEqual(Map.from_json(text), self.m)
        for name, _, _ in self.key.lines:
            self.assertNotIn(name, text)
        with self.assertRaises(ValueError):
            Map.from_json(text.replace('"A8"', '"Rent"'))

    def test_the_fingerprint_covers_the_map_and_the_layout(self):
        one = sheetmap.fingerprint(self.m, self.layout)
        self.assertNotEqual(one, sheetmap.fingerprint(self.m, "0" * 64))
        other = Map(self.m.tab, self.m.pay[:1], self.m.lines)
        self.assertNotEqual(one, sheetmap.fingerprint(other, self.layout))


class Proposals(unittest.TestCase):
    """A change to the plan is proposed on the mapped tab's own cells, and checked again the same way."""

    def setUp(self):
        tabs, _, self.m = sheets()["cris"]
        self.shown, self.typed = tabs[self.m.tab]
        layout = sheetmap.layout(self.m, self.typed)
        self.plan_of = lambda values: sheetmap.read(self.m, values, self.typed, layout)

    def test_a_line_in_one_cell(self):
        p = proposal.budget_change(self.shown, [("gym", "2000")], "over:2026-11", "p_1", "2026-12-27T07:00",
                                   self.plan_of)  # fmt: skip
        (item,) = p.items
        self.assertEqual((item.sheet, item.range, item.line, item.before, item.after), ("money stuff 💸", "F7", "gym",
                                                                                         "1.5k", "2000"))  # fmt: skip
        w = standing.waiting(p, self.shown, self.plan_of)
        self.assertEqual(w.changes, (("gym", Decimal(1500), Decimal(2000)),))
        total = sum(x[1] for x in layouts.CRIS.lines)
        self.assertEqual(w.lines_after, total + 500)
        with self.assertRaises(proposal.NotAProposal):  # by the old layout it isn't a cell of the plan
            proposal.check(p, self.shown)

    def test_a_line_over_two_cells_is_refused(self):
        tabs, _, m = sheets()["bea"]
        shown, typed = tabs[m.tab]
        layout = sheetmap.layout(m, typed)
        with self.assertRaises(proposal.NotAProposal) as caught:
            proposal.budget_change(shown, [("Groceries", "7000")], "over:2026-11", "p_1", "2026-12-27T07:00",
                                   lambda v: sheetmap.read(m, v, typed, layout))  # fmt: skip
        self.assertIn("more than one cell", str(caught.exception))


class HerTask(unittest.TestCase):
    """Her task on the rehearsal: the sheet goes in the first message as data, never in the instruction; a map that
    names a wrong cell goes back to her with what was wrong, and she can try again."""

    SETTINGS = ModelSettings(connector="test", dollars_max=1.0, steps_max=3)

    def setUp(self):
        self.tabs, _, self.m = sheets()["cris"]
        self.seen = seen(self.tabs)

    def run_with(self, *answers):
        self.fake = FakeClaude(*answers)
        return rehearsal.map_sheet(self.fake.client, self.SETTINGS, self.seen)

    def test_she_hands_in_a_map(self):
        good = given(self.m, self.tabs).model_dump()
        got, _ = self.run_with(answer(calls("hand_in", good)))
        self.assertEqual(sheetmap.check(got, self.seen), self.m)
        request = self.fake.requests[0]
        self.assertNotIn("rent - share", json.dumps(request["system"]))
        opening = json.loads(request["messages"][0]["content"])
        self.assertEqual([t["name"] for t in opening["tabs"]], ["money stuff 💸", "2025 (old)"])
        self.assertEqual(opening["tabs"][0]["cells"]["A19"], HELD)
        self.assertNotIn("hunter2", json.dumps(request))
        self.assertNotIn("1234567890", json.dumps(request))
        self.assertEqual([t["name"] for t in request["tools"]], ["hand_in"])

    def test_a_wrong_cell_goes_back_to_her(self):
        bad = given(self.m, self.tabs)
        bad.lines[0].monthly = [Quote(cell="B11", holds="18748")]
        good = given(self.m, self.tabs).model_dump()
        got, used = self.run_with(
            answer(calls("hand_in", bad.model_dump())), answer(calls("hand_in", good, "t2"))
        )
        self.assertEqual((sheetmap.check(got, self.seen), used.steps), (self.m, 2))
        result = self.fake.requests[1]["messages"][2]["content"][0]
        self.assertTrue(result["is_error"])
        self.assertIn("B11 is worked out from other cells", json.dumps(result))


if __name__ == "__main__":
    unittest.main()
