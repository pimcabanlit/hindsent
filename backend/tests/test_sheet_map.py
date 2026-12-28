"""Her map of the owner's sheet on the main Sprite (build plan, Phase 4, task 7): which plan the run reads, when she
maps, what is kept, and the owner's yes. Against a fake Sheets shaped like the real one, holding the invented layouts,
and a stand-in for her task on the fork. No network."""

import json
import shutil
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy import select

from hindsent.domain import sheetmap
from hindsent.infrastructure.db.engine import open_db
from hindsent.infrastructure.db.owner.migrate import owner_db, upgrade_owner
from hindsent.infrastructure.db.owner.repository import Diary, NotConfirmed, SheetMaps
from hindsent.infrastructure.db.owner.tables import SheetMapRow
from hindsent.infrastructure.mail import SheetReader, SheetSettings
from hindsent.infrastructure.sprites import NotForked, SpriteError
from hindsent.services import sheet_map
from hindsent.services.sheet_map import MapFault, MapReading
from practice.fleur import layouts

from .fake_gmail import failed
from .fake_sheets import BUDGET, HEADING, FakeSheets
from .test_sheetmap import quoted, sheets

NOW = datetime(2026, 12, 27, 23, tzinfo=UTC)  # Dec 28, 7:00 Manila


def load(fake: FakeSheets, tabs) -> None:
    """A layout into the fake: each tab as typed, what Sheets shows where it differs, and her tab after them."""
    fake.tabs = {name: json.loads(json.dumps(typed)) for name, (_, typed) in tabs.items() if name != "Fleur"}
    fake.tabs["Fleur"] = [list(HEADING)]
    fake.shows = {}
    for name, (shown, typed) in tabs.items():
        for r, row in enumerate(shown):
            for c, text in enumerate(row):
                raw = typed[r][c] if r < len(typed) and c < len(typed[r]) else ""
                if text != str(raw):
                    fake.shows[(name, r + 1, c)] = text


class Her:
    """Hands in the key's map of the sheet she is shown, as she would: each cell with what she saw in it."""

    def __init__(self, m, tabs):
        self.m, self.tabs, self.calls, self.fault, self.change = m, tabs, [], None, None

    def __call__(self, seen_tabs) -> MapReading:
        self.calls.append(seen_tabs)
        if self.fault:
            raise self.fault
        g = quoted(self.m, seen_tabs)
        if self.change:
            self.change(g)
        return MapReading(g, 12_000, 900, 75_000)


class Case(unittest.TestCase):
    def setUp(self):
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder)
        path = owner_db(Path(folder))
        upgrade_owner(path)
        self.engine = open_db(path)
        self.addCleanup(self.engine.dispose)
        self.fake = FakeSheets()
        self.tabs, self.key, self.m = sheets()["bea"]
        load(self.fake, self.tabs)
        settings = SheetSettings(_env_file=None, connector="custom_api/x", account_id="ca_s", user_id="u",
                                 budget_id=BUDGET)  # fmt: skip
        self.sheets = SheetReader(settings, self.fake.send, self.fake.slept.append)
        self.her = Her(self.m, self.tabs)
        self.maps = SheetMaps(self.engine)

    def step(self, at=NOW, room=True):
        run = sheet_map.plan(self.engine, self.sheets)
        return run, sheet_map.step(
            self.engine, self.sheets, self.her, run, at, "j_test", "automation", room, 2.0
        )

    def confirm(self, at=NOW):
        waiting = self.maps.waiting()
        return sheet_map.confirm(self.engine, self.sheets, waiting.id, waiting.fingerprint, at)

    def plan_key(self, plan):
        return plan.pay, tuple((x.name, x.monthly, x.tag) for x in plan.lines)


