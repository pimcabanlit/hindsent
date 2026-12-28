"""The changes page on her own site (build plan, Phase 8, task 3): the proposal waiting with its yes, what became of each
yes with its undo, and her log by day, each with its undo. Her site only writes a job, and the worker does the work.
A yes needs the page's fingerprint, and every form the same cross-site check as the memory page's (safety promise
17): another origin, no origin, a cross-site request, a token used twice or made up, and an old fingerprint each
change nothing. Against a fake Sheets, with invented lines. No network."""

import re
import shutil
import tempfile
import unittest
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from urllib.parse import urlencode

from fastapi.testclient import TestClient

from hindsent.core.settings import Settings
from hindsent.domain import fleur
from hindsent.domain.logbook import LogRow
from hindsent.domain.standing import Change, Changes
from hindsent.infrastructure.db.engine import open_db
from hindsent.infrastructure.db.owner.migrate import owner_db, upgrade_owner
from hindsent.infrastructure.db.owner.repository import Approvals, FormTokens, LogWrites
from hindsent.infrastructure.mail import LogWriter, PlanWriter, SheetSettings
from hindsent.services import apply as applying
from hindsent.services import logbook as log_service
from hindsent.services import owner, worker

from .fake_sheets import BUDGET, FakeSheets

SITE = "https://fleur-test.sprites.app"
TOKEN = re.compile(r'name="token" value="([A-Za-z0-9_-]{43})"')
HOSTILE = "<script>alert(1)</script> & 'Gifts'"
TAB = "Recurring Allocations"


class Site(unittest.TestCase):
    def setUp(self):
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder)
        self.path = owner_db(Settings(data_dir=folder).data_dir)
        upgrade_owner(self.path)
        self.engine = open_db(self.path)
        self.addCleanup(self.engine.dispose)
        self.book = Approvals(self.engine)
        self.now = datetime.now(UTC)
        self.sheets = FakeSheets()
        self.sheets.tabs[TAB] = [["Line", "Amount", "Type"], ["Pay", 30000, ""], ["Groceries", 6000, "Need"],
                                 [HOSTILE, 3000, "Want"]]  # fmt: skip
        settings = SheetSettings(
            _env_file=None, connector="custom_api/x", account_id="ca_s", user_id="u", budget_id=BUDGET
        )
        self.writers = worker.Writers(
            lambda: PlanWriter(settings, self.sheets.send, self.sheets.slept.append),
            lambda: LogWriter(settings, self.sheets.send, self.sheets.slept.append),
        )
        config = owner.OwnerSettings(_env_file=None, site=SITE, public_key=folder / "none.txt")
        self.client = TestClient(owner.app(config, folder), follow_redirects=False)
        self.form = {"Origin": SITE, "Sec-Fetch-Site": "same-origin",
                     "Content-Type": "application/x-www-form-urlencoded"}  # fmt: skip

    def propose(self):
        given = Changes(changes=[Change(line=HOSTILE, monthly="4500")])
        return self.book.get(
            applying.propose(self.engine, self.writers.plan(), given, "asked:owner", self.now)
        )

    def page(self, path="/changes"):
        answer = self.client.get(path)
        self.assertEqual(answer.status_code, 200, path)
        return answer

    def token(self, path="/changes") -> str:
        return TOKEN.search(self.page(path).text).group(1)

    def post(self, path, fields, headers=None):
        return self.client.post(
            path, content=urlencode(fields), headers=self.form if headers is None else headers
        )

    def look(self):
        return worker.once(self.path, self.engine, self.writers)


