"""Her site's side column and her notes in the chat (Pim, Dec 28, after Claude Duet and Grok): the pages she works in
at the top, her latest daily runs as sessions, her records in a menu at the foot, and each morning's note among the
chat's turns by its time, each day named. Every planner title in a note is escaped. No network."""

import html
import itertools
import re
import shutil
import tempfile
import unittest
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from fastapi.testclient import TestClient

from hindsent.core.settings import Settings
from hindsent.domain import fleur
from hindsent.domain.brief import Brief, Coming
from hindsent.infrastructure.db.engine import open_db
from hindsent.infrastructure.db.owner.migrate import owner_db, upgrade_owner
from hindsent.infrastructure.db.owner.repository import Briefs, Chats, Diary, DiaryLine
from hindsent.services import owner

SITE = "https://fleur-test.sprites.app"
HOSTILE = "<script>alert(1)</script> & 'Grab'"
NOON = datetime(2026, 12, 28, 4, 0, tzinfo=UTC)  # Dec 28, noon in Manila
TODAY, YESTERDAY = date(2026, 12, 28), date(2026, 12, 27)
SEVEN = datetime(2026, 12, 27, 23, 0, tzinfo=UTC)  # Dec 28, 7:00 Manila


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

    def run_on(self, at, job_id=None, outcome="done", steps=False):
        self.diary.write(
            DiaryLine(at=at, event="wake_up", started_by="automation", job_id=job_id, outcome=outcome)
        )
        if steps:
            self.diary.write(
                DiaryLine(at=at, event="step", started_by="automation", job_id=job_id, outcome="done")
            )


class TheSideColumn(Case):
    def test_her_pages_at_the_top_and_her_records_in_a_menu_in_pims_order(self):
        page = self.client.get("/coming").text
        top = re.search(r'<nav class="site" aria-label="Fleur.s pages">(.*?)</nav>', page).group(1)
        self.assertEqual(
            re.findall(r'href="(/[a-z]+)"', top), ["/chat", "/checkins", "/memory"]
        )  # Pim, Jan 1
        self.assertIn('<span aria-current="page" title="What&#x27;s coming">What&#x27;s coming</span>', top)
        menu = re.search(r'<details class="more">(.*?)</details>', page).group(1)
        self.assertIn(f"<span>{fleur.RECORDS}</span></summary>", menu)
        self.assertEqual(
            re.findall(r'<a href="(/[a-z]+)">', menu), ["/budget", "/limits", "/changes", "/diary"]
        )
        self.assertEqual(
            re.findall(r"<script[^>]*>", page), [f'<script src="{owner.asset("/site.js")}">']
        )  # her site's own script alone, which folds her side column

    def test_a_record_open_now_is_named_in_the_menu_and_marks_its_button(self):
        page = self.client.get("/budget").text
        self.assertIn('<details class="more here">', page)
        self.assertIn('<span aria-current="page">Your budget</span>', page)
        self.assertEqual(len(re.findall(r"<h1>", page)), 1)

    def test_her_latest_runs_as_sessions_each_to_its_steps(self):
        for n in range(6):
            self.run_on(SEVEN - timedelta(days=n), job_id=f"j_{n}", steps=n == 0)
        self.run_on(SEVEN - timedelta(days=9), outcome="couldnt_finish")
        page = self.client.get("/memory").text
        self.assertNotIn(owner.SESSIONS_SLOT, page)
        wide = re.search(r'<div class="sessions wide">(.*?)</div>', page).group(1)
        narrow = re.search(r'<div class="sessions narrow">(.*?)</div>', page).group(1)
        self.assertEqual(wide, narrow)  # a phone shows the same runs, in the menu
        self.assertEqual(wide.count('<li class="run">'), owner.SESSIONS_SHOWN)
        self.assertIn(f'aria-label="{fleur.SESSIONS}"', wide)
        self.assertIn('<a href="/diary/run?job=j_0">', wide)  # a run with steps to follow
        self.assertEqual(wide.count('<a href="/diary">'), owner.SESSIONS_SHOWN - 1)  # the rest, to her diary
        self.assertIn(f'<span class="what">{fleur.DIARY_EVENTS["wake_up"]}</span>', wide)
        self.assertIn(" · done</span>", wide)
        self.assertNotIn("couldn", wide)  # the oldest is past the five

    def test_before_any_run_her_sessions_say_so(self):
        page = self.client.get("/limits").text
        self.assertIn(html.escape(fleur.SESSIONS_EMPTY), page)
        self.assertNotIn('class="run"', page)

    def test_a_refused_page_has_the_column_too(self):
        answer = self.client.get("/chat", headers={"Sec-Fetch-Dest": "image"})
        self.assertEqual(answer.status_code, 403)
        self.assertNotIn(owner.SESSIONS_SLOT, answer.text)
        self.assertIn(fleur.SESSIONS_EMPTY, answer.text)


