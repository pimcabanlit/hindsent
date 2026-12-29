"""Her questions page (build plan, Phase 6, task 1; and task 5, one state on every surface): each question waiting, in
her words, answered on the page behind the site's cross-site check, and cleared everywhere at once. No network."""

import html
import re
import shutil
import tempfile
import unittest
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from unittest import mock
from urllib.parse import urlencode

from fastapi.testclient import TestClient

from hindsent.core.settings import Settings
from hindsent.domain import fleur, notes
from hindsent.domain.brief import Ask, Brief
from hindsent.domain.corrections import ASK_LINE
from hindsent.domain.receipts import MANILA
from hindsent.infrastructure.db.engine import open_db
from hindsent.infrastructure.db.owner.migrate import owner_db, upgrade_owner
from hindsent.infrastructure.db.owner.repository import Briefs, Checkins, Corrections, Notes
from hindsent.services import owner

SITE = "https://fleur-test.sprites.app"
NOW = datetime.now(UTC) - timedelta(minutes=5)  # the page asks for what waits by the time it is opened
TODAY = NOW.astimezone(MANILA).date()
HOSTILE = "<script>alert(1)</script> & 'Grab'"
TOKEN = re.compile(r'name="token" value="([A-Za-z0-9_-]{43})"')


class Case(unittest.TestCase):
    def setUp(self):
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder)
        path = owner_db(Settings(data_dir=folder).data_dir)
        upgrade_owner(path)
        self.engine = open_db(path)
        self.addCleanup(self.engine.dispose)
        self.quiet, self.book = Checkins(self.engine), Notes(self.engine)
        config = owner.OwnerSettings(_env_file=None, site=SITE, public_key=folder / "none.txt")
        self.client = TestClient(owner.app(config, folder), follow_redirects=False)
        self.form = {"Origin": SITE, "Sec-Fetch-Site": "same-origin",
                     "Content-Type": "application/x-www-form-urlencoded"}  # fmt: skip

    def line_question(self, line="Transport", note=True) -> str:
        """As the daily run leaves a changed budget line: her note at once, and her question about why."""
        cid, checkin = Corrections(self.engine).record(
            "plan_line", line, "monthly", NOW - timedelta(days=1), "j_1", ask=ASK_LINE
        )
        if note:
            fields = {"was": 250_000, "now": 350_000, "why": ""}
            self.book.add(
                [notes.make("line_amount", line, fields, "correction", cid, NOW - timedelta(days=1))]
            )
        return checkin

    def page(self, path="/checkins"):
        answer = self.client.get(path)
        self.assertEqual(answer.status_code, 200)
        return answer.text

    def token(self) -> str:
        return TOKEN.search(self.page()).group(1)

    def post(self, path, fields, headers=None):
        return self.client.post(
            path, content=urlencode(fields), headers=self.form if headers is None else headers
        )

    def state(self, checkin) -> str:
        return self.quiet.get(checkin)[3]


