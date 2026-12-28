"""The Chrome add-on's side panel on her own site (build plan, Phase 6, task 2). The add-on is only a window: it shows
/panel in a frame and sends nothing itself. So /panel is the one page that may sit in a frame, and only in our add-on's;
it has no script and no form, and its links open her pages in a tab, where a yes meets the same check as anywhere
(safety promise 17). Every text is escaped. No network."""

import re
import shutil
import tempfile
import unittest
from datetime import UTC, date, datetime
from html.parser import HTMLParser
from pathlib import Path

from fastapi.testclient import TestClient

from hindsent.core.settings import Settings
from hindsent.domain import fleur
from hindsent.domain.brief import Brief, Coming
from hindsent.domain.receipts import MANILA
from hindsent.infrastructure.db.engine import open_db
from hindsent.infrastructure.db.owner.migrate import owner_db, upgrade_owner
from hindsent.infrastructure.db.owner.repository import Briefs
from hindsent.services import owner

SITE = "https://fleur-test.sprites.app"
ADD_ON = "chrome-extension://hedkjfhamljdmngabjnijfmipdgkbngg"
HOSTILE = "<script>alert(1)</script> & 'Baguio'"


class Parts(HTMLParser):
    def __init__(self):
        super().__init__()
        self.tags: list[tuple[str, dict]] = []

    def handle_starttag(self, tag, attrs):
        self.tags.append((tag, dict(attrs)))


def parts(page: str) -> list[tuple[str, dict]]:
    found = Parts()
    found.feed(page)
    return found.tags


class Panel(unittest.TestCase):
    def setUp(self):
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder)
        path = owner_db(Settings(data_dir=folder).data_dir)
        upgrade_owner(path)
        self.engine = open_db(path)
        self.addCleanup(self.engine.dispose)
        config = owner.OwnerSettings(_env_file=None, site=SITE, public_key=folder / "none.txt")
        self.client = TestClient(owner.app(config, folder), follow_redirects=False)

    def keep(self, **fields) -> Brief:
        today = datetime.now(UTC).astimezone(MANILA).date()
        brief = Brief(today, **fields)
        Briefs(self.engine).keep(today, datetime.now(UTC), **brief.fields())
        return brief

    def test_only_our_add_on_may_frame_it(self):
        answer = self.client.get("/panel")
        self.assertEqual(answer.status_code, 200)
        policy = answer.headers["content-security-policy"]
        self.assertEqual(policy.split("; ")[-1], f"frame-ancestors {ADD_ON}")
        for path in ("/", "/iphone", "/memory", "/note.json", "/panel.css"):
            self.assertIn(
                "frame-ancestors 'none'", self.client.get(path).headers["content-security-policy"], path
            )

    def test_it_has_no_script_and_no_form(self):
        self.keep(logged=2, centavos=50_000)
        answer = self.client.get("/panel")
        policy = answer.headers["content-security-policy"]
        self.assertIn("default-src 'none'", policy)
        self.assertNotIn("script-src", policy)
        self.assertNotIn("connect-src", policy)
        self.assertIn("form-action 'none'", policy)
        tags = {tag for tag, _ in parts(answer.text)}
        self.assertTrue({"script", "form", "input", "button", "iframe"}.isdisjoint(tags), tags)
        for name in ("cache-control", "x-content-type-options", "referrer-policy"):
            self.assertIn(name, answer.headers)
        self.assertEqual(answer.headers["referrer-policy"], "no-referrer")
        self.assertEqual(answer.headers["cache-control"], "no-store")

    def test_it_shows_the_note_as_her_page_does(self):
        self.assertIn("No note yet today", self.client.get("/panel").text)
        brief = self.keep(logged=2, centavos=50_000)
        page = self.client.get("/panel").text
        for said in fleur.brief(brief):
            self.assertIn(said.text.replace("'", "&#x27;"), page)
        self.assertIn(f"This morning's note for {fleur.day(brief.day)}", page)

    def test_a_typed_title_is_text(self):
        self.keep(looked_ahead=True, coming=1,
                  coming_named=(Coming(HOSTILE, date(2027, 1, 9), date(2027, 1, 9), None, "none"),))  # fmt: skip
        page = self.client.get("/panel").text
        self.assertNotIn("<script>alert", page)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt; &amp; &#x27;Baguio&#x27;", page)

    def test_its_links_open_her_pages_in_a_tab(self):
        links = [attrs for tag, attrs in parts(self.client.get("/panel").text) if tag == "a"]
        self.assertEqual([a["href"] for a in links], [route for route, _ in owner.PAGES[1:]])
        for a in links:
            self.assertEqual((a["target"], a["rel"]), ("_blank", "noopener"))
            # each page it links to is served here, and refuses a frame, so a yes is given in the tab
            served = self.client.get(a["href"])
            self.assertEqual(served.status_code, 200, a["href"])
            self.assertIn("frame-ancestors 'none'", served.headers["content-security-policy"])

    def test_a_link_label_is_text(self):
        page = owner.panel_page(None, (("/memory", HOSTILE),)).decode()
        self.assertNotIn("<script>alert", page)
        self.assertIn("&lt;script&gt;", page)

    def test_its_files(self):
        for name in ("/panel.css", "/iphone.css", "/icon-180.png"):
            self.assertEqual(self.client.get(name).status_code, 200, name)
        sheets = [a["href"] for tag, a in parts(self.client.get("/panel").text) if tag == "link"]
        self.assertEqual(sheets, [owner.asset("/iphone.css"), owner.asset("/panel.css")])
        self.assertFalse(re.search(r"https?://", self.client.get("/panel").text))


if __name__ == "__main__":
    unittest.main()
