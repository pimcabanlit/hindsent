"""Her memory's three ways of searching on set A's planner (build plan, Phase 5, task 1; docs/practice-test.md, Her
memory's ways of searching). `recall_set_a.json` holds the IDs each way found, live through Fly in a test namespace of
`fleur-notes` on Dec 28 (`python -m practice.fleur.recall`), so plain code's count can be made again with no call."""

import json
import unittest
from pathlib import Path

from practice.fleur import recall

RUN = json.loads((Path(__file__).parent / "recall_set_a.json").read_text())


class WaysOfSearching(unittest.TestCase):
    def setUp(self):
        self.kept = recall.planner_notes()

    def test_the_run_searched_the_notes_her_seed_makes(self):
        self.assertEqual(RUN["notes"], len(self.kept), "set A's planner, as her seed makes it: 37 notes")
        ids = {n.id for n in self.kept}
        for way in recall.WAYS:
            for question, _ in recall.QUESTIONS:
                with self.subTest(way=way, question=question):
                    self.assertLessEqual(len(RUN["found"][way][question]), recall.TOP)
                    self.assertLessEqual(set(RUN["found"][way][question]), ids)

    def test_every_question_has_an_answer_in_the_planner(self):
        self.assertTrue(all(recall.answers(self.kept).values()))

    def test_the_counts(self):
        """Fused, she answered as many as by meaning alone: words won "wedding gift" and lost "trip abroad"."""
        self.assertEqual(recall.count(RUN["found"], self.kept), {
            "meaning": {"answered": 19, "questions": 20, "found": 28, "could": 33},
            "words": {"answered": 18, "questions": 20, "found": 27, "could": 33},
            "both": {"answered": 19, "questions": 20, "found": 28, "could": 33},
        })  # fmt: skip

    def test_what_each_way_used(self):
        """Words alone embed nothing; each question is one call and one read unit, every way."""
        self.assertEqual(RUN["used"]["words"]["embed_tokens"], 0)
        self.assertEqual(RUN["used"]["both"], RUN["used"]["meaning"])
        self.assertEqual({w: RUN["used"][w]["calls"] for w in recall.WAYS}, dict.fromkeys(recall.WAYS, 20))
