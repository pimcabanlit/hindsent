"""The memory page on her own site (build plan, Phase 5, task 4). Done when: a forgotten note no longer comes back in a
search. Also the cross-site check its forms are the first to need (safety promise 17): another site's form, a request
with no origin, a token used twice, an old one and a made-up one each change nothing. On planted notes and set A's
planner in owner.db, with a fake index shaped like Pinecone's. No network."""

import re
import shutil
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import urlencode

from fastapi.testclient import TestClient
from sqlalchemy import func, select

from hindsent.core.settings import Settings
from hindsent.domain import fleur, notes
from hindsent.infrastructure.db.engine import open_db
from hindsent.infrastructure.db.owner.migrate import owner_db, upgrade_owner
from hindsent.infrastructure.db.owner.repository import FormTokens, MemoryPage, Notes
from hindsent.infrastructure.db.owner.tables import FormTokenRow
from hindsent.infrastructure.memory import Memory
from hindsent.services import memory as service
from hindsent.services import owner

from .fake_pinecone import FakePinecone
from .test_memory import PLANNER, settings

SITE = "https://fleur-test.sprites.app"
NOW = datetime(2026, 12, 27, 3, tzinfo=UTC)
HOSTILE = "<script>alert(1)</script> & 'Grab'"
TOKEN = re.compile(r'name="token" value="([A-Za-z0-9_-]{43})"')


def line(shop, to, expense, at=NOW, was=None):
    return notes.make("shop_line", shop, {"line": to, "was": was, "why": ""}, "correction", expense, at)


class Site(unittest.TestCase):
    def setUp(self):
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder)
        self.path = owner_db(Settings(data_dir=folder).data_dir)
        upgrade_owner(self.path)
        self.engine = open_db(self.path)
        self.addCleanup(self.engine.dispose)
        self.book, self.page = Notes(self.engine), MemoryPage(self.engine)
        config = owner.OwnerSettings(_env_file=None, site=SITE, public_key=folder / "none.txt")
        self.client = TestClient(owner.app(config, folder), follow_redirects=False)
        self.form = {"Origin": SITE, "Sec-Fetch-Site": "same-origin",
                     "Content-Type": "application/x-www-form-urlencoded"}  # fmt: skip

    def state(self, n) -> str:
        return self.book.get([n.id])[n.id].state

    def token(self, path: str) -> str:
        answer = self.client.get(path)
        self.assertEqual(answer.status_code, 200, path)
        return TOKEN.search(answer.text).group(1)

    def post(self, path: str, fields: dict, headers: dict | None = None):
        return self.client.post(
            path, content=urlencode(fields), headers=self.form if headers is None else headers
        )

    def forget(self, n):
        return self.post("/memory/forget", {"token": self.token(f"/memory/forget?note={n.id}"), "note": n.id})

    def clash(self, older, newer, dream="d_1"):
        """As a dream leaves a clash: the older note set aside beside the newer, which stays in use."""
        self.book.add([older, newer])
        self.assertEqual(self.book.flag([older.id], "clashing", dream, NOW, other=newer.id), 1)

    def settle(self, older, current, keep):
        fields = {"token": self.token("/memory"), "note": older.id, "current": current, "keep": keep}
        return self.post("/memory/settle", fields)


class DoneWhen(Site):
    def test_a_forgotten_note_no_longer_comes_back_in_a_search(self):
        index = FakePinecone()
        memory = Memory(settings(), index.send, index.slept.append)
        service.seed(PLANNER, self.book, NOW)
        service.sync(self.book, memory, NOW)
        wedding = next(n for n in self.book.kept() if "wedding" in n.subject.lower())
        found = lambda: [n.id for n in service.recall(self.book, memory, "owner", wedding.subject, 5, NOW)]
        self.assertIn(wedding.id, found())
        self.assertIn(notes.text_of(wedding).replace("'", "&#x27;").replace('"', "&quot;"),
                      self.client.get("/memory").text)  # fmt: skip

        answer = self.forget(wedding)
        self.assertEqual((answer.status_code, answer.headers["location"]), (303, "/memory?said=forgot"))
        self.assertEqual(self.state(wedding), "forgotten")
        self.assertNotIn(wedding.id, found())  # out of use at once, while the index still holds it
        self.assertIn(wedding.id, index.spaces["owner"])
        done = service.sync(self.book, memory, NOW)  # her daily run's sync
        self.assertEqual(done.deleted, [wedding.id])
        self.assertEqual(index.deletes()[-1], {"ids": [wedding.id], "namespace": "owner"})
        self.assertNotIn(wedding.id, index.spaces["owner"])
        self.assertNotIn(wedding.id, [h.id for h in memory.search("owner", wedding.subject, 10)])
        self.assertNotIn(wedding.id, found())
        service.seed(PLANNER, self.book, NOW + timedelta(days=1))  # the planner read again
        service.sync(self.book, memory, NOW + timedelta(days=1))
        self.assertEqual(self.state(wedding), "forgotten")
        self.assertNotIn(wedding.id, found())
        page = self.client.get("/memory?said=forgot").text
        self.assertIn(fleur.MEMORY_SAID["forgot"].replace("'", "&#x27;"), page)
        self.assertNotIn(f"t-{wedding.id}", page)
        self.assertEqual(self.page.choices(), [(wedding.id, "forgot", "kept", "forgotten")])


