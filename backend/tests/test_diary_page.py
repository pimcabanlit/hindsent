"""Her diary page (build plan, Phase 6, task 1): every line of the trace, by Manila day, in counts and names of our
code, never content. No network."""

import html
import re
import shutil
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path

from fastapi.testclient import TestClient

from hindsent.core.settings import Settings
from hindsent.domain import fleur
from hindsent.infrastructure.db.engine import open_db
from hindsent.infrastructure.db.owner.migrate import owner_db, upgrade_owner
from hindsent.infrastructure.db.owner.repository import Diary, DiaryLine
from hindsent.services import owner

SITE = "https://fleur-test.sprites.app"
SEVEN = datetime(2026, 12, 27, 23, tzinfo=UTC)  # Dec 28, 7:00 Manila


class Case(unittest.TestCase):
    def setUp(self):
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder)
        path = owner_db(Settings(data_dir=folder).data_dir)
        upgrade_owner(path)
        self.engine = open_db(path)
        self.addCleanup(self.engine.dispose)
        self.diary = Diary(self.engine)
        config = owner.OwnerSettings(_env_file=None, site=SITE, public_key=folder / "none.txt")
        self.client = TestClient(owner.app(config, folder), follow_redirects=False)

    def write(self, at=SEVEN, event="wake_up", outcome="done", **fields):
        self.diary.write(DiaryLine(at=at, event=event, started_by=fields.pop("started_by", "automation"),
                                   outcome=outcome, **fields))  # fmt: skip

    def page(self, path="/diary"):
        answer = self.client.get(path)
        self.assertEqual(answer.status_code, 200, path)
        return answer.text


class ThePage(Case):
    def test_before_any_run_it_says_so(self):
        page = self.page()
        self.assertIn(html.escape(fleur.DIARY_EMPTY), page)
        self.assertIn('<span aria-current="page">My diary</span>', page)
        self.assertEqual(len(re.findall(r"<h1>", page)), 1)

    def test_each_line_by_day_with_what_started_it_its_counts_and_its_cost(self):
        self.write(counts={"mail_new": 4, "rows_written": 3, "tasks": 1, "sheet_calls": 7}, job_id="j_1")
        self.write(SEVEN - timedelta(minutes=2), "task", counts={"receipts": 4}, tokens_in=12_345, tokens_out=678,
                   cost=55_000, job_id="j_1")  # fmt: skip
        self.write(SEVEN - timedelta(days=1), outcome="nothing_to_do")
        self.write(SEVEN - timedelta(days=1, minutes=1), "dream", "couldnt_finish", started_by="owner",
                   counts={"dream_failed": 1})  # fmt: skip
        page = self.page()
        self.assertIn('<h2 id="d0">Monday, Dec 28</h2>', page)
        self.assertIn('<h2 id="d1">Sunday, Dec 27</h2>', page)
        days = page.split('id="page"', 1)[
            1
        ]  # past the side column, whose runs say "Yesterday" or a date by today
        self.assertLess(days.index("Dec 28"), days.index("Dec 27"))  # the newest first
        self.assertIn("7:00 AM · My daily run, on its schedule: done.", page)
        self.assertIn("4 new emails, 3 expenses logged, 1 task.", page)
        self.assertIn("6:58 AM · A task on a fork, on its schedule: done.", page)
        self.assertIn("4 receipts.", page)
        self.assertIn("$0.06, 12,345 tokens in and 678 out.", page)
        self.assertIn("7:00 AM · My daily run, on its schedule: nothing needed you.", page)
        self.assertIn("6:59 AM · Dreaming, by you: couldn&#x27;t finish.", page)
        self.assertIn("<dt>sheet_calls</dt><dd>7</dd>", page)  # every count, folded away

    def test_a_hundred_lines_a_page(self):
        for n in range(150):
            self.write(SEVEN - timedelta(minutes=n), counts={"tasks": n})
        first = self.page()
        self.assertEqual(first.count("<li>"), 100 + len(owner.SIDE_PAGES))  # and her pages at the side
        self.assertIn('<a href="/diary?page=2">Older</a>', first)
        second = self.page("/diary?page=2")
        self.assertEqual(second.count("<li>"), 50 + len(owner.SIDE_PAGES))
        self.assertIn('<a href="/diary?page=1">Newer</a>', second)
        for bad in ("3", "0", "x", "-1", "99999"):
            self.assertEqual(self.client.get("/diary", params={"page": bad}).status_code, 404, bad)

    def test_it_holds_only_her_own_script_no_form_and_sits_in_no_frame(self):
        self.write(counts={"tasks": 1})
        answer = self.client.get("/diary")
        self.assertEqual(answer.headers["content-security-policy"], owner.MEMORY)
        self.assertEqual(
            re.findall(r"<script[^>]*>", answer.text), [f'<script src="{owner.asset("/site.js")}">']
        )  # her site's own script alone, which folds her side column
        self.assertNotIn("<form", answer.text)
        for dest in ("image", "iframe", "script"):
            self.assertEqual(self.client.get("/diary", headers={"Sec-Fetch-Dest": dest}).status_code, 403)