class WhichPlan(Case):
    def test_with_no_map_and_no_old_layout_there_is_no_plan(self):
        run = sheet_map.plan(self.engine, self.sheets)
        self.assertEqual(
            (run.by, run.plan.lines, [p.kind for p in run.plan.problems]), ("none", [], ["no_map"])
        )
        self.assertFalse(sheet_map.sure(run))

    def test_with_no_map_the_old_layout_is_read(self):
        tabs, key, _ = sheets()["andi"]
        load(self.fake, tabs)
        run = sheet_map.plan(self.engine, self.sheets)
        self.assertEqual((run.by, self.plan_key(run.plan)), ("layout", (key.pay, key.lines)))
        self.assertFalse(sheet_map.sure(run))  # read, but not by a map the owner confirmed: she maps it

    def test_by_the_confirmed_map(self):
        self.step()
        self.confirm()
        run = sheet_map.plan(self.engine, self.sheets)
        self.assertEqual((run.by, run.plan.problems), ("map", []))
        self.assertEqual(self.plan_key(run.plan), (self.key.pay, self.key.lines))
        self.assertTrue(sheet_map.sure(run))
        self.assertEqual(
            [a for a, _ in self.fake.asked[-3:]],
            ["GOOGLESHEETS_GET_SHEET_NAMES", "GOOGLESHEETS_BATCH_GET", "GOOGLESHEETS_BATCH_GET"],
        )  # the tabs, and the mapped tab as shown and as typed

    def test_a_tab_gone_or_renamed_makes_it_unsure(self):
        self.step()
        self.confirm()
        self.fake.tabs["Budget 2027"] = self.fake.tabs.pop("2027 Budget")
        run = sheet_map.plan(self.engine, self.sheets)
        self.assertEqual(([p.kind for p in run.plan.problems], run.plan.lines), (["tab_gone"], []))
        self.assertFalse(sheet_map.sure(run))