class ThePage(Site):
    def test_every_kept_note_is_shown_with_where_it_came_from(self):
        service.seed(PLANNER, self.book, NOW)
        lesson = notes.make("month_end", "Groceries", {"month": "2026-11", "planned": 800_000, "spent": 912_000},
                            "outcome", "Groceries:2026-11", NOW)  # fmt: skip
        grab = line(HOSTILE, "Transport", "e_1")
        budget = notes.make(
            "line_amount",
            "Eating out",
            {"was": 300_000, "now": 350_000, "why": "Holidays"},
            "correction",
            "c_1",
            NOW,
        )  # corrections' kind, shown by its own sentence
        self.book.add([lesson, grab, budget])
        page = self.client.get("/memory").text
        for n in self.book.kept():
            self.assertIn(f'id="t-{n.id}"', page)
            self.assertIn(f"/memory/forget?note={n.id}", page)
        self.assertNotIn("<script>alert", page)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt; &amp; &#x27;Grab&#x27;", page)
        for words in ("About you", "My own lessons", "From your planner", "From a change you made",
                      "From plain code&#x27;s count of a month", fleur.MEMORY_KINDS["month_end"],
                      fleur.MEMORY_KINDS["line_amount"]):  # fmt: skip
            self.assertIn(words, page)
        self.assertLess(page.index("About you"), page.index("My own lessons"))
        self.assertIn(f"{len(self.book.kept())} notes in use.", page)
        self.assertEqual(
            re.findall(r"<script[^>]*>", page), [f'<script src="{owner.asset("/site.js")}">']
        )  # her site's own script alone, which folds her side column
        self.assertEqual(len(re.findall(r"<h1>", page)), 1)

    def test_with_no_notes_it_says_where_they_come_from(self):
        self.assertIn(fleur.MEMORY_EMPTY, self.client.get("/memory").text.replace("&#x27;", "'"))

    def test_a_hundred_notes_a_page(self):
        self.book.add(
            [line(f"Shop {i}", "Transport", f"e_{i}", NOW + timedelta(seconds=i)) for i in range(230)]
        )
        first, third = self.client.get("/memory").text, self.client.get("/memory?page=3").text
        self.assertEqual(first.count('id="t-'), 100)
        self.assertEqual(third.count('id="t-'), 30)
        self.assertIn("Page 1 of 3", first)
        self.assertIn('href="/memory?page=2"', first)
        self.assertIn("&quot;Shop 229&quot;", first)  # newest first
        for bad in ("0", "-1", "x", "99999"):
            self.assertEqual(self.client.get(f"/memory?page={bad}").status_code, 404, bad)

    def test_repeats_and_old_notes_are_said(self):
        grab, again, taxi = (
            line("Grab", "Transport", "e_1"),
            line("Grab", "Transport", "e_2"),
            line("Taxi", "Transport", "e_3"),
        )
        self.book.add([grab, again, taxi])
        self.book.merge(again.id, [grab.id], "d_1", NOW)
        self.book.flag([taxi.id], "old", "d_1", NOW)
        page = self.client.get("/memory").text
        self.assertIn(fleur.memory_repeats(1), page)
        self.assertIn(fleur.MEMORY_OLD.replace("'", "&#x27;"), page)
        self.assertIn("2 notes in use, 1 repeat folded in.", page)

    def test_the_memory_pages_carry_only_her_own_script_post_only_here_and_sit_in_no_frame(self):
        n = line("Grab", "Transport", "e_1")
        self.book.add([n])
        for path in ("/memory", f"/memory/forget?note={n.id}"):
            answer = self.client.get(path)
            policy = answer.headers["content-security-policy"]
            self.assertIn("form-action 'self'", policy)
            self.assertIn("frame-ancestors 'none'", policy)
            self.assertIn("script-src 'self';", policy)  # her site's own files only
            self.assertNotIn("unsafe", policy)
            # a browser sends Origin: null for a form on a page with no referrer, so these send theirs here only
            self.assertEqual(answer.headers["referrer-policy"], "same-origin")
            self.assertEqual(answer.headers["cache-control"], "no-store")
        for path in ("/", "/panel", "/note.json"):
            self.assertEqual(self.client.get(path).headers["referrer-policy"], "no-referrer")
        self.assertIn('href="/memory"', self.client.get("/").text)
        self.assertEqual(self.client.get("/memory.css").headers["content-type"], "text/css; charset=utf-8")

    def test_asking_to_forget_a_note_that_is_gone_goes_back(self):
        for note in ("n_" + "0" * 24, "nope", ""):
            answer = self.client.get(f"/memory/forget?note={note}")
            self.assertEqual((answer.status_code, answer.headers["location"]), (303, "/memory?said=changed"))