class RunWords(unittest.TestCase):
    def test_today_yesterday_and_a_date(self):
        self.assertEqual(fleur.when(TODAY, TODAY, 7, 0), "Today, 7:00 AM")
        self.assertEqual(fleur.when(YESTERDAY, TODAY), "Yesterday")
        self.assertEqual(fleur.run_line(date(2026, 12, 24), TODAY, 19, 5, "couldnt_finish"),
                         "Thu, Dec 24, 7:05 PM · couldn't finish")  # fmt: skip


class NotesInTheChat(Case):
    def setUp(self):
        super().setUp()
        self.notes, self.chats = Briefs(self.engine), Chats(self.engine)

    def note(self, day, made, sent=None, **fields):
        self.notes.keep(day, made, **Brief(day, **fields).fields())
        if sent is not None:
            self.assertTrue(self.notes.claim(day))
            self.notes.sent(day, 1, 0, sent)

    def page(self):
        body, _ = owner.chat_page(self.chats, lambda: "t" * 43, None, None, self.notes, NOON)
        return body.decode()

    def test_each_note_among_the_turns_by_its_time_with_each_day_named(self):
        self.note(
            YESTERDAY, SEVEN - timedelta(days=1, minutes=-5), SEVEN - timedelta(days=1, hours=-1), logged=2
        )
        self.chats.ask("Did the taxi get logged?", SEVEN - timedelta(hours=10))  # Dec 27, 9 PM Manila
        coming = (Coming(HOSTILE, date(2027, 1, 9), date(2027, 1, 9), None, "none"),)
        self.note(TODAY, SEVEN + timedelta(minutes=5), looked_ahead=True, coming=1, coming_named=coming)
        page = self.page()
        chat_ = re.search(r'<ol class="chat">(.*)</ol>', page).group(1)
        order = [
            '<li class="day"><p>Yesterday, 8:00 AM</p></li>',
            '<li class="her note">',
            "Did the taxi get logged?",
            '<li class="day"><p>Today, 7:05 AM</p></li>',  # made, not sent yet
            '<li class="her note">',
        ]
        at = 0
        for part in order:
            found = chat_.find(part, at)
            self.assertGreaterEqual(found, 0, part)
            at = found + len(part)
        self.assertEqual(chat_.count('<li class="day">'), 2)  # the turn's day is named by its note's line
        self.assertIn(html.escape(HOSTILE), chat_)
        self.assertNotIn(HOSTILE, chat_)
        self.assertEqual(chat_.count(f'<p class="who">{fleur.CHAT_ME}</p>'), 3)

    def test_a_day_with_no_note_is_named_once(self):
        self.chats.ask("first", SEVEN - timedelta(hours=10))
        page = self.page()
        self.assertIn('<li class="day"><p>Yesterday</p></li>', page)
        self.assertNotIn('class="her note"', page)

    def test_an_empty_chat_shows_this_mornings_note(self):
        self.note(TODAY, SEVEN, logged=1)
        page = self.page()
        self.assertIn('<li class="day"><p>Today, 7:00 AM</p></li>', page)
        self.assertIn('<div class="text note"><p>', page)

    def test_only_the_latest_notes(self):
        for n in range(owner.CHAT_NOTES + 3):
            self.note(TODAY - timedelta(days=n), SEVEN - timedelta(days=n))
        self.chats.ask("long ago", SEVEN - timedelta(days=30))
        self.assertEqual(self.page().count('class="her note"'), owner.CHAT_NOTES)


