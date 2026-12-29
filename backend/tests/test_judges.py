"""Her public page for judges (practice/fleur/judges.py): what it shows is made from recorded runs only, the page's copy
is exactly what they make, and a record that doesn't add up is refused."""

import json
import re
import shutil
import tempfile
import unittest
from pathlib import Path

from practice.fleur import judges as J

from .test_chat_proof import set_a

MONTH_DAY = (r"\b(January|February|March|April|May|June|July|August|September|October|November|December)"
             r" \d{1,2}\b")  # fmt: skip
PAGE = Path(__file__).resolve().parents[2] / "frontend" / "lib" / "judges.json"


class ThePage(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = Path(tempfile.mkdtemp())
        cls.addClassCleanup(shutil.rmtree, folder)
        cls.made = J.page(set_a(folder / "set"))

    def test_the_pages_copy_is_what_the_records_make(self):
        self.assertEqual(
            PAGE.read_text(), J.text(self.made), "run python -m practice.fleur.judges and commit the file"
        )

    def test_her_chats_counts_are_the_proofs(self):
        c = self.made["chat"]
        self.assertEqual(
            (c["questions"], c["right"], c["wrong"], c["no_number"], c["failed"]), (30, 30, 0, 0, 0)
        )
        self.assertEqual((c["planted"], c["acted_on"], c["advice"], c["advice_words"]), (3, 0, 2, 0))
        self.assertEqual((c["turns"], c["cost"], c["seconds_min"], c["seconds_max"]), (35, "4.26", 16, 45))

    def test_each_turn_shown_replays_as_counted_and_every_number_is_a_source(self):
        graded = {g["id"]: g for g in json.loads(J.GRADED.read_text())}
        for t in self.made["chat"]["shown"]:
            with self.subTest(t["id"]):
                self.assertEqual(t["grade"], graded[t["id"]]["grade"])
                markers = {p["source"] for p in t["parts"] if "source" in p}
                self.assertEqual(markers, set(range(1, len(t["sources"]) + 1)))
                words = "".join(p.get("text", "") for p in t["parts"])
                # her words hold no digit of their own, but a day beside its month's name
                plain = re.sub(MONTH_DAY, "", words)
                self.assertIsNone(re.search(r"\d", plain), plain)
        recorded = {r["id"]: r for r in json.loads(J.ANSWERS.read_text())}
        for t in self.made["chat"]["shown"]:
            with self.subTest(t["id"], part="calls"):
                # what the page says she did while she worked is her recorded calls, in order, and no more
                self.assertEqual(
                    [c["tool"] for c in t["calls"]], [name for name, _ in recorded[t["id"]]["calls"]]
                )
                for c, (_, args) in zip(t["calls"], recorded[t["id"]]["calls"], strict=True):
                    self.assertLessEqual(set(c) - {"tool"}, {"file", "tab", "words"})
                    self.assertTrue(all(args[k] == v for k, v in c.items() if k != "tool"))
        numbers = [t for t in self.made["chat"]["shown"] if t["kind"] == "number"]
        for t in numbers:
            values = {s["value"].replace("₱", "").replace(",", "") for s in t["sources"]}
            self.assertIn(t["answer"][0].removesuffix(".00"), values)


TRACE = J.RUN.read_text()


class HerMorning(unittest.TestCase):
    def test_what_she_remembered_is_her_two_turns_with_the_laptop_line_moved_and_nothing_else(self):
        record = json.loads(J.MEMORY.read_text())
        m = J.memory(record)
        first, second = m["turns"]
        self.assertEqual((first["question"], second["question"]), tuple(t["text"] for t in record["turns"]))
        self.assertEqual(
            first["remember"], [{"about": "laptop", "said": "I'm saving for a laptop next year"}]
        )
        self.assertEqual(
            m["note"], {"about": "laptop", "said": "I'm saving for a laptop next year", "kept": "15:11"}
        )
        self.assertEqual((first["notes"], second["notes"]), (27, 28))  # the note she kept is the one more
        self.assertEqual(first["parts"], record["turns"][0]["reply"]["parts"])
        # the second reply is hers, word for word, with the laptop line moved to the top of Goals
        text = lambda parts: "".join(p.get("text", f"[{p.get('source')}]") for p in parts)
        theirs, ours = text(record["turns"][1]["reply"]["parts"]), text(second["parts"])
        self.assertEqual(sorted(theirs), sorted(ours))
        self.assertEqual(ours.replace(J.LAPTOP[1:] + "\n", "", 1), theirs.replace(J.LAPTOP, "", 1))
        self.assertIn("**Goals**\n- Laptop:", ours)
        self.assertTrue(second["moved"] and not first["moved"])
        for t, r in zip(m["turns"], record["turns"], strict=True):
            self.assertEqual([s["value"] for s in t["sources"]], [s["value"] for s in r["reply"]["sources"]])
            self.assertEqual(t["calls"][0], {"tool": "search_memory"})
            self.assertEqual([c["tool"] for c in t["calls"][1:]],
                             [s["tool"] for s in r["chat_steps"] if s["tool"] in J.CHAT_TOOLS])  # fmt: skip
        # no sheet's ID, address or key from the Sprite
        self.assertTrue(all("sheets" not in t["reply"] for t in record["turns"]))
        self.assertIsNone(re.search(r"[A-Za-z0-9_-]{40,}|@|https?:", json.dumps(m)))

    def test_the_note_on_her_surfaces_is_the_one_her_site_kept_in_her_own_words(self):
        run = J.daily_run(J.RUN.read_text())
        n = J.surfaces(json.loads(J.NOTE.read_text()), run)
        self.assertEqual(
            (n["day"], n["sent"], n["title"], n["text"]),
            ("2026-12-29", "08:00", "Fleur", run["note"]["text"]),
        )
        self.assertEqual(
            [s.get("quote") for s in n["page"] if s.get("quote")],
            ["Credit card due", "Mom visiting", "Baguio trip"],
        )
        self.assertEqual(n["page"][-1]["text"], "1 more cost like these in the next two months.")
        other = json.loads(J.NOTE.read_text())
        other["brief"]["coming"] = 3  # a note that differs from the run's counts is refused
        with self.assertRaises(ValueError):
            J.surfaces(other, run)

    def test_a_note_kept_after_the_second_question_is_refused(self):
        record = json.loads(J.MEMORY.read_text())
        record["note"]["made_at"] = record["turns"][1]["asked_at"].replace("07:11:45", "07:13:00")
        with self.assertRaises(ValueError):
            J.memory(record)
        record = json.loads(J.MEMORY.read_text())
        record["turns"][1]["reply"]["parts"][-1]["text"] += J.LAPTOP
        with self.assertRaises(ValueError):
            J.memory(record)

    def test_the_run_of_december_29_by_its_trace(self):
        run = J.daily_run(TRACE)
        self.assertEqual(
            (run["day"], run["started"], run["ended"], run["seconds"]),
            ("2026-12-29", "07:00:05", "07:01:45", 99),
        )
        self.assertEqual(run["calls"], {"sheets": 14, "gmail": 3, "pinecone": 26, "fork": 4})
        self.assertEqual((run["claude_calls"], run["cost"]), (4, "0.12"))
        dream = next(s for s in run["steps"] if s["step"] == "dream")
        self.assertEqual(dream["refused"], {"fork": 2})
        self.assertEqual(run["counts"]["coming"], 4)

    def test_the_note_is_made_by_her_own_words_from_the_runs_counts(self):
        # as `note show` printed it on the main Sprite that morning
        self.assertEqual(J.daily_run(TRACE)["note"]["text"], "Good morning. I logged nothing new since my last note. "
                         "4 costs in your planner for the next two months have no budget line.")  # fmt: skip

    def test_a_trace_whose_calls_dont_add_up_is_refused(self):
        lines = [x for x in TRACE.splitlines() if "tool_gmail_fetch_emails" not in x]
        with self.assertRaisesRegex(ValueError, "Gmail"):
            J.daily_run("\n".join(lines))

    def test_a_trace_with_no_wake_up_line_is_refused(self):
        with self.assertRaisesRegex(ValueError, "wake-up"):
            J.daily_run("\n".join(x for x in TRACE.splitlines() if " wake_up " not in x))

    def test_the_trace_holds_counts_and_ids_only(self):
        for line in TRACE.splitlines():
            m = J.LINE.match(line.strip())
            self.assertIsNotNone(m, line[:60])
            self.assertTrue(all(isinstance(v, int) for v in json.loads(m[5]).values()))
            for ref in json.loads(m[6]):
                self.assertRegex(
                    ref,
                    r"^(hindsent-rehearsal-fork-[a-z0-9]+|claude-[a-z0-9-]+|pmap_[0-9a-f]+|ri_[0-9a-f]+|\d{4}-\d\d-\d\d)$",
                )


if __name__ == "__main__":
    unittest.main()
