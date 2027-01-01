"""The waitlist on the public site (services/public.py, infrastructure/db/waitlist.py): it keeps an email and when it
joined, once, gives the same answer for an email it has and one it hasn't, keeps nothing a program sent, and holds
back a flood, a page of another site and a full list."""

import logging
import shutil
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from hindsent.core.settings import Settings
from hindsent.infrastructure.db import waitlist as W
from hindsent.services import public
from hindsent.services.public import app

JSON = {"Content-Type": "application/json"}


class Waitlist(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.folder)
        self.site = TestClient(app(Settings(data_dir=self.folder, site_dir=self.folder / "none")))
        self.book = self.site.app.state.waitlist

    def join(self, body, headers=None, who="203.0.113.7"):
        return self.site.post(
            "/api/v1/waitlist", json=body, headers={"fly-client-ip": who, **(headers or {})}
        )

    def test_it_keeps_an_email_once_with_the_same_answer(self):
        first = self.join({"email": "  Andi@Example.com "})
        again = self.join({"email": "andi@example.com"})
        self.assertEqual((first.status_code, first.json()), (200, {"joined": True}))
        self.assertEqual((again.status_code, again.json()), (200, {"joined": True}))
        self.assertEqual([e for e, _ in self.book.everyone()], ["andi@example.com"])

    def test_only_the_email_and_its_time_are_kept_and_only_its_user_can_open_them(self):
        self.join({"email": "andi@example.com"})
        path = W.waitlist_db(self.folder)
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(path.parent.stat().st_mode & 0o777, 0o700)
        with self.book.engine.connect() as db:
            self.assertEqual(
                [r[1] for r in db.exec_driver_sql("PRAGMA table_info(waitlist)")], ["email", "joined_at"]
            )

    def test_text_that_isnt_an_address_is_refused(self):
        for bad in ("andi", "andi@", "@example.com", "a b@example.com", "andi@example", "<x>@example.com",
                    "andi@exa_mple.com", "x" * 250 + "@example.com", "an\x00di@example.com"):  # fmt: skip
            with self.subTest(bad=bad):
                self.assertIn(self.join({"email": bad}, who=bad).status_code, (400, 422))
        self.assertEqual(self.book.count(), 0)

    def test_a_program_that_fills_the_hidden_field_gets_a_yes_and_nothing_is_kept(self):
        answer = self.join({"email": "bot@example.com", "website": "http://spam.example"})
        self.assertEqual((answer.status_code, answer.json()), (200, {"joined": True}))
        self.assertEqual(self.book.count(), 0)

    def test_another_site_or_another_shape_is_refused(self):
        cross = self.join({"email": "andi@example.com"}, {"sec-fetch-site": "cross-site"})
        self.assertEqual(cross.status_code, 403)
        plain = self.site.post("/api/v1/waitlist", content='{"email":"andi@example.com"}',
                               headers={"Content-Type": "text/plain"})  # fmt: skip
        self.assertIn(plain.status_code, (415, 422))
        extra = self.join({"email": "andi@example.com", "name": "Andi"})
        self.assertEqual(extra.status_code, 422)
        self.assertEqual(self.site.get("/api/v1/waitlist").status_code, 405)
        self.assertEqual(self.book.count(), 0)

    def test_one_visitor_may_try_a_few_times_an_hour(self):
        for n in range(public.WAIT_A_VISITOR):
            self.assertEqual(self.join({"email": f"a{n}@example.com"}).status_code, 200)
        self.assertEqual(self.join({"email": "late@example.com"}).status_code, 429)
        self.assertEqual(self.join({"email": "other@example.com"}, who="198.51.100.9").status_code, 200)

    def test_tries_are_forgotten_as_their_hour_passes(self):
        now = [0.0]
        tries = public.Tries(clock=lambda: now[0])
        for _ in range(public.WAIT_A_VISITOR):
            self.assertTrue(tries.allow("a"))
        self.assertFalse(tries.allow("a"))
        now[0] = public.HOUR + 1
        self.assertTrue(tries.allow("a"))
        self.assertEqual(set(tries.by), {"a"})

    def test_a_full_list_says_so(self):
        self.addCleanup(setattr, public, "WAIT_MOST", public.WAIT_MOST)
        public.WAIT_MOST = 1
        self.assertEqual(self.join({"email": "a@example.com"}).status_code, 200)
        self.assertEqual(self.join({"email": "b@example.com"}, who="198.51.100.9").status_code, 507)
        self.assertEqual(self.book.count(), 1)

    def test_no_email_reaches_a_log(self):
        with self.assertLogs(level=logging.DEBUG) as seen:
            logging.getLogger("probe").debug("start")
            self.join({"email": "andi@example.com"})
            self.join({"email": "bad address"})
        self.assertFalse(any("andi@" in line or "bad address" in line for line in seen.output))

    def test_pim_can_count_list_and_take_one_off(self):
        from hindsent.services import waitlist as cli

        self.join({"email": "andi@example.com"})
        self.assertEqual(cli.main(["--data-dir", str(self.folder), "remove", "ANDI@example.com"]), 0)
        self.assertEqual(self.book.count(), 0)


class Copy(unittest.TestCase):
    def test_the_morning_copy_is_served_in_place_of_the_built_one(self):
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder)
        site, copy = folder / "site", folder / "copy"
        (site / "try").mkdir(parents=True)
        (site / "try" / "index.html").write_text("built")
        (site / "index.html").write_text("front")
        copy.mkdir()
        (copy / "index.html").write_text("morning")
        with_copy = TestClient(app(Settings(data_dir=folder, site_dir=site, public_copy=copy)))
        without = TestClient(app(Settings(data_dir=folder, site_dir=site)))
        self.assertEqual(with_copy.get("/try/").text, "morning")
        self.assertEqual(without.get("/try/").text, "built")
        self.assertEqual(with_copy.get("/").text, "front")
        self.assertIn("default-src 'none'", with_copy.get("/try/").headers["content-security-policy"])


if __name__ == "__main__":
    unittest.main()