class TheChatAsInDuet(Case):
    """Pim, Dec 28: her drawing out of the column and at the top of the page, frozen in her chat; the chat's title for a
    screen reader only; her intro only in an empty chat; and the message box one slim field with an arrow."""

    def test_her_drawing_is_on_the_page_and_her_name_alone_in_the_column(self):
        page = self.client.get("/budget").text
        column = re.search(r'<header class="side" id="side">(.*?)</header>', page).group(1)
        self.assertNotIn("<img", column)
        self.assertIn(f'<p class="name">{fleur.NOTE_TITLE}</p>', column)
        self.assertIn(f'<main class="memory" id="page"><div class="mark">{owner.MOVING}</div>', page)
        self.assertIn('<body class="site">', page)  # her other pages scroll as before

    def test_only_her_chat_is_marked_to_hold_still(self):
        page = self.client.get("/chat").text
        self.assertIn('<body class="site talk">', page)
        self.assertEqual(len(re.findall(r"<h1>", page)), 1)  # its title is still there, for a screen reader

    def test_an_empty_chat_has_her_intro_as_her_message_and_a_slim_box(self):
        page = self.client.get("/chat").text
        self.assertIn(f'<li class="her"><p class="who">{fleur.CHAT_ME}</p>'
                      f'<p class="text">{html.escape(fleur.CHAT_INTRO)}</p></li>', page)  # fmt: skip
        box = re.search(r'<section class="compose">(.*?)</section>', page).group(1)
        self.assertIn(f'<label for="message">{fleur.CHAT_LABEL}</label>', box)
        self.assertIn(
            '<textarea id="message" name="text" rows="1"', box
        )  # Enter sends, Shift+Enter a new line
        self.assertIn(f'placeholder="{fleur.CHAT_PLACEHOLDER}"', box)
        self.assertIn('<button type="submit" class="send"><svg aria-hidden="true"', box)
        self.assertIn(f"<span>{fleur.CHAT_SEND}</span></button>", box)

    def test_a_chat_with_messages_leaves_the_intro_out(self):
        Chats(self.engine).ask("How much is the trip?", NOON - timedelta(minutes=5))
        body, _ = owner.chat_page(Chats(self.engine), lambda: "t" * 43, None, None, Briefs(self.engine), NOON)
        self.assertNotIn(html.escape(fleur.CHAT_INTRO), body.decode())


