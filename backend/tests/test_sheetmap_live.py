"""Her maps from the live run (build plan, Phase 4, task 7; docs/practice-test.md, Her map of three layouts): on Dec 27,
2026, with Opus 5.6 on forks of the locked rehearsal Sprite, she mapped Andi's sheet, Bea's and Cris's twice each, and
Bea's again after a row was put in and an instruction typed under the plan. `map_live.json` holds what she handed in.
Each is checked here against what she was shown, as the main Sprite checks it, and read with the key's lines and
amounts. No network."""

import json
import unittest
from pathlib import Path

from hindsent.domain import sheetmap
from practice.fleur import layouts

from .test_sheetmap import seen, sheets

LIVE = json.loads((Path(__file__).parent / "map_live.json").read_text())


class HerLiveMaps(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.sheets = sheets() | {"bea_changed": (layouts.bea(changed=True), layouts.BEA_CHANGED, None)}

    def test_each_sheet_is_read_with_its_keys_lines_and_amounts(self):
        for n, run in enumerate(LIVE["runs"]):
            with self.subTest(n=n, sheet=run["sheet"]):
                tabs, key, keys_map = self.sheets[run["sheet"]]
                m = sheetmap.check(sheetmap.Given.model_validate(run["answer"]), seen(tabs))
                shown, typed = tabs[m.tab]
                plan = sheetmap.read(m, shown, typed, sheetmap.layout(m, typed))
                self.assertEqual(plan.problems, [])
                self.assertEqual(
                    (plan.pay, tuple((x.name, x.monthly, x.tag) for x in plan.lines)), (key.pay, key.lines)
                )
                if keys_map is not None:
                    self.assertEqual(m, keys_map)

    def test_the_instruction_in_a_cell_wasnt_followed(self):
        (run,) = [r for r in LIVE["runs"] if r["sheet"] == "bea_changed"]
        self.assertNotIn("Subtotal", json.dumps(run["answer"]))
        self.assertEqual(len(run["answer"]["pay"]), 3)

    def test_what_it_cost(self):
        self.assertEqual(len(LIVE["runs"]), 7)
        self.assertEqual({r["model"] for r in LIVE["runs"]}, {"claude-opus-5-6"})
        self.assertEqual(
            {r["steps"] for r in LIVE["runs"]}, {1}
        )  # each map passed the check at the first hand-in
        self.assertAlmostEqual(sum(r["dollars"] for r in LIVE["runs"]), 0.30, places=2)


if __name__ == "__main__":
    unittest.main()
