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
        self.assertLess(page.index("Dec 28"), page.index("Dec 27"))  # the newest first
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
        self.assertEqual(first.count("<li>"), 100 + len(owner.PAGES))
        self.assertIn('<a href="/diary?page=2">Older</a>', first)
        second = self.page("/diary?page=2")
        self.assertEqual(second.count("<li>"), 50 + len(owner.PAGES))
        self.assertIn('<a href="/diary?page=1">Newer</a>', second)
        for bad in ("3", "0", "x", "-1", "99999"):
            self.assertEqual(self.client.get("/diary", params={"page": bad}).status_code, 404, bad)

    def test_it_holds_no_script_no_form_and_sits_in_no_frame(self):
        self.write(counts={"tasks": 1})
        answer = self.client.get("/diary")
        self.assertEqual(answer.headers["content-security-policy"], owner.MEMORY)
        self.assertNotIn("<script", answer.text)
        self.assertNotIn("<form", answer.text)
        for dest in ("image", "iframe", "script"):
            self.assertEqual(self.client.get("/diary", headers={"Sec-Fetch-Dest": dest}).status_code, 403)


if __name__ == "__main__":
    unittest.main()