class WhileSheAnswers(Case):
    """Pim, Dec 28: the box stays in view while she answers, and the page loads again until her answer is in."""

    def test_the_box_stays_greyed_with_no_form_and_the_page_loads_again(self):
        Chats(self.engine).ask("How much is the trip?", NOON - timedelta(seconds=5))
        body, open_ = owner.chat_page(
            Chats(self.engine), lambda: "t" * 43, None, None, Briefs(self.engine), NOON
        )
        page = body.decode()
        self.assertTrue(open_)
        box = re.search(r'<section class="compose">(.*?)</section>', page).group(1)
        self.assertIn(f'disabled placeholder="{html.escape(fleur.CHAT_BUSY)}"', box)
        self.assertIn('<button type="button" class="send" disabled>', box)
        self.assertNotIn("<form", box)
        self.assertNotIn('name="token"', box)
        # a new address each time: one that differed only by its #part would only move the page, never load it
        look = int(NOON.timestamp())
        # with no script only: her script looks again without loading the page (Pim, Dec 29)
        self.assertIn(
            f'<noscript><meta http-equiv="refresh" content="{owner.CHAT_LOOK_AGAIN};url=/chat?look={look}#latest">'
            "</noscript>",
            page,
        )
        self.assertEqual(page.count("http-equiv"), 1)

    def test_a_look_again_address_is_served(self):
        self.assertEqual(self.client.get("/chat?look=1798000000").status_code, 200)

    def test_her_script_may_look_again_and_no_other_site_may(self):
        # Pim, Dec 29: /chat.js looks at /chat again while she answers, as a fetch of her own page's
        mine = {"sec-fetch-dest": "empty", "sec-fetch-site": "same-origin", "sec-fetch-mode": "cors"}
        looked = self.client.get("/chat", headers=mine)
        self.assertEqual(looked.status_code, 200)
        self.assertEqual(looked.headers["content-security-policy"], owner.CHAT_POLICY)
        for other in (
            mine | {"sec-fetch-site": "cross-site"},
            mine | {"sec-fetch-site": "same-site"},
            mine | {"sec-fetch-mode": "no-cors"},
            mine | {"sec-fetch-dest": "image"},
            {"sec-fetch-dest": "empty"},
        ):
            with self.subTest(other):
                self.assertEqual(self.client.get("/chat", headers=other).status_code, 403)

    def test_the_chat_and_its_box_are_one_part_her_script_swaps(self):
        Chats(self.engine).ask("How much is the trip?", NOON - timedelta(seconds=5))
        body, _ = owner.chat_page(Chats(self.engine), lambda: "t" * 43, None, None, Briefs(self.engine), NOON)
        page = body.decode()
        talk = re.search(r'<div id="talk">(.*)</div></main>', page, re.DOTALL)
        self.assertIsNotNone(talk, "the chat and its box, and nothing else of the page")
        self.assertIn('<ol class="chat">', talk.group(1))
        self.assertIn('<section class="compose">', talk.group(1))
        self.assertNotIn('class="mark"', talk.group(1), "her drawing stays, and keeps moving")

    def test_the_form_carries_the_words_shown_the_moment_you_send(self):
        body, _ = owner.chat_page(Chats(self.engine), lambda: "t" * 43, None, None, Briefs(self.engine), NOON)
        form = re.search(
            r'<form method="post" action="/chat/send" class="box asks"([^>]*)>', body.decode()
        ).group(1)
        self.assertEqual(
            form,
            f' data-you="{fleur.CHAT_YOU}" data-me="{fleur.CHAT_ME}"'
            f' data-working="{html.escape(fleur.CHAT_NOW_WAITING)}" data-busy="{html.escape(fleur.CHAT_BUSY)}"',
        )


class EnterSends(Case):
    """Pim, Dec 28: Enter sends and Shift+Enter starts a new line, by one small script of her site's own, on her chat
    alone. Her pages may run her site's own files only, never a script written into a page."""

    def test_her_pages_may_run_only_her_own_files(self):
        for path in ("/chat", "/coming", "/budget", "/memory", "/diary", "/checkins", "/limits", "/changes"):
            with self.subTest(path):
                policy = self.client.get(path).headers["content-security-policy"]
                self.assertEqual(policy, owner.CHAT_POLICY if path == "/chat" else owner.MEMORY)
                self.assertIn("default-src 'none'; script-src 'self';", policy)
                self.assertNotIn("unsafe", policy)
        # her chat alone may also fetch, and from her own site only (Pim, Dec 29: no reloads while she answers)
        self.assertEqual(
            owner.CHAT_POLICY,
            owner.MEMORY.replace("base-uri 'none';", "connect-src 'self'; base-uri 'none';"),
        )
        self.assertNotIn("connect-src", owner.MEMORY)

    def test_the_script_is_served_and_only_presses_send(self):
        served = self.client.get("/chat.js")
        self.assertEqual(served.status_code, 200)
        self.assertTrue(served.headers["content-type"].startswith("text/javascript"))
        code = served.text
        self.assertIn("requestSubmit()", code)
        self.assertIn("e.shiftKey", code)
        for never in (
            "XMLHttpRequest",
            "localStorage",
            "cookie",
            "innerHTML",
            "outerHTML",
            "eval(",
            "import(",
            "Function(",
            "http",
            "insertAdjacentHTML",
            "document.write",
        ):
            self.assertNotIn(never, code)
        self.assertNotRegex(code, r"(?m)^\s*import\s")  # no module of anyone else's
        # it fetches two addresses only, both her site's own: the chat, and the form's own action with its own token
        self.assertEqual(re.findall(r"fetch\(([^,)]*)", code), ['"/chat"', "form.action"])
        self.assertEqual(code.count('credentials: "same-origin"'), 2)
        self.assertIn("new URLSearchParams(new FormData(form))", code)
        # her site's page is read as a document and never run, and your message is shown as text only
        self.assertIn('new DOMParser().parseFromString(text, "text/html")', code)
        self.assertIn("text.textContent = words;", code)


