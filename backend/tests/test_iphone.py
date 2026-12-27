"""The iPhone web app (build plan, Phase 6, task 3). Done when: the note arrives at 8:00 Manila, a tap opens what it's
about, and turning notifications off stops them. It keeps no data on the phone beyond the page it shows.

Here: the off switch on her site and the 8:00 sender after it, the page a tap opens, and what her site lets a phone
keep. The page's own script and helper are tested with the browser faked in `tests/iphone.test.mjs`. A stand-in for
Apple's push service, no network.
"""

import json
import re
import shutil
import tempfile
import unittest
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from hindsent.domain import brief as brief_
from hindsent.domain.brief import Ask, Brief, Coming
from hindsent.infrastructure import push
from hindsent.infrastructure.db.engine import open_db
from hindsent.infrastructure.db.owner.migrate import owner_db, upgrade_owner
from hindsent.infrastructure.db.owner.repository import Briefs, Checkins, PushSubscriptions
from hindsent.infrastructure.db.owner.tables import PushSubscriptionRow
from hindsent.services import note, owner

from .test_note import PHONE, RFC, Apple, decrypt

SITE = "https://fleur-test.sprites.app"
EIGHT = datetime(2026, 12, 28, 0, 0, tzinfo=UTC)  # 8:00 Manila
FILES = Path(owner.__file__).with_name("owner_files")


def code(name: str) -> str:
    """A script of the phone's without its comments, which may name what it doesn't do."""
    return re.sub(r"(^|\s)//[^\n]*", r"\1", (FILES / name).read_text())


class Case(unittest.TestCase):
    def setUp(self):
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder)
        self.path = owner_db(folder)
        upgrade_owner(self.path)
        self.engine = open_db(self.path)
        self.addCleanup(self.engine.dispose)
        key = folder / "public.txt"
        key.write_text(push.public_key(ec.generate_private_key(ec.SECP256R1())) + "\n")
        self.api = owner.app(owner.OwnerSettings(_env_file=None, site=SITE, public_key=key), folder)
        self.client = TestClient(self.api)
        self.page = {"Origin": SITE, "Sec-Fetch-Site": "same-origin", "Content-Type": "application/json"}
        self.key, self.apple = ec.generate_private_key(ec.SECP256R1()), Apple()

    def send(self, at=EIGHT):
        return note.send(self.engine, push.Pusher(self.key, self.apple, lambda: at.timestamp()), at)

    def sign_up(self, endpoint=PHONE):
        body = json.dumps({"endpoint": endpoint, "expirationTime": None,
                           "keys": {"p256dh": RFC["p256dh"], "auth": RFC["auth"]}})  # fmt: skip
        return self.client.post("/push/subscribe", content=body, headers=self.page)

    def turn_off(self, body=None, headers=None):
        content = json.dumps({"endpoint": PHONE}) if body is None else body
        return self.client.post(
            "/push/unsubscribe", content=content, headers=self.page if headers is None else headers
        )

    def rows(self) -> int:
        with self.engine.connect() as db:
            return db.execute(select(func.count()).select_from(PushSubscriptionRow)).scalar_one()