class Approve(Site):
    def test_the_proposal_waits_with_its_yes_and_the_worker_applies_it(self):
        p = self.propose()
        page = self.page().text
        self.assertIn(fleur.CHANGES_WAITING, page)
        self.assertIn(f'value="{p.fingerprint}"', page)
        self.assertIn("&lt;script&gt;", page)  # the line's name is text, never HTML
        self.assertNotIn("<script>", page)
        self.assertIn(fleur.change_button(1), page)
        answer = self.post(
            "/changes/approve", {"token": self.token(), "proposal": p.id, "fingerprint": p.fingerprint}
        )
        self.assertEqual((answer.status_code, answer.headers["location"]), (303, "/changes?said=approved"))
        self.assertEqual(self.sheets.tabs[TAB][3][1], 3000)  # her site wrote a job, and nothing else
        self.assertIn(fleur.CHANGES_ON_ITS_WAY.replace("'", "&#x27;"), self.page().text)
        self.assertEqual([w for _, _, w in self.look()], ["applied"])
        self.assertEqual(self.sheets.tabs[TAB][3][1], 4500)
        page = self.page().text
        self.assertIn(fleur.change_applied(1, self.now.astimezone(owner.MANILA).date()), page)
        # and its undo, through the worker
        answer = self.post(
            "/changes/undo", {"token": self.token(), "approval": self.book.approval_of(p.id).id}
        )
        self.assertEqual(answer.headers["location"], "/changes?said=undoing")
        self.look()
        self.assertEqual(self.sheets.tabs[TAB][3][1], 3000)
        self.assertIn(fleur.change_undone(1, 0), self.page().text)

    def test_not_now_leaves_the_plan(self):
        p = self.propose()
        answer = self.post(
            "/changes/decline", {"token": self.token(), "proposal": p.id, "fingerprint": p.fingerprint}
        )
        self.assertEqual(answer.headers["location"], "/changes?said=declined")
        self.assertEqual((self.book.get(p.id).state, self.book.next_job()), ("declined", None))

    def test_a_yes_on_a_page_shown_before_the_proposal_changed_changes_nothing(self):
        old = self.propose()
        token = self.token()
        self.propose()  # a newer one replaced it while the page was open
        answer = self.post(
            "/changes/approve", {"token": token, "proposal": old.id, "fingerprint": old.fingerprint}
        )
        self.assertEqual(answer.headers["location"], "/changes?said=changed")
        self.assertIsNone(self.book.next_job())

    def test_a_yes_from_anywhere_but_her_page_changes_nothing(self):
        p = self.propose()
        fields = lambda: {"token": self.token(), "proposal": p.id, "fingerprint": p.fingerprint}
        kind = {"Content-Type": "application/x-www-form-urlencoded"}
        for name, headers, body, status in (
            ("another origin", {**self.form, "Origin": "https://example.com"}, fields(), 403),
            ("no origin", kind, fields(), 403),
            ("Origin: null", {**self.form, "Origin": "null"}, fields(), 403),
            ("a cross-site request", {**self.form, "Sec-Fetch-Site": "cross-site"}, fields(), 403),
            ("a made-up token", self.form, {**fields(), "token": "A" * 43}, 403),
            ("no token", self.form, {"proposal": p.id, "fingerprint": p.fingerprint}, 400),
            ("a field too many", self.form, {**fields(), "extra": "1"}, 400),
            ("JSON", {**self.form, "Content-Type": "application/json"}, fields(), 400),
            ("another fingerprint", self.form, {**fields(), "fingerprint": "0" * 64}, 303),
            ("a fingerprint out of shape", self.form, {**fields(), "fingerprint": "x"}, 400),
        ):
            with self.subTest(name):
                answer = self.post("/changes/approve", body, headers)
                self.assertEqual(answer.status_code, status)
                self.assertEqual((self.book.get(p.id).state, self.book.next_job()), ("waiting", None))

    def test_a_token_works_once(self):
        p = self.propose()
        token = self.token()
        fields = {"token": token, "proposal": p.id, "fingerprint": p.fingerprint}
        self.assertEqual(self.post("/changes/decline", fields).status_code, 303)
        self.assertEqual(self.post("/changes/approve", fields).status_code, 403)
        self.assertIsNone(self.book.next_job())

    def test_the_page_refuses_to_be_framed_or_loaded_by_another_site(self):
        self.propose()
        answer = self.client.get("/changes")
        self.assertIn("frame-ancestors 'none'", answer.headers["content-security-policy"])
        self.assertIn("form-action 'self'", answer.headers["content-security-policy"])
        self.assertEqual(self.client.get("/changes", headers={"Sec-Fetch-Dest": "image"}).status_code, 403)
        self.assertEqual(self.client.get("/changes", headers={"Sec-Fetch-Dest": "iframe"}).status_code, 403)


class UndoADay(Site):
    def test_a_day_is_asked_once_more_then_undone_by_the_worker(self):
        rows = [LogRow(date(2026, 12, 27), f"Kalapati Cafe {i}", "Flat white", Decimal("185.00"), "PHP",
                       Decimal("185.00"), "Eating out", f"19b2c3d4e5f6{i:04d}") for i in (1, 2)]  # fmt: skip
        log_service.write(rows, self.writers.log(), LogWrites(self.engine), self.now)
        day = self.now.astimezone(owner.MANILA).date()
        page = self.page().text
        self.assertIn(fleur.log_day(day, 2), page)
        ask = self.page(f"/changes/undo-day?day={day.isoformat()}").text
        self.assertIn(fleur.undo_day_ask(day, 2).replace("'", "&#x27;"), ask)
        token = TOKEN.search(ask).group(1)
        other = {**self.form, "Origin": "https://example.com"}
        self.assertEqual(self.post("/changes/undo-day", {"token": token, "day": day.isoformat()}, other).status_code,
                         403)  # fmt: skip
        self.assertIsNone(self.book.next_job())
        answer = self.post("/changes/undo-day", {"token": token, "day": day.isoformat()})
        self.assertEqual(answer.headers["location"], "/changes?said=undoing_day")
        self.assertIn(fleur.CHANGES_UNDOING_DAY.replace("'", "&#x27;"), self.page().text)
        self.look()
        self.assertEqual([r for r in self.sheets.tabs["Fleur"][1:] if any(c != "" for c in r)], [])
        self.assertIn(fleur.CHANGES_LOG_NONE.replace("'", "&#x27;"), self.page().text)

    def test_a_day_with_nothing_of_hers_or_out_of_shape_changes_nothing(self):
        old = (self.now - timedelta(days=30)).astimezone(owner.MANILA).date().isoformat()
        for day in (old, "2026-13-01", "today"):
            with self.subTest(day):
                self.assertEqual(self.client.get(f"/changes/undo-day?day={day}").headers["location"],
                                 "/changes?said=changed")  # fmt: skip
        token = FormTokens(self.engine).make("memory", datetime.now(UTC))
        answer = self.post("/changes/undo-day", {"token": token, "day": old})
        self.assertEqual(answer.headers["location"], "/changes?said=changed")
        self.assertIsNone(self.book.next_job())


if __name__ == "__main__":
    unittest.main()
