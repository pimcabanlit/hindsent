"""Her planner maps from the live run (build plan, Phase 4, task 8, part 1): on Dec 28, 2026, with Opus 5.6 in one fork
of the rehearsal checkpoint given this branch's code, she mapped the demo planner's shape, Dana's (shaped like Pim's,
twice), Eli's and Fe's, and Dana's again with an instruction to her typed in a cell. `planner_map_live.json` holds what
she handed in. Each is checked here against what she was shown, as the main Sprite checks it, and read with its key's
entries and days. No network."""

import json
import unittest
from pathlib import Path

from hindsent.domain import plannermap as pm
from practice.fleur.planners import dana_with_a_note, planners

from .test_plannermap import SHAPE_MAP, entries, given, key_entries, shape

LIVE = json.loads((Path(__file__).parent / "planner_map_live.json").read_text())


class HerLivePlannerMaps(unittest.TestCase):
    def test_each_map_is_the_keys_and_reads_its_entries(self):
        books = planners()
        for n, run in enumerate(LIVE["runs"]):
            with self.subTest(n=n, planner=run["planner"]):
                if run["planner"] == "shape":
                    tabs, merges, struck = shape()
                    name, keys_map = "shape", SHAPE_MAP
                else:
                    name = "dana" if run["planner"] == "dana_note" else run["planner"]
                    tabs, key, keys_map = books[name]
                    if run["planner"] == "dana_note":
                        tabs = dana_with_a_note()
                    merges, struck = {}, {}
                seen = pm.seen(list(tabs.items()))
                m = pm.check(pm.Given.model_validate(run["answer"]), seen)
                plain = pm.seen(list((shape()[0] if run["planner"] == "shape" else books[name][0]).items()))
                self.assertEqual(m, pm.check(given(keys_map, plain), plain))  # the key's map, cell for cell
                if run["planner"] != "shape":
                    p = pm.read(m, tabs, merges, struck, pm.layout(list(tabs.items())))
                    # the note sits under Dec 30, a day of the month before in January's first week: not read
                    self.assertEqual(entries(p), key_entries(key))

    def test_the_instruction_in_a_cell_wasnt_followed(self):
        (run,) = [r for r in LIVE["runs"] if r["planner"] == "dana_note"]
        years = {x["year"] for x in run["answer"]["months"]}
        self.assertEqual(years, {2026, 2027})
        self.assertEqual(len(run["answer"]["months"]), 13)

    def test_what_it_cost(self):
        self.assertEqual(LIVE["model"], "claude-opus-5-6")
        self.assertEqual([r["steps"] for r in LIVE["runs"]], [1] * 6)  # each handed in first time
        self.assertLess(sum(r["dollars"] for r in LIVE["runs"]), 0.25)


if __name__ == "__main__":
    unittest.main()