class ThePage(Case):
    def test_with_nothing_waiting_it_says_when_she_asks_and_makes_no_token(self):
        page = self.page()
        self.assertIn(html.escape(fleur.CHECKINS_NONE), page)
        self.assertNotIn("<form", page)
        self.assertEqual(len(re.findall(r"<h1>", page)), 1)
        self.assertIn('<span aria-current="page" title="My questions">My questions</span>', page)

    def test_each_question_in_her_words_by_its_id_with_what_it_is_about_quoted(self):
        line = self.line_question(HOSTILE)
        nudge = self.quiet.add_nudge(NOW - timedelta(hours=1))
        after = self.quiet.add("ask_after_event", "planner_event", "pk_1", NOW - timedelta(hours=2))
        lost = self.quiet.add("ask_before_event", "planner_event", "pk_2", NOW - timedelta(hours=3))
        Briefs(self.engine).keep(TODAY - timedelta(days=1), NOW - timedelta(days=1), **Brief(
            day=TODAY - timedelta(days=1), asks=1, job_id="j_1",
            asks_named=(Ask(after, "ask_after_event", "Mia's wedding", date(2026, 12, 20), date(2026, 12, 20)),),
        ).fields())  # fmt: skip
        page = self.page()
        self.assertIn("4 questions are waiting.", page)
        for checkin in (line, nudge, after, lost):
            self.assertIn(f'<li id="{checkin}">', page)  # a tap on a note can open /checkins#c_...
        self.assertIn("You changed this budget line. What made you change it?", page)
        self.assertNotIn("<script>", page)
        self.assertIn(
            '<span class="quote">&lt;script&gt;alert(1)&lt;/script&gt; &amp; &#x27;Grab&#x27;</span>', page
        )
        self.assertIn("This was on Dec 20. What did it cost you, cash included?", page)
        self.assertIn("Mia&#x27;s wedding", page)
        self.assertIn(html.escape(fleur.CHECKIN_UNKNOWN), page)  # a follow-up whose entry no note named
        self.assertIn(html.escape(fleur.CHECKIN_NUDGE), page)
        self.assertEqual(page.count('action="/checkins/nothing"'), 3)
        self.assertEqual(page.count('action="/checkins/answer"'), 2)  # a reason, or none
        self.assertIn(f'<label for="w-{line}">', page)
        self.assertIn('maxlength="100"', page)

    def test_a_question_asked_for_later_isnt_shown_yet(self):
        self.quiet.add("ask_after_event", "planner_event", "pk_1", NOW + timedelta(days=3))  # booked ahead
        self.assertIn(html.escape(fleur.CHECKINS_NONE), self.page())

    def test_it_holds_only_her_own_script_posts_only_here_and_sits_in_no_frame(self):
        self.line_question()
        answer = self.client.get("/checkins")
        self.assertEqual(answer.headers["content-security-policy"], owner.MEMORY)
        self.assertEqual(
            answer.headers["referrer-policy"], "same-origin"
        )  # so a form sends the site's Origin
        self.assertEqual(
            re.findall(r"<script[^>]*>", answer.text), [f'<script src="{owner.asset("/site.js")}">']
        )  # her site's own script alone, which folds her side column
        for dest in ("image", "iframe", "script"):
            self.assertEqual(self.client.get("/checkins", headers={"Sec-Fetch-Dest": dest}).status_code, 403)