class TheColumnFolds(Case):
    """Pim, Dec 28: a button folds her side column away on a wide screen, as in ChatGPT and Gemini, and it stays folded
    from page to page. One script of her own site's does it, before the page is drawn, and keeps one word."""

    def test_every_page_has_the_button_hidden_until_its_script_shows_it(self):
        for path in ("/chat", "/coming", "/budget", "/memory", "/diary", "/checkins", "/limits", "/changes"):
            with self.subTest(path):
                page = self.client.get(path).text
                column = re.search(r'<header class="side" id="side"><div class="me">(.*?)</div>', page).group(
                    1
                )
                self.assertIn(
                    '<button type="button" class="fold" id="fold" aria-controls="side" aria-expanded="true" hidden>',
                    column,
                )
                self.assertIn(f"<span>{fleur.SIDE_COLUMN}</span></button>", column)
                # in the head, before the page: a folded column never shows for a moment
                head, _ = page.split("<body", 1)
                self.assertIn(f'<script src="{owner.asset("/site.js")}"></script>', head)

    def test_folded_it_keeps_a_slim_column_of_icons_each_named(self):
        # Pim, Dec 29: folded, the column keeps its icons, as in Gemini and ChatGPT, not an empty page
        page = self.client.get("/coming").text
        pages = re.search(r'<nav class="site"[^>]*><ul>(.*?)</ul></nav>', page).group(1)
        self.assertIn('<a href="/chat" title="Ask me">Ask me</a>', pages)
        self.assertIn('<span aria-current="page" title="What&#x27;s coming">What&#x27;s coming</span>', pages)
        self.assertIn(f'<summary title="{fleur.RECORDS}">', page)
        css = self.client.get("/site.css").text
        self.assertIn(".folded .frame { grid-template-columns: 64px minmax(0, 1fr); }", css)
        self.assertNotIn(".folded .frame::before { display: none; }", css)
        self.assertIn(".folded .side .name, .folded .sessions.wide { display: none; }", css)

    def test_the_message_box_keeps_its_light_edge(self):
        # Pim, Dec 29: no pink ring, then no dark edge or shadow either: on a hover and in the box its edge stays light
        css = self.client.get("/site.css").text
        self.assertNotIn(".compose .box:has(textarea:focus", css)
        self.assertNotIn(".compose form.box:hover", css)
        self.assertIn(
            ".compose .box textarea:hover, .compose .box textarea:focus-visible { outline: none; border: 0; }",
            css,
        )
        box = re.search(r"\.compose \.box \{(.*?)\}", css, re.DOTALL).group(1)
        self.assertIn("border: 1px solid var(--line);", box)
        self.assertNotIn("box-shadow", box)

    def test_typing_in_the_box_never_scrolls_the_chat(self):
        # Pim, Dec 29: "the scroll down is happening every time i type". Room kept clear of the box at the page's foot
        # takes in the box itself, and the browser then scrolls to the foot to show the caret at each key; it is kept
        # on the chat's own lines instead, so a link or a Tab to a message still stops clear of the box
        css = self.client.get("/site.css").text
        self.assertNotRegex(
            css, r"scroll-padding(-block)?\s*:"
        )  # both sides at once would take the foot again
        self.assertNotIn("scroll-padding-bottom", css)
        self.assertIn("html:has(> body.talk) { scroll-padding-top: 88px; }", css)
        self.assertIn(".talk ol.chat, .talk ol.chat * { scroll-margin-bottom: 104px; }", css)

    def test_her_cards_have_a_light_edge(self):
        # Pim, Dec 29: the 2 pixel ink outline was too much; a light edge, as Claude's own cards
        css = self.client.get("/site.css").text
        card = re.search(r"\.chat \.card \{(.*?)\}", css, re.DOTALL).group(1)
        self.assertIn("border: 1px solid var(--line);", card)
        self.assertIn('.memory section[aria-labelledby^="w-"] { border: 1px solid var(--line); }', css)
        self.assertNotIn("2px solid var(--ink)", css)

    def test_the_script_keeps_one_word_and_reaches_nothing(self):
        served = self.client.get("/site.js")
        self.assertEqual(served.status_code, 200)
        self.assertTrue(served.headers["content-type"].startswith("text/javascript"))
        code = served.text
        self.assertIn('const KEY = "fleur.side";', code)
        self.assertEqual(re.findall(r"localStorage\.\w+\(([^)]*)\)", code), ["KEY", 'KEY, "folded"', "KEY"])
        self.assertIn('getElementById("fold")', code)
        self.assertIn("aria-expanded", code)
        for never in ("fetch(", "XMLHttpRequest", "sessionStorage", "indexedDB", "cookie", "innerHTML", "eval(",
                      "import", "location", "postMessage", "sendBeacon"):  # fmt: skip
            self.assertNotIn(never, code)