class OneRunStepByStep(Case):
    """Build plan, Phase 7, task 1: one wake-up can be followed step by step from the diary."""

    def run_of(self, job="j_0123456789abcdef0123"):
        self.write(SEVEN, "step", "started", job_id=job, counts={"step_mail": 1})
        self.write(SEVEN, "tool_call", job_id=job, counts={"tool_gmail_fetch_emails": 1, "status": 200,
                                                             "bytes_in": 3_072, "ms": 140})  # fmt: skip
        self.write(
            SEVEN,
            "model_call",
            job_id=job,
            counts={"step": 2, "stop_tool_use": 1, "tool_uses": 1, "ms": 830},
            ids=["hindsent-rehearsal-fork-1", "claude-opus-5-6"],
            tokens_in=700,
            tokens_out=100,
            cost=10_000,
        )
        self.write(
            SEVEN, "tool_call", "refused", job_id=job, counts={"tool_hand_in": 1, "on_fork": 1, "step": 2}
        )
        self.write(SEVEN, "checkin", "asked", job_id=job, counts={"nudge": 1}, ids=["c_1"])
        self.write(SEVEN + timedelta(minutes=1), job_id=job, counts={"mail_new": 4})
        return job

    def test_the_diary_keeps_a_runs_steps_and_calls_on_the_runs_own_page(self):
        job = self.run_of()
        page = self.page()
        self.assertIn("7:01 AM · My daily run, on its schedule: done.", page)
        self.assertIn("A question for you, on its schedule: asked.", page)
        for detail in ("A step of my run", "A tool call", "A call to Claude"):
            self.assertNotIn(detail, page)
        self.assertIn(f'<a href="/diary/run?job={job}">{fleur.DIARY_FOLLOW}</a>', page)

    def test_the_runs_page_in_the_order_it_was_written(self):
        job = self.run_of()
        page = self.page(f"/diary/run?job={job}")
        said = [
            "7:00 AM · A step of my run: started.", "Reading your mail.",
            "7:00 AM · A tool call: done.", "gmail_fetch_emails: answered 200, 3,072 bytes back, 140 ms.",
            "7:00 AM · A call to Claude: done.", "Step 2, stopped for tool_use, 1 tool call, 830 ms.",
            "$0.01, 700 tokens in and 100 out.", "7:00 AM · A tool call: refused.", "hand_in, on a fork, step 2.",
            "7:00 AM · A question for you, on its schedule: asked.", "nudge.",
            "7:01 AM · My daily run, on its schedule: done.",
        ]  # fmt: skip
        places = [page.index(html.escape(s)) for s in said]
        self.assertEqual(places, sorted(places))
        self.assertIn(f"<h1>{fleur.DIARY_RUN_TITLE}</h1>", page)
        self.assertEqual(len(re.findall(r"<h1>", page)), 1)
        self.assertIn(f'<a href="/diary">{fleur.DIARY_BACK}</a>', page)
        self.assertNotIn(fleur.DIARY_FOLLOW, page)
        self.assertEqual(
            re.findall(r"<script[^>]*>", page), [f'<script src="{owner.asset("/site.js")}">']
        )  # her site's own script alone, which folds her side column

    def test_a_run_with_no_lines_or_a_job_that_cant_be_one_is_not_found(self):
        self.run_of()
        for job in ("j_ffffffffffffffffffff", "", "a b", "x" * 81, "<script>", "andi@example.com"):
            self.assertEqual(self.client.get("/diary/run", params={"job": job}).status_code, 404, job)
        answer = self.client.get(
            "/diary/run", params={"job": "j_0123456789abcdef0123"}, headers={"Sec-Fetch-Dest": "iframe"}
        )
        self.assertEqual(answer.status_code, 403)


if __name__ == "__main__":
    unittest.main()
