"""Her map of the planner on the main Sprite (build plan, Phase 4, task 8, part 1; services/planner_map.py): how the run
reads the planner, when she maps it, what is kept, and the owner's yes. Against a fake Sheets holding Dana's planner,
shaped like Pim's own, and a stand-in for her task on the fork. No network."""

import copy
import shutil
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy import select

from hindsent.domain import fleur
from hindsent.infrastructure.db.engine import open_db
from hindsent.infrastructure.db.owner.migrate import owner_db, upgrade_owner
from hindsent.infrastructure.db.owner.repository import Diary, NotConfirmed, PlannerMaps
from hindsent.infrastructure.db.owner.tables import PlannerMapRow
from hindsent.infrastructure.mail import SheetReader, SheetSettings
from hindsent.infrastructure.sprites import NotForked
from hindsent.services import planner_map
from hindsent.services.planner_map import MapFault, MapReading
from practice.fleur.planners import DANA_TAB, planners

from .fake_sheets import BUDGET, PLANNER, FakeSheets
from .test_plannermap import given

NOW = datetime(2026, 12, 27, 23, tzinfo=UTC)  # Dec 28, 7:00 Manila


class Her:
    """Hands in the key's map of the planner she is shown, each cell with what she saw in it."""

    def __init__(self, m):
        self.m, self.calls, self.fault, self.change = m, [], None, None

    def __call__(self, seen_tabs) -> MapReading:
        self.calls.append(seen_tabs)
        if self.fault:
            raise self.fault
        g = given(self.m, seen_tabs)
        if self.change:
            self.change(g)
        return MapReading(g, 20_000, 1_200, 110_000)


class Case(unittest.TestCase):
    def setUp(self):
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder)
        path = owner_db(Path(folder))
        upgrade_owner(path)
        self.engine = open_db(path)
        self.addCleanup(self.engine.dispose)
        self.fake = FakeSheets()
        self.tabs, self.key, self.m = planners()["dana"]
        self.fake.planner = copy.deepcopy(self.tabs)
        settings = SheetSettings(_env_file=None, connector="custom_api/x", account_id="ca_s", user_id="u",
                                 budget_id=BUDGET, planner_id=PLANNER)  # fmt: skip
        self.sheets = SheetReader(settings, self.fake.send, self.fake.slept.append)
        self.her = Her(self.m)
        self.maps = PlannerMaps(self.engine)

    def run_once(self, at=NOW, room=True, cap="spend_cap"):
        run = planner_map.planner(self.engine, self.sheets)
        return run, planner_map.step(
            self.engine, self.her, run, at, "j_test", "automation", room, 0.5, cap=cap
        )

    def confirm(self):
        waiting = self.maps.waiting()
        return planner_map.confirm(self.engine, self.sheets, waiting.id, waiting.fingerprint, NOW)


class BeforeAnyMap(Case):
    def test_spike_3s_reader_reads_until_then_and_she_maps(self):
        run, done = self.run_once()
        self.assertEqual(run.by, "reader")
        self.assertEqual(run.planner.events, [])  # Pim's shape: nothing placed...
        self.assertIn("no_weekdays", {p.kind for p in run.planner.problems})  # ...and said
        self.assertEqual(done.counts["planner_map_made"], 1)
        self.assertEqual(done.counts["planner_map_months"], 13)
        waiting = self.maps.waiting()
        self.assertEqual((waiting.months, waiting.lists, waiting.state), (13, 0, "waiting"))
        self.assertEqual(done.ids, [waiting.id])
        line = Diary(self.engine).recent(1)[0]
        self.assertEqual((line.event, line.outcome, line.cost), ("task", "done", 110_000))
        self.assertNotIn("Rent", repr(line))

    def test_a_map_waiting_for_the_planner_as_it_is_isnt_made_again(self):
        self.run_once()
        _, again = self.run_once(NOW + timedelta(days=1))
        self.assertEqual(again.counts, {"planner_map_waiting": 1})
        self.assertEqual(len(self.her.calls), 1)

    def test_no_room_no_task(self):
        _, done = self.run_once(room=False, cap="spend_hour_cap")
        self.assertEqual(done.counts, {"planner_map_spend_hour_cap": 1})
        self.assertEqual(self.her.calls, [])

    def test_a_refused_map_isnt_kept(self):
        def wrong(g):
            g.months[1].month = 3

        self.her.change = wrong
        _, done = self.run_once()
        self.assertEqual((done.counts, done.outcome), ({"planner_map_refused": 1}, "couldnt_finish"))
        self.assertIsNone(self.maps.waiting())

    def test_a_task_that_fails_counts_what_it_may_have_cost(self):
        self.her.fault = MapFault("timed_out")
        _, done = self.run_once()
        self.assertEqual(done.counts, {"planner_map_failed": 1, "fault_timed_out": 1})
        self.assertEqual(Diary(self.engine).recent(1)[0].cost, 500_000)
        self.her.fault = NotForked("402")
        _, done = self.run_once()
        self.assertIn("not_forked", done.counts)

    def test_no_planner_in_the_settings(self):
        settings = SheetSettings(_env_file=None, connector="custom_api/x", account_id="ca_s", user_id="u",
                                 budget_id=BUDGET)  # fmt: skip
        sheets = SheetReader(settings, self.fake.send, self.fake.slept.append)
        run = planner_map.planner(self.engine, sheets)
        self.assertEqual((run.planner, run.by), (None, "none"))
        self.assertEqual(
            planner_map.step(self.engine, self.her, run, NOW, "j", "automation", True, 0.5).counts, {}
        )