class Mapping(Case):
    def test_she_maps_it_and_the_map_waits_for_the_owners_yes(self):
        _, done = self.step()
        self.assertEqual((done.outcome, done.counts["map_made"], done.counts["map_lines"]), ("done", 1, 11))
        waiting = self.maps.waiting()
        self.assertEqual((done.ids, waiting.state, waiting.tab, waiting.lines), ([waiting.id], "waiting",
                                                                               "2027 Budget", 11))  # fmt: skip
        self.assertEqual(sheetmap.Map.from_json(waiting.body), self.m)
        self.assertIsNone(self.maps.confirmed())
        self.assertEqual(sheet_map.plan(self.engine, self.sheets).by, "none")  # nothing is read by it yet
        (shown_to_her,) = self.her.calls
        self.assertEqual(
            [t.name for t in shown_to_her], ["2027 Budget", "Gastos Enero", "Notes"]
        )  # never hers
        (line,) = Diary(self.engine).recent(5)
        self.assertEqual(
            (line.event, line.outcome, line.cost, line.tokens_in), ("task", "done", 75_000, 12_000)
        )
        self.assertEqual(line.counts, {"map_tabs": 3, "map_cells": 135})

    def test_what_is_kept_is_places_never_text(self):
        self.step()
        with self.engine.connect() as db:
            row = db.execute(select(SheetMapRow.__table__)).mappings().one()
        kept = json.dumps(dict(row), default=str)
        for name, _, _ in self.key.lines:
            self.assertNotIn(name, kept)
        self.assertNotIn("21,500", kept)
        line = Diary(self.engine).recent(1)[0]
        self.assertNotIn("Rent", line.model_dump_json())

    def test_a_map_still_waiting_isnt_made_again(self):
        self.step()
        _, done = self.step(NOW + timedelta(days=1))
        self.assertEqual(done.counts, {"map_waiting": 1})
        self.assertEqual(len(self.her.calls), 1)

    def test_a_waiting_map_the_sheet_moved_past_is_replaced(self):
        self.step()
        first = self.maps.waiting()
        self.fake.set("2027 Budget", 30, 0, "new note")
        _, done = self.step(NOW + timedelta(days=1))
        self.assertEqual(done.counts["map_made"], 1)
        self.assertNotEqual(self.maps.waiting().id, first.id)
        with self.engine.connect() as db:
            states = dict(db.execute(select(SheetMapRow.id, SheetMapRow.state)).all())
        self.assertEqual(states[first.id], "replaced")

    def test_a_confirmed_map_that_still_fits_needs_no_task(self):
        self.step()
        self.confirm()
        _, done = self.step(NOW + timedelta(days=1))
        self.assertEqual((done.counts, len(self.her.calls)), ({}, 1))

    def test_a_layout_that_changed_is_mapped_again_and_waits_for_a_new_yes(self):
        self.step()
        first = self.confirm()
        self.fake.set("2027 Budget", 30, 0, "save more for Japan")  # typed in the plan's tab, but no amount
        run, done = self.step(NOW + timedelta(days=1))
        self.assertIn("layout_changed", [p.kind for p in run.plan.problems])
        self.assertEqual(done.counts["map_made"], 1)
        self.assertEqual(self.maps.confirmed().id, first.id)  # still the confirmed one, now unsure
        first_words = sheet_map.said(self.engine, NOW + timedelta(days=1))[0].text
        self.assertTrue(first_words.startswith("Your budget sheet's layout changed"))

    def test_an_amount_the_owner_changed_keeps_the_map(self):
        self.step()
        self.confirm()
        self.fake.set("2027 Budget", 8, 2, 13000)  # Rent, C8
        self.fake.shows[("2027 Budget", 8, 2)] = "13,000.00"
        run, done = self.step(NOW + timedelta(days=1))
        self.assertEqual((run.plan.problems, done.counts), ([], {}))
        self.assertEqual(run.plan.lines[0].monthly, 13000)

    def test_a_map_naming_a_wrong_cell_is_refused_and_nothing_is_kept(self):
        def wrong(g):
            g.lines[0].name.cell = "A9"  # Meralco's cell, with Rent's name

        self.her.change = wrong
        _, done = self.step()
        self.assertEqual((done.outcome, done.counts), ("couldnt_finish", {"map_refused": 1}))
        self.assertIsNone(self.maps.waiting())
        line = Diary(self.engine).recent(1)[0]
        self.assertEqual((line.outcome, line.counts["map_refused"], line.cost), ("couldnt_finish", 1, 75_000))

    def test_a_task_that_failed(self):
        self.her.fault = MapFault("too_slow", 10, 2, 30_000, known=True)
        _, done = self.step()
        self.assertEqual(
            (done.outcome, done.counts), ("couldnt_finish", {"map_failed": 1, "fault_too_slow": 1})
        )
        self.assertEqual(Diary(self.engine).recent(1)[0].cost, 30_000)
        self.her.fault = SpriteError("no fork")
        _, done = self.step()
        line = Diary(self.engine).recent(1)[0]
        self.assertEqual(
            (line.cost, line.counts.get("cost_unknown")), (2_000_000, 1)
        )  # the most it could cost
        self.assertIsNone(self.maps.waiting())
        self.her.fault = NotForked("refused")
        _, done = self.step()
        line = Diary(self.engine).recent(1)[0]
        self.assertEqual((done.counts, line.cost, line.counts.get("cost_unknown")),
                         ({"map_failed": 1, "not_forked": 1}, 0, None))  # no fork, nothing spent  # fmt: skip

    def test_no_room_in_the_days_spend(self):
        _, done = self.step(room=False)
        self.assertEqual((done.counts, self.her.calls), ({"map_spend_cap": 1}, []))

    def test_she_finds_no_plan(self):
        def none(g):
            g.tab, g.pay, g.lines = None, [], []

        self.her.change = none
        _, done = self.step()
        self.assertEqual((done.outcome, done.counts), ("done", {"map_no_plan": 1}))
        self.assertIsNone(self.maps.waiting())

    def test_a_sheet_that_cant_be_read_changes_nothing(self):
        run = sheet_map.plan(self.engine, self.sheets)
        self.fake.next = [failed(500, "Internal error")] * 4
        done = sheet_map.step(self.engine, self.sheets, self.her, run, NOW, "j_test", "automation", True, 2.0)
        self.assertEqual((done.outcome, done.counts), ("couldnt_finish", {"map_unread": 1}))
        self.assertEqual((self.her.calls, self.maps.waiting()), ([], None))