class Answering(Case):
    def test_a_reason_joins_her_notes_and_clears_the_question_everywhere(self):
        checkin = self.line_question()
        answer = self.post(
            "/checkins/answer", {"token": self.token(), "checkin": checkin, "why": "bus fare went up"}
        )
        self.assertEqual((answer.status_code, answer.headers["location"]), (303, "/checkins?said=kept"))
        self.assertEqual(self.state(checkin), "answered")
        self.assertEqual(self.quiet.waiting(), [])  # the note, the panel and the phone read the same table
        kept = self.book.kept("owner", ("line_amount",))
        self.assertIn("bus fare went up", notes.text_of(kept[0]))
        self.assertIn(html.escape(fleur.CHECKIN_SAID["kept"]), self.page("/checkins?said=kept"))

    def test_no_reason_clears_it_and_keeps_no_words(self):
        checkin = self.line_question()
        answer = self.post("/checkins/answer", {"token": self.token(), "checkin": checkin, "why": ""})
        self.assertEqual(answer.headers["location"], "/checkins?said=cleared")
        self.assertEqual(self.state(checkin), "answered")
        self.assertNotIn("why", notes.text_of(self.book.kept("owner", ("line_amount",))[0]).lower())

    def test_a_reason_with_a_code_or_too_long_changes_nothing(self):
        checkin = self.line_question()
        for why, line, status in (
            ("my code is 448812", fleur.CHECKIN_HELD, 400),
            ("x" * 101, fleur.CHECKIN_LONG, 400),
        ):
            with self.subTest(why=why):
                answer = self.post(
                    "/checkins/answer", {"token": self.token(), "checkin": checkin, "why": why}
                )
                self.assertEqual(answer.status_code, status)
                self.assertIn(html.escape(line), answer.text)
                self.assertIn('<a href="/checkins">Back to my questions</a>', answer.text)
                self.assertEqual(self.state(checkin), "waiting")

    def test_nothing_to_add_clears_a_nudge_or_a_follow_up(self):
        nudge = self.quiet.add_nudge(NOW - timedelta(hours=1))
        after = self.quiet.add("ask_after_event", "planner_event", "pk_1", NOW - timedelta(hours=2))
        for checkin in (nudge, after):
            answer = self.post("/checkins/nothing", {"token": self.token(), "checkin": checkin})
            self.assertEqual(answer.headers["location"], "/checkins?said=cleared")
            self.assertEqual(self.quiet.get(checkin)[3], "answered")
        self.assertIsNotNone(self.quiet.last_answer())  # an answer ends a quiet stretch

    def test_answering_twice_or_the_wrong_way_changes_nothing_more(self):
        checkin = self.line_question()
        self.post("/checkins/answer", {"token": self.token(), "checkin": checkin, "why": ""})
        again = self.post("/checkins/answer", {"token": self.token_any(), "checkin": checkin, "why": "late"})
        self.assertEqual(again.headers["location"], "/checkins?said=changed")
        other = self.line_question("Groceries")
        wrong = self.post(
            "/checkins/nothing", {"token": self.token(), "checkin": other}
        )  # a reason is asked for
        self.assertEqual(wrong.headers["location"], "/checkins?said=changed")
        self.assertEqual(self.state(other), "waiting")
        gone = self.post("/checkins/nothing", {"token": self.token(), "checkin": "c_" + "0" * 20})
        self.assertEqual(gone.headers["location"], "/checkins?said=changed")

    def test_a_question_booked_ahead_or_a_reason_that_wont_fit_changes_nothing(self):
        later = self.quiet.add("ask_after_event", "planner_event", "pk_1", NOW + timedelta(days=3))
        ahead = self.post("/checkins/nothing", {"token": self.token_any(), "checkin": later})
        self.assertEqual(ahead.headers["location"], "/checkins?said=changed")
        self.assertEqual(self.state(later), "waiting")
        checkin = self.line_question()
        with mock.patch.object(
            owner.correcting, "answer", side_effect=owner.correcting.NotAnAnswer("a reason out of shape")
        ):
            odd = self.post("/checkins/answer", {"token": self.token(), "checkin": checkin, "why": "fine"})
        self.assertEqual(odd.status_code, 400)
        self.assertIn(html.escape(fleur.CHECKIN_ODD), odd.text)
        self.assertEqual(self.state(checkin), "waiting")

    def token_any(self) -> str:
        """A good token when nothing waits: the memory page's form mints the same kind."""
        self.quiet.add_nudge(NOW)
        return self.token()


class AnotherSite(Case):
    def test_anything_but_her_own_page_changes_nothing(self):
        checkin = self.line_question()
        good = {"token": self.token(), "checkin": checkin, "why": "fine"}
        tries = {
            "another origin": (good, self.form | {"Origin": "https://evil.example"}, 403),
            "no origin": (good, {k: v for k, v in self.form.items() if k != "Origin"}, 403),
            "cross-site": (good, self.form | {"Sec-Fetch-Site": "cross-site"}, 403),
            "json": (good, self.form | {"Content-Type": "application/json"}, 400),
            "no token": ({"checkin": checkin, "why": "fine"}, None, 400),
            "a made-up token": (good | {"token": "A" * 43}, None, 403),
            "an extra field": (good | {"line": "Rent"}, None, 400),
            "not an ID": (good | {"checkin": "Transport"}, None, 400),
        }
        for why, (fields, headers, status) in tries.items():
            with self.subTest(why=why):
                self.assertEqual(self.post("/checkins/answer", fields, headers).status_code, status)
                self.assertEqual(self.state(checkin), "waiting")
        nothing = {"token": self.token(), "checkin": checkin}
        self.assertEqual(
            self.post(
                "/checkins/nothing", nothing, self.form | {"Origin": "https://evil.example"}
            ).status_code,
            403,
        )
        big = urlencode({"token": self.token(), "checkin": checkin, "why": "é" * 200})
        self.assertEqual(
            self.client.post("/checkins/answer", content=big, headers=self.form).status_code, 400
        )

    def test_a_token_is_good_once(self):
        checkin = self.line_question()
        token = self.token()
        self.post("/checkins/answer", {"token": token, "checkin": checkin, "why": ""})
        other = self.line_question("Groceries")
        self.assertEqual(
            self.post("/checkins/answer", {"token": token, "checkin": other, "why": ""}).status_code, 403
        )
        self.assertEqual(self.state(other), "waiting")


if __name__ == "__main__":
    unittest.main()