class TheOwnersYes(Case):
    def test_a_yes_makes_the_run_read_by_the_map(self):
        self.run_once()
        self.confirm()
        run, done = self.run_once(NOW + timedelta(days=1))
        self.assertEqual(run.by, "map")
        self.assertTrue(planner_map.sure(run))
        self.assertEqual(done.counts, {})
        self.assertEqual(len(run.planner.events), len(self.key))
        self.assertEqual(len(self.her.calls), 1)

    def test_new_entries_keep_it_and_a_new_tab_maps_it_again(self):
        self.run_once()
        self.confirm()
        rows = self.fake.planner[DANA_TAB]
        rows[2] = ["", "", "", "", "", "", "Movie night"]  # under Dec 26
        run, done = self.run_once(NOW + timedelta(days=1))
        self.assertTrue(planner_map.sure(run))
        self.assertIn("Movie night", [e.title for e in run.planner.events])
        self.fake.planner["Japan trip"] = [["Date", "What"], ["4/2/2027", "Flight to Osaka"]]
        run, done = self.run_once(NOW + timedelta(days=2))
        self.assertFalse(planner_map.sure(run))
        self.assertEqual(len(run.planner.events), len(self.key) + 1)  # what still fits is read meanwhile
        self.assertEqual(done.counts["planner_map_made"], 1)
        self.assertEqual(len(self.her.calls), 2)
        said = planner_map.said(self.engine, NOW + timedelta(days=2))
        self.assertIn("layout changed", said[0].text)

    def test_a_yes_is_refused_after_the_layout_moves_or_with_another_fingerprint(self):
        self.run_once()
        waiting = self.maps.waiting()
        with self.assertRaises(NotConfirmed):
            planner_map.confirm(self.engine, self.sheets, waiting.id, "0" * 64, NOW)
        self.fake.planner[DANA_TAB].insert(0, ["My plans"])
        with self.assertRaises(NotConfirmed):
            planner_map.confirm(self.engine, self.sheets, waiting.id, waiting.fingerprint, NOW)
        self.assertIsNone(self.maps.confirmed())

    def test_the_owners_view_and_no(self):
        self.run_once()
        s = planner_map.shown(self.engine, self.sheets)
        self.assertTrue(s.fits)
        view = "\n".join(planner_map._owner_view(s))
        self.assertIn("2027-01", view)
        self.assertIn("fits the planner now", view)
        self.maps.decline(s.stored.id, NOW)
        self.assertIsNone(self.maps.waiting())

    def test_the_table_keeps_places_never_text(self):
        self.run_once()
        with self.engine.connect() as db:
            body = db.execute(select(PlannerMapRow.body)).scalar_one()
        self.assertNotIn("Rent", body)
        self.assertNotIn("January", body)

    def test_her_words(self):
        self.assertEqual(
            [s.text for s in fleur.planner_mapped(13, 0, again=False)],
            ["I've mapped your planner: 13 months. Please check that I read it right and say yes."],
        )
        self.assertIn("1 month and 2 dated lists", fleur.planner_mapped(1, 2, again=False)[0].text)


if __name__ == "__main__":
    unittest.main()