class TheOwnersYes(Case):
    def test_a_yes_needs_the_map_and_its_fingerprint(self):
        self.step()
        waiting = self.maps.waiting()
        for map_id, fingerprint in ((waiting.id, "0" * 64), ("map_other", waiting.fingerprint)):
            with self.assertRaises(NotConfirmed):
                sheet_map.confirm(self.engine, self.sheets, map_id, fingerprint, NOW)
        self.assertEqual(self.confirm().state, "confirmed")
        with self.assertRaises(NotConfirmed):  # nothing waits now
            sheet_map.confirm(self.engine, self.sheets, waiting.id, waiting.fingerprint, NOW)

    def test_a_sheet_changed_since_she_mapped_it_cant_be_confirmed(self):
        self.step()
        self.fake.set("2027 Budget", 8, 0, "Rent (new place)")
        with self.assertRaises(NotConfirmed) as caught:
            self.confirm()
        self.assertIn("changed since", str(caught.exception))
        self.assertEqual(self.maps.waiting().state, "waiting")

    def test_a_new_yes_replaces_the_one_before(self):
        self.step()
        first = self.confirm()
        self.fake.set("2027 Budget", 30, 0, "new note")
        self.step(NOW + timedelta(days=1))
        second = self.confirm(NOW + timedelta(days=1))
        self.assertEqual(self.maps.confirmed().id, second.id)
        with self.engine.connect() as db:
            self.assertEqual(
                db.execute(select(SheetMapRow.state).where(SheetMapRow.id == first.id)).scalar(), "replaced"
            )

    def test_a_no(self):
        self.step()
        self.maps.decline(self.maps.waiting().id, NOW)
        self.assertIsNone(self.maps.waiting())
        with self.assertRaises(NotConfirmed):
            self.maps.decline("map_none", NOW)

    def test_what_the_owner_checks(self):
        self.step()
        s = sheet_map.shown(self.engine, self.sheets)
        self.assertTrue(s.fits)
        self.assertEqual(s.left_out, [("B14", "7,150.00"), ("C14", "18,199.00"), ("B20", "2,500.00"),
                                      ("C20", "2,198.00")])  # fmt: skip
        view = "\n".join(sheet_map._owner_view(s))
        self.assertIn('A12 "Groceries": B12 "3,000.00" + C12 "3,000.00", need (A7 "NEEDS")', view)
        self.assertIn("11 lines read, ₱37,047 a month", view)

    def test_her_words_on_the_morning_she_maps(self):
        self.step()
        said = [s.text for s in sheet_map.said(self.engine, NOW)]
        words = "I've mapped your budget sheet: your pay and 11 lines. Please check that I read it right and say yes."
        self.assertEqual(said, [words])
        self.assertEqual(sheet_map.said(self.engine, NOW + timedelta(days=1)), [])
        self.assertNotIn("Rent", " ".join(said))


class TheOtherLayouts(Case):
    def test_andi_and_cris_are_mapped_confirmed_and_read_as_their_keys(self):
        for name in ("andi", "cris"):
            with self.subTest(name):
                tabs, key, m = sheets()[name]
                load(self.fake, tabs)
                self.her = Her(m, tabs)
                SheetMaps(self.engine)  # one database: each new map replaces the one before
                _, done = self.step()
                self.assertEqual(done.counts["map_lines"], len(key.lines))
                self.confirm()
                run = sheet_map.plan(self.engine, self.sheets)
                self.assertEqual((run.by, self.plan_key(run.plan)), ("map", (key.pay, key.lines)))
        self.assertEqual(layouts.CRIS.pay, 38000)


if __name__ == "__main__":
    unittest.main()