class DesignFilesAreKept(Case):
    """Pim, Dec 28: "everything is taking some time to load". Her design files, which hold nothing of the owner's, are
    kept by the browser at their version's address; every page, and the helper, manifest and icons, never."""

    def test_a_page_names_each_design_file_at_its_version(self):
        page = self.client.get("/chat").text
        named = re.findall(r'(?:href|src)="(/[a-z0-9/.-]+\?v=[0-9a-f]{16})"', page)
        self.assertEqual(
            sorted({n.split("?")[0] for n in named}),
            sorted(["/iphone.css", "/memory.css", "/site.css", "/site.js", "/chat.js",
                    "/fonts/nunito-sans-latin.woff2", "/fonts/grandstander-800-latin.woff2"]),
        )  # fmt: skip
        for name in named:
            with self.subTest(name):
                answer = self.client.get(name)
                self.assertEqual(answer.status_code, 200)
                self.assertEqual(answer.headers["cache-control"], owner.KEEP)
                self.assertEqual(answer.headers["cache-control"], "private, max-age=31536000, immutable")
                self.assertNotIn("set-cookie", answer.headers)
        self.assertEqual(self.client.get("/chat").headers["cache-control"], "no-store")

    def test_only_its_own_version_is_kept(self):
        for name in owner.KEPT:
            with self.subTest(name):
                for wrong in ("", "?v=0000000000000000", "?v=" + "x" * 16, f"?v={owner.STATIC[name][1]}0"):
                    self.assertEqual(self.client.get(name + wrong).headers["cache-control"], "no-store")
                self.assertEqual(self.client.get(owner.asset(name)).headers["cache-control"], owner.KEEP)

    def test_the_helper_manifest_and_icons_are_never_kept(self):
        for name in ("/sw.js", "/manifest.webmanifest", "/icon-180.png", "/icon-192.png", "/icon-512.png"):
            with self.subTest(name):
                self.assertNotIn(name, owner.KEPT)
                self.assertEqual(self.client.get(owner.asset(name)).headers["cache-control"], "no-store")

    def test_a_style_names_its_fonts_at_their_versions_and_each_version_is_its_body(self):
        styles = self.client.get(owner.asset("/iphone.css")).text
        fonts = re.findall(r'url\("(/fonts/[a-z0-9-]+\.woff2\?v=[0-9a-f]{16})"\)', styles)
        self.assertEqual(len(fonts), 3)
        for font in fonts:
            self.assertEqual(font, owner.asset(font.split("?")[0]))
        self.assertNotRegex(styles, r'url\("/fonts/[a-z0-9-]+\.woff2"\)')
        for name, (body, version) in owner.STATIC.items():
            with self.subTest(name):
                self.assertEqual(self.client.get(name).content, body)
                self.assertRegex(version, r"^[0-9a-f]{16}$")