class TurningNotesOff(Case):
    def test_turning_notifications_off_stops_them(self):
        self.assertEqual(self.sign_up().status_code, 204)
        self.assertEqual(self.send(), ("done", {"phones": 1, "pushed": 1, "push_failed": 0, "phones_gone": 0,
                                               "no_answer": 0, "no_run": 1}))  # fmt: skip
        self.assertEqual(self.turn_off().status_code, 204)
        self.assertEqual(self.rows(), 0)  # the address and its keys are deleted, not set aside
        outcome, counts = self.send(EIGHT + timedelta(days=1))
        self.assertEqual((outcome, counts["phones"], counts["pushed"]), ("nothing_to_do", 0, 0))
        self.assertEqual(len(self.apple.sent), 1)  # only the note before the switch

    def test_only_that_phone_stops(self):
        self.sign_up()
        self.sign_up(PHONE + "2")
        self.turn_off()
        self.assertEqual([p.endpoint for p in PushSubscriptions(self.engine).active()], [PHONE + "2"])
        self.send()
        self.assertEqual([url for url, _, _ in self.apple.sent], [PHONE + "2"])

    def test_turning_on_again_starts_them_again(self):
        self.sign_up()
        self.turn_off()
        self.sign_up()
        self.assertEqual(self.send()[1]["pushed"], 1)

    def test_it_always_finishes_turning_off(self):
        """Twice, a phone never signed up, one Apple said is gone, one put aside by a sixth: each answers done and
        leaves no row, so the phone can always drop its own address after."""
        self.assertEqual(self.turn_off().status_code, 204)
        self.sign_up()
        self.apple.statuses = [410]
        self.send()
        self.assertEqual(self.turn_off().status_code, 204)
        self.assertEqual(self.turn_off().status_code, 204)
        phones = PushSubscriptions(self.engine)
        for n in range(6):
            phones.add(f"{PHONE}{n}", RFC["p256dh"], RFC["auth"], EIGHT + timedelta(minutes=n))
        self.assertEqual(self.turn_off(json.dumps({"endpoint": f"{PHONE}0"})).status_code, 204)
        self.assertEqual(self.rows(), 5)

    def test_only_her_page_may_turn_a_phone_off(self):
        self.sign_up()
        good = json.dumps({"endpoint": PHONE})
        tries = {
            "another site": (good, self.page | {"Origin": "https://evil.example"}, 403),
            "no origin": (good, {"Content-Type": "application/json"}, 403),
            "from another site's page": (good, self.page | {"Sec-Fetch-Site": "cross-site"}, 403),
            "a form": (good, self.page | {"Content-Type": "application/x-www-form-urlencoded"}, 400),
            "another push service": (json.dumps({"endpoint": "https://fcm.googleapis.com/fcm/send/abcdefghijklmnop"}),
                                     self.page, 400),
            "plain http": (json.dumps({"endpoint": PHONE.replace("https", "http")}), self.page, 400),
            "more than the address": (json.dumps({"endpoint": PHONE, "all": True}), self.page, 400),
            "a list": (json.dumps([PHONE]), self.page, 400),
            "no address": ("{}", self.page, 400),
            "too big": (json.dumps({"endpoint": PHONE + "x" * 5000}), self.page, 400),
            "not JSON": ("endpoint=x", self.page, 400),
            "a wildcard": (json.dumps({"endpoint": "https://web.push.apple.com/%"}), self.page, 400),
        }  # fmt: skip
        for why, (body, headers, status) in tries.items():
            with self.subTest(why):
                self.assertEqual(self.turn_off(body, headers).status_code, status)
        self.assertEqual(PushSubscriptions(self.engine).count(), 1)

    def test_the_page_has_the_switch(self):
        page = self.client.get("/iphone").text
        self.assertIn(
            '<button id="off" class="quiet" type="button" hidden>Turn notifications off</button>', page
        )
        self.assertIn("Turning notifications off here deletes it, so no note can come.", page)
        self.assertNotIn('id="off"', self.client.get("/panel").text)


QUESTION = "c_0123456789abcdef0123"
DAY = date(2026, 12, 28)


