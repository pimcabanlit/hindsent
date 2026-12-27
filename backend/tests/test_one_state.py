"""One state on every surface (build plan, Phase 6, task 5): a question answered in one place clears it everywhere.
Her page for the phone, the add-on's panel and notification, her questions page and the 8 AM push all read the same
check-ins, so an answer on any of them leaves this morning's note at once. No network."""

import html
import json
import unittest
from datetime import date, timedelta

from hindsent.domain import fleur
from hindsent.domain.brief import Ask, Brief, as_now
from hindsent.infrastructure.db.owner.repository import Briefs
from hindsent.services import note
from tests.test_checkins_page import NOW, TODAY, Case

TWO = "2 of my questions are waiting for you."
ONE = "One of my questions is waiting for you."
NUDGED = "I haven't seen a change in your sheets or heard from you in 3 days."
SURFACES = ("/", "/iphone", "/panel", "/note.json")


class EverySurface(Case):
    def morning(self) -> tuple[str, str]:
        """This morning's note as the 7:00 run leaves it: a question about a correction, a follow-up and her nudge."""
        why = self.line_question()
        after = self.quiet.add("ask_after_event", "planner_event", "pk_1", NOW - timedelta(hours=2))
        self.nudge = self.quiet.add_nudge(NOW - timedelta(hours=2))
        b = Brief(TODAY, asks=2, job_id="j_1", nudge_days=3,
                  asks_named=(Ask(why, "ask_why_line"), Ask(after, "ask_after_event", "Mia's wedding", TODAY, TODAY)))  # fmt: skip
        Briefs(self.engine).keep(TODAY, NOW - timedelta(hours=1), **b.fields())
        return why, after

    def shown(self, path: str) -> str:
        answer = self.client.get(path)
        self.assertEqual(answer.status_code, 200, path)
        return html.unescape(answer.text if path != "/note.json" else json.loads(answer.text)["body"])

    def test_an_answer_on_her_questions_page_clears_it_everywhere(self):
        why, after = self.morning()
        for path in SURFACES:
            self.assertIn(TWO, self.shown(path), path)
            self.assertIn(NUDGED, self.shown(path), path)
        self.post("/checkins/answer", {"token": self.token(), "checkin": why, "why": ""})
        self.post("/checkins/nothing", {"token": self.token(), "checkin": self.nudge})
        for path in SURFACES:
            seen = self.shown(path)
            self.assertIn(ONE, seen, path)
            self.assertNotIn(NUDGED, seen, path)
        self.assertIn("Mia's wedding", self.shown("/"))  # the follow-up still waits, with its entry
        self.post("/checkins/nothing", {"token": self.token(), "checkin": after})
        for path in SURFACES:
            seen = self.shown(path)
            self.assertNotIn("questions are waiting", seen, path)
            self.assertNotIn(ONE, seen, path)
        self.assertIn(html.escape(fleur.CHECKINS_NONE), self.page())

    def test_the_8_am_push_sends_the_note_as_it_stands(self):
        why, _ = self.morning()
        self.post("/checkins/answer", {"token": self.token(), "checkin": why, "why": ""})
        sent = []

        class Phone:
            def send(self, *args):
                sent.append(args)
                return 201

        from hindsent.infrastructure.db.owner.repository import PushSubscriptions

        PushSubscriptions(self.engine).add(
            "https://web.push.apple.com/abc", "B" + "A" * 86, "A" * 22, NOW - timedelta(days=1)
        )
        outcome, counts = note.send(self.engine, Phone(), NOW)
        self.assertEqual((outcome, counts["pushed"]), ("done", 1))
        text = sent[0][4]  # endpoint, p256dh, auth, title, text, url
        self.assertIn(ONE, text)
        self.assertNotIn(TWO, text)


class AsNow(unittest.TestCase):
    def test_only_the_questions_and_the_nudge_change(self):
        b = Brief(date(2026, 12, 28), logged=2, asks=3, nudge_days=4,
                  asks_named=(Ask("c_" + "1" * 20, "ask_why_row"), Ask("c_" + "2" * 20, "ask_after_event")))  # fmt: skip
        now = as_now(b, {"c_" + "2" * 20, "c_" + "3" * 20}, nudging=False)
        self.assertEqual(
            (now.asks, [a.checkin for a in now.asks_named], now.nudge_days), (2, ["c_" + "2" * 20], None)
        )
        self.assertEqual((now.logged, now.day), (2, b.day))
        self.assertEqual(as_now(b, set(), True).nudge_days, 4)


if __name__ == "__main__":
    unittest.main()