class AnotherSite(Site):
    def test_anything_but_her_own_page_changes_nothing(self):
        n = line("Grab", "Transport", "e_1")
        self.book.add([n])
        good = lambda: {"token": self.token(f"/memory/forget?note={n.id}"), "note": n.id}
        used = good()
        self.assertEqual(self.post("/memory/forget", used).status_code, 303)
        self.book.add([n])  # a note forgotten stays forgotten; so try the rest on another
        n2 = line("Taxi", "Transport", "e_2")
        self.book.add([n2])
        good = lambda: {"token": self.token(f"/memory/forget?note={n2.id}"), "note": n2.id}
        old = FormTokens(self.engine).make("memory", datetime.now(UTC) - timedelta(hours=1, minutes=1))
        form = self.form
        tries = {
            "another site": (good(), form | {"Origin": "https://evil.example"}, 403),
            "a site next door": (good(), form | {"Origin": "https://fleur-other.sprites.app"}, 403),
            "plain http": (good(), form | {"Origin": SITE.replace("https", "http")}, 403),
            "no origin": (good(), {k: v for k, v in form.items() if k != "Origin"}, 403),
            "an origin of null": (good(), form | {"Origin": "null"}, 403),
            "from another site's page": (good(), form | {"Sec-Fetch-Site": "cross-site"}, 403),
            "from a page next door": (good(), form | {"Sec-Fetch-Site": "same-site"}, 403),
            "typed in the address bar": (good(), form | {"Sec-Fetch-Site": "none"}, 403),
            "no token": ({"note": n2.id}, form, 400),
            "a made-up token": ({"token": "A" * 43, "note": n2.id}, form, 403),
            "a token used once already": ({"token": used["token"], "note": n2.id}, form, 403),
            "a token over an hour old": ({"token": old, "note": n2.id}, form, 403),
            "a token of another shape": ({"token": "x", "note": n2.id}, form, 403),
            "a field more": (good() | {"also": "1"}, form, 400),
            "JSON": (good(), form | {"Content-Type": "application/json"}, 400),
            "a note that isn't an ID": ({**good(), "note": "the wedding"}, form, 400),
        }  # fmt: skip
        for why, (fields, headers, status) in tries.items():
            with self.subTest(why):
                answer = self.post("/memory/forget", fields, headers)
                self.assertEqual(answer.status_code, status)
                self.assertEqual(self.state(n2), "kept")
        big = urlencode(good()) + "&" + "x" * 600
        self.assertEqual(self.client.post("/memory/forget", content=big, headers=form).status_code, 400)
        self.assertEqual(
            self.client.post("/memory/forget", data={"note": n2.id}).status_code, 403
        )  # no headers
        self.assertEqual(self.client.get(f"/memory/forget?note={n2.id}").status_code, 200)
        self.assertEqual(self.state(n2), "kept")
        self.assertEqual(self.forget(n2).status_code, 303)  # and from her page it goes
        self.assertEqual(self.state(n2), "forgotten")

    def test_a_refusal_says_why_in_plain_words(self):
        n = line("Grab", "Transport", "e_1")
        self.book.add([n])
        fields = {"token": self.token(f"/memory/forget?note={n.id}"), "note": n.id}
        answer = self.post("/memory/forget", fields, self.form | {"Origin": "https://evil.example"})
        self.assertIn(fleur.MEMORY_NOT_OURS.replace("'", "&#x27;"), answer.text)
        self.assertEqual(answer.headers["content-security-policy"], owner.MEMORY)
        stale = self.post("/memory/forget", {"token": "A" * 43, "note": n.id})
        self.assertIn("nothing changed", stale.text)

    def test_a_settle_is_checked_the_same_way(self):
        older, newer = (
            line("Shopee", "Shopping", "e_1"),
            line("Shopee", "Gifts", "e_2", NOW + timedelta(days=1)),
        )
        self.clash(older, newer)
        fields = {"token": self.token("/memory"), "note": older.id, "current": newer.id, "keep": "use"}
        for headers in (
            self.form | {"Origin": "https://evil.example"},
            self.form | {"Sec-Fetch-Site": "cross-site"},
        ):
            self.assertEqual(self.post("/memory/settle", fields, headers).status_code, 403)
        self.assertEqual((self.state(older), self.state(newer)), ("clashing", "kept"))