class ATapOpensWhatItsAbout(Case):
    def test_each_kind_of_morning(self):
        coming = (Coming("Trip", DAY, DAY, None, "none"),)
        mornings = [
            ("/checkins#" + QUESTION, Brief(DAY, logged=2, looked_ahead=True, coming=1, coming_named=coming, asks=2,
                                            asks_named=(Ask("bad id", "after"), Ask(QUESTION, "after")))),
            ("/checkins", Brief(DAY, asks=1, nudge_days=3)),  # a nudge the note doesn't name
            ("/coming", Brief(DAY, logged=2, looked_ahead=True, coming=1, coming_named=coming)),
            ("/diary", Brief(DAY, outcome="couldnt_finish", trouble="sheets", logged=1)),
            ("/budget", Brief(DAY, logged=3, centavos=120_000)),
            ("/iphone?from=note", Brief(DAY)),
        ]  # fmt: skip
        for url, b in mornings:
            with self.subTest(url):
                self.assertEqual(brief_.tap(b), url)
                self.assertRegex(brief_.tap(b), push.PAGE)

    def test_every_page_it_opens_is_one_of_hers(self):
        pages = {address for address, _ in owner.PAGES} | {"/iphone"}
        for url in (brief_.NOTE_PAGE, brief_.CHECKINS, brief_.COMING, brief_.BUDGET, brief_.DIARY):
            with self.subTest(url):
                self.assertIn(url.split("?")[0], pages)
                self.assertEqual(self.client.get(url).status_code, 200)
        self.assertEqual(brief_.CHECKIN_ID.pattern, owner.CHECKIN_ID.pattern)

    def test_the_note_carries_the_page_to_the_phone(self):
        self.sign_up()
        asked = Checkins(self.engine).add(
            "ask_after_event", "planner_event", "pk_1", EIGHT - timedelta(hours=1)
        )
        b = Brief(DAY, asks=1, asks_named=(Ask(asked, "after"),))
        Briefs(self.engine).keep(DAY, EIGHT, **b.fields())
        self.assertEqual(self.send()[0], "done")
        sent = json.loads(decrypt(self.apple.sent[0][1], RFC["phone_private"], RFC["auth"]))
        self.assertEqual(
            sent["url"], "/checkins#" + asked
        )  # a question still waiting at 8:00 (Phase 6, task 5)

    def test_the_sender_sends_no_other_address(self):
        for bad in (
            "https://evil.example/",
            "//evil.example",
            "javascript:alert(1)",
            "/a/../b",
            "/budget?x=1",
        ):
            with self.subTest(bad), self.assertRaises(push.PushError):
                push.Pusher(self.key, self.apple).send(PHONE, RFC["p256dh"], RFC["auth"], "Fleur", "hi", bad)
        self.assertEqual(self.apple.sent, [])

    def test_the_helper_checks_the_same_pages(self):
        self.assertIn(f"const PAGE = /^{push.PAGE.pattern}$/;", code("sw.js"))


class KeepsNothingOnThePhone(Case):
    """What a phone may keep from her site: the page while it is shown, the helper itself, and the push address iOS
    holds for its notes. Nothing goes into the browser's cache, cookies or storage."""

    GETS = frozenset({"/", "/iphone", "/panel", "/note.json", "/memory", *owner.TYPES})

    def test_every_answer_says_keep_no_copy(self):
        routes = {r.path for r in self.api.routes if "GET" in getattr(r, "methods", ()) and "{" not in r.path}
        self.assertLessEqual(self.GETS, routes)
        for path in sorted(routes | {"/nowhere"}):
            with self.subTest(path):
                answer = self.client.get(path)
                self.assertEqual(answer.headers["cache-control"], "no-store")
                self.assertNotIn("set-cookie", answer.headers)
        for path in ("/push/subscribe", "/push/unsubscribe"):
            answer = self.client.post(path, content=json.dumps({"endpoint": PHONE}), headers=self.page)
            self.assertEqual(answer.headers["cache-control"], "no-store")
            self.assertNotIn("set-cookie", answer.headers)

    def test_the_helper_only_shows_notes(self):
        """No fetch handler, so it never answers for a page or keeps one; and nothing that stores or fetches."""
        sw = code("sw.js")
        self.assertEqual(set(re.findall(r'addEventListener\("(\w+)"', sw)), {"install", "activate", "push",
                                                                               "notificationclick"})  # fmt: skip
        self.assertNotRegex(sw, r"\bon\w+\s*=|\bfetch\b|importScripts|\bimport\b")

    def test_no_script_of_the_phones_stores_anything(self):
        stores = re.compile(
            r"localStorage|sessionStorage|indexedDB|\bcaches\b|CacheStorage|cookieStore|\.cookie\b|navigator\.storage"
            r"|openDatabase|requestFileSystem|getDirectory"
        )
        for name in ("iphone.js", "sw.js"):
            with self.subTest(name):
                self.assertIsNone(stores.search(code(name)))

    def test_the_settings_file_asks_for_nothing_more(self):
        manifest = json.loads((FILES / "manifest.webmanifest").read_text())
        self.assertEqual(set(manifest), {"id", "name", "short_name", "start_url", "scope", "display",
                                         "background_color", "theme_color", "icons"})  # fmt: skip
        self.assertEqual(
            (manifest["start_url"], manifest["scope"], manifest["display"]), ("/iphone", "/", "standalone")
        )


if __name__ == "__main__":
    unittest.main()