class UnderHerReply(Case):
    """Pim, Dec 29: no small raised numbers beside her figures, and under her reply a row of icons, as in Gemini and
    ChatGPT: Copy, and where her numbers came from."""

    def answered(self, reply):
        chats = Chats(self.engine)
        t = chats.ask("How much is the Baguio trip so far?", NOON)
        chats.start(t.id, NOON)
        chats.answer(t.id, reply, 2, 50_000, NOON + timedelta(seconds=20))
        return self.client.get("/chat").text

    def test_her_figures_stand_alone_and_their_sources_open_from_an_icon(self):
        src = {
            "value": "₱6,000",
            "kind": "sum",
            "file": "planner",
            "tab": "Baguio trip",
            "place": "B3:B5",
            "count": 3,
        }
        page = self.answered(
            {"parts": [{"text": "It comes to "}, {"source": 1}, {"text": "."}], "sources": [src]}
        )
        self.assertIn('<p class="text">It comes to <b class="num">₱6,000</b>.</p><div class="acts">', page)
        self.assertNotIn("<sup", page)
        where = html.escape(fleur.CHAT_SOURCES)
        self.assertIn(
            f'<details class="from"><summary class="act" title="{where}">', page
        )  # a disclosure: it opens with no script, by keyboard too
        self.assertIn(
            f'<span>{where}</span></summary><ul class="sources"><li><span class="value">₱6,000</span>', page
        )
        self.assertIn(
            f'<button type="button" class="act copy" title="{fleur.CHAT_COPY}" data-done="{fleur.CHAT_COPIED}" hidden>',
            page,
        )  # shown by /chat.js only where the browser can copy

    def test_a_reply_with_no_figure_has_copy_alone(self):
        page = self.answered({"parts": [{"text": "Yes, it was logged."}], "sources": []})
        acts = re.search(r'<p class="text">Yes, it was logged.</p><div class="acts">(.*?)</div>', page).group(
            1
        )
        self.assertIn('class="act copy"', acts)
        self.assertNotIn("<details", acts)

    def test_copy_takes_only_her_reply_words_and_sends_nothing(self):
        code = self.client.get("/chat.js").text
        self.assertIn("navigator.clipboard.writeText(reply.innerText)", code)
        self.assertIn('querySelector(":scope > .text")', code)
        self.assertIn("button.dataset.done", code)
        for never in (
            "XMLHttpRequest",
            "localStorage",
            "cookie",
            "innerHTML",
            "eval(",
            "import(",
            "readText",
        ):
            self.assertNotIn(never, code)


class FleurMoves(Case):
    """Pim, Dec 26 and Dec 29: at the top of her pages Fleur moves, her all-clear loop, drawn in the page so that a
    computer set to reduce motion keeps her still. Her pages' policy allows no style written into a page, so the motion
    is in site.css."""

    def test_her_moving_drawing_is_in_the_page_with_no_style_or_script_of_its_own(self):
        for path in ("/chat", "/budget", "/memory", "/diary"):
            with self.subTest(path):
                page = self.client.get(path).text
                mark = re.search(
                    r'<div class="mark"><span class="face">(<svg class="moving".*?</svg>)</span></div>', page
                )
                self.assertIsNotNone(mark)
                svg = mark.group(1)
                self.assertIn('aria-hidden="true"', svg)  # decorative, as her still picture was
                for never in ("style", "<script", "href", " on", "<image", "<foreignObject"):
                    self.assertNotIn(never, svg)
                self.assertIn(
                    "script-src 'self'; style-src 'self';",
                    self.client.get(path).headers["content-security-policy"],
                )

    def test_her_motion_is_in_the_stylesheet_and_stops_for_reduced_motion(self):
        css = self.client.get("/site.css").text
        svg = (owner.FILES / "fleur-moving.svg").read_text()
        for name in ("fHappy", "fSway", "fBlink", "fPetal"):
            self.assertIn(f"@keyframes {name}{{", css)
        for cls in set(re.findall(r'class="(fm\d+)"', svg)):
            self.assertIn(f".mark .moving .{cls} {{", css)
        self.assertIn(
            "@media (prefers-reduced-motion: reduce) { .mark .moving * { animation: none !important; } }", css
        )