class Tokens(Site):
    def test_a_page_with_no_form_makes_no_token_and_another_sites_image_makes_none(self):
        n = line("Grab", "Transport", "e_1")
        self.book.add([n])
        count = lambda: self.engine.connect().execute(select(func.count()).select_from(FormTokenRow)).scalar()
        self.client.get("/memory")
        self.assertEqual(count(), 0)  # nothing to settle, so no form
        for dest in ("image", "script", "iframe", "style"):
            for path in ("/memory", f"/memory/forget?note={n.id}"):
                self.assertEqual(self.client.get(path, headers={"Sec-Fetch-Dest": dest}).status_code, 403)
        self.assertEqual(count(), 0)
        self.assertEqual(
            self.client.get(
                f"/memory/forget?note={n.id}", headers={"Sec-Fetch-Dest": "document"}
            ).status_code,
            200,
        )
        self.assertEqual(count(), 1)

    def test_a_token_is_good_once_for_an_hour_and_only_its_hash_is_kept(self):
        tokens = FormTokens(self.engine)
        token = tokens.make("memory", NOW)
        self.assertRegex(token, r"^[A-Za-z0-9_-]{43}$")
        with self.engine.connect() as db:
            (kept,) = db.execute(select(FormTokenRow.hash)).scalars().all()
        self.assertNotIn(token, kept)
        self.assertFalse(tokens.use("memory", token, NOW - timedelta(seconds=1)))  # not before it was made
        self.assertTrue(tokens.use("memory", token, NOW + timedelta(minutes=59)))
        self.assertFalse(tokens.use("memory", token, NOW + timedelta(minutes=59)))
        late = tokens.make("memory", NOW)
        self.assertFalse(tokens.use("memory", late, NOW + timedelta(hours=1)))
        for bad in (None, 1, "", "A" * 44, token + "\0"):
            self.assertFalse(tokens.use("memory", bad, NOW))

    def test_at_most_a_hundred_wait(self):
        tokens = FormTokens(self.engine)
        made = [tokens.make("memory", NOW + timedelta(seconds=i)) for i in range(FormTokens.MOST + 5)]
        with self.engine.connect() as db:
            self.assertEqual(
                db.execute(select(func.count()).select_from(FormTokenRow)).scalar(), FormTokens.MOST
            )
        self.assertFalse(tokens.use("memory", made[0], NOW + timedelta(minutes=5)))  # the oldest went
        self.assertTrue(tokens.use("memory", made[-1], NOW + timedelta(minutes=5)))


class Settling(Site):
    def setUp(self):
        super().setUp()
        self.older = line("Shopee", "Shopping", "e_1")
        self.newer = line("Shopee", "Gifts", "e_2", NOW + timedelta(days=1))
        self.clash(self.older, self.newer)

    def test_the_page_shows_both_notes_of_a_clash(self):
        page = self.client.get("/memory").text
        self.assertIn("To settle", page)
        self.assertIn(fleur.MEMORY_CLASH.replace("'", "&#x27;"), page)
        self.assertLess(page.index("In use, the newer"), page.index("Set aside, the older"))
        self.assertIn("Keep this one", page)
        self.assertIn("Use this one instead", page)
        self.assertIn("1 note in use, 1 set aside.", page)

    def test_keeping_the_newer_forgets_the_older(self):
        answer = self.settle(self.older, self.newer.id, "drop")
        self.assertEqual(answer.headers["location"], "/memory?said=dropped")
        self.assertEqual((self.state(self.older), self.state(self.newer)), ("forgotten", "kept"))
        self.assertNotIn("To settle", self.client.get("/memory").text)

    def test_using_the_older_forgets_the_newer(self):
        answer = self.settle(self.older, self.newer.id, "use")
        self.assertEqual(answer.headers["location"], "/memory?said=used")
        self.assertEqual((self.state(self.older), self.state(self.newer)), ("kept", "forgotten"))
        self.assertEqual(sorted(self.page.choices()), sorted([(self.older.id, "settled", "clashing", "kept"),
                                                             (self.newer.id, "settled", "kept", "forgotten")]))  # fmt: skip

    def test_a_page_out_of_date_changes_nothing(self):
        token = self.token("/memory")
        self.book.forget([self.newer.id])  # the newer went after the page was opened
        fields = {"token": token, "note": self.older.id, "current": self.newer.id, "keep": "use"}
        self.assertEqual(self.post("/memory/settle", fields).headers["location"], "/memory?said=changed")
        self.assertEqual(self.state(self.older), "clashing")
        # the page now offers the set-aside note alone
        page = self.client.get("/memory").text
        self.assertIn(fleur.MEMORY_CLASH_ALONE, page)
        self.assertEqual(self.settle(self.older, "", "use").headers["location"], "/memory?said=used")
        self.assertEqual(self.state(self.older), "kept")
        fields = {"token": FormTokens(self.engine).make("memory", datetime.now(UTC)), "note": self.older.id,
                  "current": "", "keep": "drop"}  # fmt: skip
        again = self.post("/memory/settle", fields)  # settled already
        self.assertEqual(again.headers["location"], "/memory?said=changed")
        self.assertEqual(self.state(self.older), "kept")

    def test_bad_choices_are_refused(self):
        for fields in ({"keep": "both"}, {"current": "the other"}, {"note": "x"}):
            with self.subTest(fields):
                base = {
                    "token": self.token("/memory"),
                    "note": self.older.id,
                    "current": self.newer.id,
                    "keep": "use",
                }
                self.assertEqual(self.post("/memory/settle", base | fields).status_code, 400)
        self.assertEqual((self.state(self.older), self.state(self.newer)), ("clashing", "kept"))

    def test_undoing_the_dream_leaves_what_the_owner_settled(self):
        self.settle(self.older, self.newer.id, "use")
        self.assertEqual(self.book.restore("d_1", NOW + timedelta(days=2)), (0, 1))
        self.assertEqual((self.state(self.older), self.state(self.newer)), ("kept", "forgotten"))

    def test_undoing_the_dream_leaves_a_clash_settled_the_other_way(self):
        self.settle(self.older, self.newer.id, "drop")
        self.book.restore("d_1", NOW + timedelta(days=2))
        self.assertEqual((self.state(self.older), self.state(self.newer)), ("forgotten", "kept"))


class Repeats(Site):
    def test_forgetting_a_note_forgets_its_repeats_and_an_undone_dream_cant_bring_them_back(self):
        first, second, third = (
            line("Grab", "Transport", f"e_{i}", NOW + timedelta(hours=i)) for i in range(3)
        )
        self.book.add([first, second, third])
        self.assertEqual(self.book.merge(second.id, [first.id], "d_1", NOW), 1)
        self.assertEqual(
            self.book.merge(third.id, [second.id], "d_2", NOW), 1
        )  # merged into a note merged later
        self.assertEqual(self.forget(third).status_code, 303)
        self.assertEqual({self.state(n) for n in (first, second, third)}, {"forgotten"})
        self.book.restore("d_2", NOW + timedelta(days=1))
        self.book.restore("d_1", NOW + timedelta(days=1))
        self.assertEqual({self.state(n) for n in (first, second, third)}, {"forgotten"})
        self.assertEqual(len(self.book.kept()), 0)

    def test_forgetting_twice_changes_nothing_more(self):
        n = line("Grab", "Transport", "e_1")
        self.book.add([n])
        self.forget(n)
        self.assertEqual(self.page.forget(n.id, NOW), [])
        self.assertEqual(len(self.page.choices()), 1)


if __name__ == "__main__":
    unittest.main()