class HerRepliesRead(Case):
    """Pim, Dec 29: "i dont get the need to italicize. fix also the ** ** parts". Her **words** show in bold with no
    stars, her lists as lists, her paragraphs apart, and nothing in italics; only escaped text is ever shaped."""

    def shown(self, parts, sources=()):
        return owner._reply_text({"parts": parts, "sources": list(sources)})

    def test_stars_become_bold_and_dashes_a_list(self):
        out = self.shown(
            [{"text": "What I'd look at:\n- **Japan trip:** it takes "}, {"source": 1}, {"text": " a month.\n- **Rent:** fine.\n\nThat's all."}],
            [{"value": "₱5,666.67"}],
        )  # fmt: skip
        self.assertEqual(
            out,
            '<div class="text"><p>What I&#x27;d look at:</p><ul><li><strong>Japan trip:</strong> it takes '
            '<b class="num">₱5,666.67</b> a month.</li><li><strong>Rent:</strong> fine.</li></ul>'
            "<p>That&#x27;s all.</p></div>",
        )
        self.assertNotIn("*", out)

    def test_no_italics_and_no_stray_star(self):
        out = self.shown([{"text": "Needs take "}, {"source": 1}, {"text": ", *maybe* more, and a stray ** here.\n### Next"}],
                         [{"value": "66.61%", "quote": True}])  # fmt: skip
        self.assertIn('<b class="num quote">66.61%</b>', out)
        self.assertIn(" maybe more", out)
        self.assertIn("<strong>Next</strong>", out)
        self.assertNotIn("*", out)
        self.assertNotIn("<em", out)
        css = self.client.get("/site.css").text
        self.assertIn(".chat .num.quote { font-weight: 700; }", css)
        self.assertNotIn("font-style: italic", css)

    def test_a_reply_or_a_value_can_make_no_other_markup(self):
        out = self.shown(
            [{"text": "**<script>x</script>** - <img src=x>\n- <a href=y>z</a>"}, {"source": 1}],
            [{"value": "**<b>v</b>**\nw", "quote": True}],
        )
        self.assertEqual(set(re.findall(r"<(/?[a-z]+)", out)), {"div", "/div", "p", "/p", "ul", "/ul", "li", "/li",
                                                                 "strong", "/strong", "b", "/b"})  # fmt: skip
        self.assertIn('<b class="num quote">&#42;&#42;&lt;b&gt;v&lt;/b&gt;&#42;&#42; w</b>', out)

    def test_one_plain_paragraph_stays_as_it_was(self):
        self.assertEqual(
            self.shown([{"text": "Yes, it was logged."}]), '<p class="text">Yes, it was logged.</p>'
        )


class OneTypeScale(Case):
    """Pim, Dec 29, after Pim's typography guide: every size on her pages is one of five named sizes in rem, one step
    clearly apart from the next; line heights are named too; bold is only 700 (her name, 800)."""

    FILES = ("/iphone.css", "/memory.css", "/site.css", "/panel.css")

    def test_the_scale_is_five_sizes_each_clearly_apart(self):
        css = self.client.get("/iphone.css").text
        found = {k: float(v) for k, v in re.findall(r"--type-([a-z]+): ([0-9.]+)rem;", css)}
        self.assertEqual(
            found, {"headline": 1.375, "title": 1.125, "body": 1.0, "label": 0.875, "caption": 0.75}
        )
        steps = sorted(found.values())
        for a, b in itertools.pairwise(steps):
            self.assertGreaterEqual((b - a) * 16, 2)  # 2px or more apart at the default size

    def test_every_size_and_line_height_is_from_the_scale(self):
        for name in self.FILES:
            with self.subTest(name):
                css = re.sub(r"/\*.*?\*/", "", self.client.get(name).text, flags=re.DOTALL)
                for size in re.findall(r"font-size:\s*([^;}]+)", css):
                    self.assertRegex(size.strip(), r"^var\(--type-[a-z]+\)$")
                for font in re.findall(r"(?<![-\w])font:\s*([^;}]+)", css):
                    self.assertTrue(font.strip() == "inherit" or "var(--type-" in font, font)
                for lead in re.findall(r"line-height:\s*([^;}]+)", css):
                    self.assertIn(
                        lead.strip(), {"var(--lead-tight)", "var(--lead-body)", "var(--lead-reading)", "1"}
                    )
                for weight in re.findall(r"font-weight:\s*([^;}]+)", css):
                    self.assertIn(weight.strip(), {"400", "700", "800", "400 700"})
                self.assertEqual(re.findall(r"font-size:\s*\d", css), [])
