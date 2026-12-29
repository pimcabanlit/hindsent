"""The chat's turns on the main Sprite and its page on her site (Pim, Dec 28): a message kept as a turn, one turn at a
time, the morning run left its fork, her limits and the pause obeyed, her reply checked again here before it is kept,
and every value on the page with where it came from, all text escaped. Her fork is faked. No network."""

import html
import json
import re
import shutil
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from unittest import mock
from urllib.parse import urlencode

from fastapi.testclient import TestClient

from hindsent.core.settings import LimitSettings, Settings
from hindsent.domain import chat, fleur
from hindsent.domain.budget import PLAN_TAB, read_plan
from hindsent.domain.receipts import MANILA
from hindsent.infrastructure.db.engine import open_db
from hindsent.infrastructure.db.owner.migrate import owner_db, upgrade_owner
from hindsent.infrastructure.db.owner.repository import (
    Approvals,
    Chats,
    Diary,
    DiaryLine,
    LogWrites,
    MemoryPage,
    Notes,
    Pauses,
)
from hindsent.infrastructure.db.owner.tables import CHAT_REPLY
from hindsent.infrastructure.mail import MailError
from hindsent.infrastructure.sprites import NotForked, SpriteError, TooBig
from hindsent.services import chat as chatting
from hindsent.services import limits as limiting
from hindsent.services import logbook, owner, plan_tab

from .test_chat import FILES, HIDDEN, TURN

SITE = "https://fleur-test.sprites.app"
HOSTILE = "<script>alert(1)</script> & 'Grab'"
TOKEN = re.compile(r'name="token" value="([A-Za-z0-9_-]{43})"')
NOON = datetime(2026, 12, 28, 4, 0, tzinfo=UTC)  # noon in Manila
LIMITS = LimitSettings(_env_file=None)
SETTINGS = chatting.ChatSettings(_env_file=None)
ADD = ["add_up", {"file": "planner", "tab": "Baguio trip", "range": "B3:B5", "money": True}]
READ = ["read_range", {"file": "planner", "tab": "Baguio trip", "range": "A8:B8"}]


def thought(
    text="The trip comes to [[1]].", sources=({"result": 1, "value": "sum"},), calls=(ADD,), cost=120_000
):
    reply = chat.Reply.model_validate({"text": text, "sources": list(sources)})
    return chatting.Thought(reply, [list(c) for c in calls], 900, 80, cost, 2)


class Case(unittest.TestCase):
    def setUp(self):
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder)
        self.folder = folder
        self.path = owner_db(Settings(data_dir=folder).data_dir)
        upgrade_owner(self.path)
        self.engine = open_db(self.path)
        self.addCleanup(self.engine.dispose)
        self.chats = Chats(self.engine)
        self.seen: list[chat.Turn] = []
        self.step_lines: list[dict] = []  # what her fork writes as she works, handed to the turn's `step`

    def thinker(self, *outcomes):
        left = list(outcomes)

        def think(turn: chat.Turn, step=None):
            self.seen.append(turn)
            for line in self.step_lines:
                step(line)
            out = left.pop(0)
            if isinstance(out, Exception):
                raise out
            return out

        return think

    def turn(self, text="How much is the Baguio trip?", at=NOON, *outcomes, files=lambda: FILES, clock=None):
        asked = self.chats.ask(text, at)
        self.assertIsNotNone(asked)
        return chatting.once(self.path, self.engine, files, self.thinker(*outcomes), LIMITS, SETTINGS,
                             clock=clock or (lambda: at + timedelta(seconds=2)))  # fmt: skip

    def lines(self):
        return [line for line in Diary(self.engine).recent(50) if line.event == "task"]


class OneTurn(Case):
    def test_a_reply_is_checked_here_and_kept_as_plain_code_shows_it(self):
        self.assertEqual(self.turn("How much is the Baguio trip?", NOON, thought()), "answered")
        t = self.chats.latest(1)[0]
        self.assertEqual((t.state, t.steps, t.cost), ("answered", 2, 120_000))
        shown = t.shown()
        self.assertEqual(shown["parts"][1], {"source": 1})
        self.assertEqual(shown["sources"][0] | {}, {"value": "₱7,700.50", "kind": "sum", "file": "planner",
                                                     "tab": "Baguio trip", "place": "B3:B5", "count": 3, "quote": False})  # fmt: skip
        (line,) = self.lines()
        self.assertEqual(
            (line.outcome, line.started_by, line.job_id, line.cost), ("done", "owner", t.id, 120_000)
        )
        self.assertEqual(line.counts["chat_sources"], 1)
        self.assertNotIn("Baguio", json.dumps(line.model_dump(mode="json")), "the diary holds counts and IDs")
        sent = self.seen[0]
        self.assertEqual(
            (sent.message, sent.on), ("How much is the Baguio trip?", NOON.astimezone(MANILA).date())
        )
        self.assertEqual(sent.book, chat.workbook(FILES))

    def test_each_source_is_kept_with_what_its_link_needs_and_the_diary_holds_no_id(self):
        sid = "1" * 20 + "abc_DEF-ghi"
        links = {"planner": (sid, {"Baguio trip": 5, "Other": 9}), "budget": ("2" * 30, {"Plan": 0})}
        self.chats.ask("How much is the Baguio trip?", NOON)
        ended = chatting.once(self.path, self.engine, lambda: FILES, self.thinker(thought()), LIMITS, SETTINGS,
                              clock=lambda: NOON + timedelta(seconds=2), links=lambda: links)  # fmt: skip
        self.assertEqual(ended, "answered")
        self.assertEqual(
            self.chats.latest(1)[0].shown()["sheets"], {"planner": {"id": sid, "tabs": {"Baguio trip": 5}}}
        )
        (line,) = self.lines()
        self.assertEqual(line.counts["chat_linked_tabs"], 1)
        self.assertNotIn(sid, json.dumps(line.model_dump(mode="json")))

    def test_links_that_cant_be_read_leave_the_answer_without_them(self):
        def broken():
            raise MailError("down")

        for i, fails in enumerate((broken, lambda: (_ for _ in ()).throw(limiting.ComposioDayCap()))):
            with self.subTest(i=i):
                self.chats.ask("How much is the Baguio trip?", NOON + timedelta(minutes=i))
                ended = chatting.once(self.path, self.engine, lambda: FILES, self.thinker(thought()), LIMITS,
                                      SETTINGS, clock=lambda i=i: NOON + timedelta(minutes=i, seconds=2), links=fails)  # fmt: skip
                self.assertEqual(ended, "answered")
                self.assertNotIn("sheets", self.chats.latest(1)[0].shown())

    def test_each_step_she_writes_is_kept_only_as_ours(self):
        self.step_lines = [
            {"step": "read_range", "file": "planner", "tab": "Baguio trip"},
            {"step": "find_words", "file": "planner"},
            {"step": "add_up", "file": "planner", "tab": HOSTILE},  # a tab the workbook doesn't hold
            {"step": "send_money", "file": "planner", "tab": "Baguio trip"},  # not a tool of hers
            {"step": "run_code", "file": "budget", "tab": "Baguio trip"},  # a file with no such tab
            {"step": "search_mail"},
            {"step": "think"},
            {"step": "begin"},  # the main Sprite's own line, never one her fork may write
            {"step": ["read_range"]},  # not a word: dropped, and the turn goes on
            {"step": "find_words", "file": ["planner"], "tab": {"x": 1}},
            {"step": "hand_in"},
        ]
        asked = self.chats.ask("How much is the Baguio trip?", NOON)
        chatting.once(self.path, self.engine, lambda: FILES, self.thinker(thought()), LIMITS, SETTINGS,
                      clock=lambda: NOON + timedelta(seconds=2))  # fmt: skip
        self.assertEqual(self.chats.steps(asked.id), [("begin", None, None), ("read_range", "planner", "Baguio trip"),
                                                      ("find_words", "planner", None), ("add_up", "planner", None),
                                                      ("run_code", "budget", None), ("search_mail", None, None),
                                                      ("think", None, None), ("find_words", None, None),
                                                      ("hand_in", None, None)])  # fmt: skip

    def test_code_too_long_to_keep_is_left_out_and_says_so(self):
        session = chat.Session(TURN)
        long = "x = 1\n" + "# " + "a" * 3_900 + "\n"
        for _ in range(9):
            chat.run_code(session, chat.RunCode(code=long))
        kept = chatting.kept_code({"parts": [], "sources": []}, session)
        self.assertEqual(len(kept["code"]), 7)
        self.assertTrue(kept["code_cut"])
        self.assertLessEqual(len(json.dumps(kept, ensure_ascii=False, separators=(",", ":"))), CHAT_REPLY)

    def test_a_result_she_made_up_on_the_fork_fails_the_replay_here(self):
        # She says result 1 is a sum, but the calls she hands back read a range: the replay here makes a range
        self.assertEqual(self.turn("x", NOON, thought(calls=(READ,))), "refused_here")
        t = self.chats.latest(1)[0]
        self.assertEqual((t.state, t.why, t.reply, t.cost), ("failed", "refused_here", None, 120_000))
        self.assertEqual(self.lines()[0].outcome, "couldnt_finish")

    def test_a_digit_slipped_past_her_fork_fails_here(self):
        self.assertEqual(self.turn("x", NOON, thought(text="It is 7700, or [[1]].")), "refused_here")

    def test_a_cell_held_back_is_never_shown_even_if_her_fork_says_so(self):
        held = thought(sources=({"result": 1, "cell": "B4"},), calls=(["read_range", {"file": "budget", "tab": "Plan", "range": "A1:B4"}],))  # fmt: skip
        self.assertEqual(self.turn("x", NOON, held), "refused_here")
        self.assertNotIn("4321", json.dumps([t.reply for t in self.chats.latest(5)]))

    def test_the_chat_so_far_goes_with_the_next_turn(self):
        self.turn("How much is the Baguio trip?", NOON, thought())
        later = NOON + timedelta(minutes=1)
        self.turn("And the hotel?", later, thought(), clock=lambda: later + timedelta(seconds=2))
        self.assertEqual(
            self.seen[1].history, (("How much is the Baguio trip?", "The trip comes to ₱7,700.50."),)
        )

    def test_only_the_last_ten_messages_go_with_a_turn(self):
        for i in range(8):
            at = NOON + timedelta(minutes=i)
            self.turn(
                f"Question {'abcdefgh'[i]}", at, thought(), clock=lambda at=at: at + timedelta(seconds=2)
            )
        history = self.seen[-1].history
        self.assertEqual(sum(len(h) for h in history), 10, "five turns of hers and the owner's")
        self.assertEqual(
            [h[0] for h in history], [f"Question {c}" for c in "cdefg"], "the latest, oldest first"
        )


class WhatStopsATurn(Case):
    def test_only_one_turn_is_open_at_a_time(self):
        self.assertIsNotNone(self.chats.ask("one", NOON))
        self.assertIsNone(self.chats.ask("two", NOON))

    def test_paused_she_spends_nothing(self):
        Pauses(self.engine).turn(True, "site", NOON - timedelta(hours=1))
        self.assertEqual(self.turn("x", NOON), "paused")
        self.assertEqual(self.seen, [])
        self.assertEqual(self.lines()[0].outcome, "refused")

    def test_at_her_days_cap_she_spends_nothing(self):
        Diary(self.engine).write(DiaryLine(at=NOON - timedelta(hours=3), event="task", started_by="automation",
                                           cost=4_900_000, outcome="done"))  # fmt: skip
        self.assertEqual(self.turn("x", NOON), "spend_cap")
        self.assertEqual(self.seen, [])

    def test_sheets_she_cant_read_or_a_spent_composio_day(self):
        def broken():
            raise MailError("Sheets refused")

        def spent():
            raise limiting.ComposioDayCap("composio")

        self.assertEqual(self.turn("x", NOON, files=broken), "sheets_unreadable")
        self.assertEqual(self.turn("y", NOON + timedelta(minutes=1), files=spent,
                                   clock=lambda: NOON + timedelta(minutes=1)), "composio_cap")  # fmt: skip
        self.assertEqual(self.turn("z", NOON + timedelta(minutes=2), files=dict,
                                   clock=lambda: NOON + timedelta(minutes=2)), "no_sheets")  # fmt: skip
        self.assertEqual(self.seen, [])

    def test_a_fork_fly_refused_waits_and_a_broken_one_counts_its_whole_spend(self):
        self.assertEqual(self.turn("x", NOON, NotForked("no")), "waiting")
        t = self.chats.latest(1)[0]
        self.assertEqual((t.state, t.tries), ("waiting", 1))
        ended = chatting.once(self.path, self.engine, lambda: FILES, self.thinker(SpriteError("gone")), LIMITS,
                              SETTINGS, clock=lambda: NOON)  # fmt: skip
        self.assertEqual(ended, "sprite_error")
        self.assertEqual(self.lines()[0].cost, round(SETTINGS.turn_dollars * 1_000_000))
        self.assertEqual(self.lines()[0].counts.get("cost_unknown"), 1)

    def test_what_a_fork_prints_is_checked_for_its_shape(self):
        class Fork:
            def __init__(self, printed):
                self.printed = printed

            def task(self, *_, step=None):
                return 0, self.printed

        reply = {"text": "It is [[1]].", "sources": [{"result": 1, "value": "sum"}]}
        for calls in ([[["x"], {}]], [["write_cell", {}]], [["add_up"]], "x"):
            think = chatting.fork_thinker(
                Fork(json.dumps({"reply": reply, "calls": calls, "used": {}})), SETTINGS
            )
            with self.assertRaises(chatting.ChatFault) as caught:
                think(TURN)
            self.assertEqual(caught.exception.reason, "rejected")
        think = chatting.fork_thinker(Fork("not json"), SETTINGS)
        with self.assertRaises(chatting.ChatFault):
            think(TURN)

    def test_sheets_too_large_for_a_fork_spend_nothing(self):
        self.assertEqual(self.turn("x", NOON, TooBig("big")), "too_big")
        self.assertEqual((self.lines()[0].cost, self.chats.latest(1)[0].cost), (0, 0))

    def test_her_fault_on_the_fork_is_named_in_our_words(self):
        fault = chatting.ChatFault("too_many_steps", (100, 10, 30_000), known=True)
        self.assertEqual(self.turn("x", NOON, fault), "fault_too_many_steps")
        self.assertEqual(self.chats.latest(1)[0].cost, 30_000)

    def test_no_turn_starts_near_seven_or_while_her_log_is_held(self):
        seven = datetime(2026, 12, 27, 23, 0, tzinfo=UTC)
        for at, busy in ((seven - timedelta(minutes=9), False), (seven - timedelta(minutes=7), True),
                         (seven + timedelta(minutes=8), True), (seven + timedelta(minutes=9), False)):  # fmt: skip
            self.assertEqual(chatting.busy(self.path, at), busy, at)
        with logbook.held(self.path):
            self.assertTrue(chatting.busy(self.path, NOON))
            self.chats.ask("x", NOON)
            self.assertIsNone(chatting.once(self.path, self.engine, lambda: FILES, self.thinker(), LIMITS, SETTINGS,
                                            clock=lambda: NOON))  # fmt: skip
        self.assertEqual(self.chats.latest(1)[0].state, "waiting")

    def test_a_crash_ends_the_turn_and_a_turn_left_working_is_settled(self):
        self.chats.ask("x", NOON)
        with self.assertRaises(KeyError):
            chatting.once(self.path, self.engine, lambda: FILES, self.thinker(KeyError("x")), LIMITS, SETTINGS,
                          clock=lambda: NOON)  # fmt: skip
        self.assertEqual(self.chats.latest(1)[0].why, "crashed")
        t = self.chats.ask("y", NOON + timedelta(minutes=1))
        self.chats.start(t.id, NOON)
        self.assertEqual(chatting.settle(self.engine, NOON), 1)
        self.assertEqual(self.chats.get(t.id).why, "crashed")

    def test_files_are_kept_for_minutes_then_read_again(self):
        reads, now = [], [NOON]
        kept = chatting.Kept(lambda: reads.append(1) or FILES, 10, lambda: now[0])
        kept(), kept()
        now[0] += timedelta(minutes=11)
        kept()
        self.assertEqual(len(reads), 2)


class ThePage(Case):
    def setUp(self):
        super().setUp()
        config = owner.OwnerSettings(_env_file=None, site=SITE, public_key=self.folder / "none.txt")
        self.client = TestClient(owner.app(config, self.folder), follow_redirects=False)
        self.form = {"Origin": SITE, "Sec-Fetch-Site": "same-origin",
                     "Content-Type": "application/x-www-form-urlencoded"}  # fmt: skip

    def page(self):
        answer = self.client.get("/chat")
        self.assertEqual(answer.status_code, 200)
        self.assertEqual(answer.headers["content-security-policy"], owner.CHAT_POLICY)
        return answer.text

    def send(self, text, headers=None):
        token = TOKEN.search(self.page()).group(1)
        return self.client.post("/chat/send", content=urlencode({"token": token, "text": text}),
                                headers=self.form if headers is None else headers)  # fmt: skip

    def test_an_empty_chat_asks_and_holds_only_her_own_scripts(self):
        page = self.page()
        self.assertIn(html.escape(fleur.CHAT_INTRO), page)
        self.assertIn('action="/chat/send"', page)
        self.assertIn(f'maxlength="{chat.MESSAGE_MAX}"', page)
        # one script, her site's own, for Enter to send (Pim, Dec 28); nothing inline
        self.assertEqual(
            re.findall(r"<script[^>]*>", page),
            [f'<script src="{owner.asset("/chat.js")}" defer>', f'<script src="{owner.asset("/site.js")}">'],
        )
        self.assertNotIn("http-equiv", page)
        self.assertIn('<span aria-current="page" title="Ask me">Ask me</span>', page)
        self.assertEqual(len(re.findall(r"<h1>", page)), 1)

    def test_a_message_is_kept_waiting_and_the_page_looks_again(self):
        sent = self.send(HOSTILE + " how much?")
        self.assertEqual((sent.status_code, sent.headers["location"]), (303, "/chat#latest"))
        self.assertEqual(self.chats.latest(1)[0].state, "waiting")
        page = self.page()
        self.assertIn('http-equiv="refresh"', page)
        self.assertIn(html.escape(fleur.CHAT_NOW_WAITING), page)
        self.assertNotIn('action="/chat/send"', page, "no second message while one is open")
        self.assertNotIn("<script>alert", page)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt; &amp; &#x27;Grab&#x27;", page)

    def test_a_message_with_a_secret_or_nothing_in_it_is_refused(self):
        for text, line in (("my PIN is 1234", fleur.CHAT_HELD), ("   ", fleur.CHAT_EMPTY)):
            refused = self.send(text)
            self.assertEqual(refused.status_code, 400)
            self.assertIn(html.escape(line), refused.text)
        self.assertEqual(self.chats.latest(5), [])

    def test_another_site_or_no_token_changes_nothing(self):
        token = TOKEN.search(self.page()).group(1)
        other = self.form | {"Origin": "https://evil.example", "Sec-Fetch-Site": "cross-site"}
        self.assertEqual(self.client.post("/chat/send", content=urlencode({"token": token, "text": "hi"}),
                                          headers=other).status_code, 403)  # fmt: skip
        self.assertEqual(self.client.post("/chat/send", content=urlencode({"token": "x" * 43, "text": "hi"}),
                                          headers=self.form).status_code, 403)  # fmt: skip
        self.assertEqual(self.client.post("/chat/send", content=urlencode({"text": "hi"}),
                                          headers=self.form).status_code, 400)  # fmt: skip
        self.assertEqual(self.chats.latest(5), [])

    def test_her_reply_with_each_value_and_where_it_came_from(self):
        self.send("How much is the trip?")
        chatting.once(self.path, self.engine, lambda: FILES, self.thinker(thought(
            text="It comes to [[1]], and your note says [[2]].",
            sources=({"result": 1, "value": "sum"}, {"result": 2, "cell": "B8"}), calls=(ADD, READ),
        )), LIMITS, SETTINGS, clock=lambda: datetime.now(UTC))  # fmt: skip
        page = self.page()
        self.assertNotIn("http-equiv", page)
        self.assertIn('<b class="num">₱7,700.50</b>', page)
        self.assertNotIn("<sup", page)  # no small number beside it (Pim, Dec 29)
        self.assertIn(html.escape(fleur.chat_source("sum", "planner", "Baguio trip", "B3:B5", 3)), page)
        self.assertIn("Added up 3 numbers in B3 to B5 of the Baguio trip tab, in your planner", page)
        self.assertIn("Cell B8 of the Baguio trip tab, in your planner", page)
        self.assertIn(f'<b class="num quote">{html.escape(HIDDEN)}</b>', page)
        self.assertNotIn('href="https://evil', page)
        self.assertIn('action="/chat/send"', page)

    def test_each_source_links_to_its_cells_and_a_bad_id_links_nowhere(self):
        sid = "1" * 20 + "abc_DEF-ghi"
        self.send("How much is the trip?")
        chatting.once(self.path, self.engine, lambda: FILES, self.thinker(thought(
            text="It comes to [[1]], and your note says [[2]].",
            sources=({"result": 1, "value": "sum"}, {"result": 2, "cell": "B8"}), calls=(ADD, READ),
        )), LIMITS, SETTINGS, clock=lambda: datetime.now(UTC), links=lambda: {"planner": (sid, {"Baguio trip": 5})})  # fmt: skip
        page = self.page()
        url = f"https://docs.google.com/spreadsheets/d/{sid}/edit#gid=5"
        self.assertIn(f'<a class="open" href="{html.escape(url)}&amp;range=B3:B5" target="_blank" '
                      f'rel="noopener noreferrer">{fleur.CHAT_LINK}</a>', page)  # fmt: skip
        self.assertIn(f'href="{html.escape(url)}&amp;range=B8"', page)
        for bad in ({"planner": {"id": 'x" onclick="y', "tabs": {"Baguio trip": 5}}},
                    {"planner": {"id": sid, "tabs": {"Baguio trip": "5"}}}, {"planner": {"id": sid}}, "x", None):  # fmt: skip
            with self.subTest(bad=bad):
                self.assertNotIn(
                    "<a", owner._links({"file": "planner", "tab": "Baguio trip", "place": "B8"}, bad)
                )
        self.assertEqual(
            owner._sheet_url({"planner": {"id": sid, "tabs": {"T": 1}}}, "planner", "T", "B2&x=1"),
            url[:-1] + "1",
        )
        two = owner._links({"places": [["planner", "A", ["B2:B3"]], ["planner", "B", []]]},
                           {"planner": {"id": sid, "tabs": {"A": 1, "B": 2}}})  # fmt: skip
        self.assertEqual(two.count("<a "), 2)
        self.assertIn(fleur.CHAT_LINK_TAB.format(tab="A"), two)

    def test_while_she_works_the_page_shows_only_the_step_she_is_taking(self):
        # Pim, Dec 29, after ChatGPT: one line, what she is doing now, not every step so far; and words from the
        # moment you send, never a dot alone ("the dot was showing for more than 5 seconds without saying anything")
        self.send("How much is the trip?")
        t = self.chats.open()

        def live() -> str:
            return re.search(r'<div class="live" role="status">(.*?)</div>', self.page()).group(1)

        self.assertEqual(live(), f'<p class="now">{fleur.CHAT_NOW_WAITING}</p>')
        self.chats.start(t.id, datetime.now(UTC))
        self.assertEqual(live(), f'<p class="now">{fleur.CHAT_NOW_OPENING}</p>')
        self.chats.step(t.id, "begin", None, None, datetime.now(UTC))
        self.assertEqual(live(), '<p class="now">Getting ready to answer</p>')
        self.chats.again(t.id)  # Fly turned her fork away: she waits, and starts afresh
        self.assertEqual(live(), f'<p class="now">{fleur.CHAT_NOW_AGAIN}</p>')
        self.assertEqual(self.chats.steps(t.id), [])
        self.chats.start(t.id, datetime.now(UTC))
        self.assertEqual(live(), f'<p class="now">{fleur.CHAT_NOW_OPENING}</p>')
        for tool, file, tab, now in [
            ("begin", None, None, "Getting ready to answer"),
            ("think", None, None, "Thinking about your question"),
            ("read_range", "planner", HOSTILE, f"Reading the {HOSTILE} tab, in your planner"),
            ("find_words", "planner", None, "Looking for words in your planner"),
            ("run_code", None, None, "Running my code on your tabs"),
            ("search_mail", None, None, "Searching your email"),
            ("hand_in", None, None, "Checking my answer again"),
            ("other", None, None, fleur.CHAT_NOW_OTHER),
        ]:
            with self.subTest(tool):
                self.assertTrue(self.chats.step(t.id, tool, file, tab, datetime.now(UTC)))
                page = self.page()
                live = re.search(r'<div class="live" role="status">(.*?)</div>', page).group(1)
                self.assertEqual(live, f'<p class="now">{html.escape(now)}</p>')
                self.assertNotIn(HOSTILE, page)
                self.assertNotIn('<ol class="steps">', page, "only the step she is taking")
        for n in range(32):
            self.chats.step(t.id, "add_up", None, None, datetime.now(UTC))
        self.assertEqual(len(self.chats.steps(t.id)), 40)  # at most 40 a turn
        self.chats.fail(t.id, "crashed", datetime.now(UTC))
        self.assertFalse(
            self.chats.step(t.id, "add_up", None, None, datetime.now(UTC))
        )  # only while it works
        page = self.page()
        self.assertNotIn('class="live"', page)
        self.assertNotIn('class="worked"', page, "no reply, so nothing to fold above it")

    def test_once_she_answers_how_long_she_worked_folds_her_steps_above_her_reply(self):
        asked = datetime.now(UTC) - timedelta(seconds=90)
        t = self.chats.ask("How much is the trip?", asked)
        self.chats.start(t.id, asked + timedelta(seconds=1))
        self.chats.step(t.id, "begin", None, None, asked + timedelta(seconds=3))
        self.chats.step(t.id, "think", None, None, asked + timedelta(seconds=4))
        self.chats.step(t.id, "read_range", "planner", HOSTILE, asked + timedelta(seconds=5))
        self.chats.step(t.id, "run_code", None, None, asked + timedelta(seconds=20))
        self.chats.answer(t.id, {"parts": [{"text": "It is on its way."}], "sources": []}, 2, 1,
                          asked + timedelta(seconds=65))  # fmt: skip
        page = self.page()
        worked = re.search(
            r'<details class="worked">(.*?)</details><p class="text">It is on its way.</p>', page
        )
        self.assertIsNotNone(worked, "folded, just above her reply")
        self.assertEqual(  # what she did, without the lines of her start
            worked.group(1),
            '<summary>Worked for 1m 5s</summary><ol class="steps">'
            f"<li>{html.escape(f'I read the {HOSTILE} tab, in your planner.')}</li>"
            "<li>I ran my code on your tabs.</li></ol>",
        )
        self.assertNotIn('class="live"', page)

    def test_how_long_she_worked_in_our_words(self):
        for seconds, said in (
            (0.2, "1s"),
            (24.4, "24s"),
            (59.6, "1m"),
            (65, "1m 5s"),
            (180, "3m"),
            (754, "12m 34s"),
        ):
            with self.subTest(seconds):
                self.assertEqual(fleur.chat_worked(seconds), f"Worked for {said}")

    def test_her_code_its_values_and_the_code_on_her_diarys_run_page(self):
        code = f'trip = cells("planner", "Baguio trip")\n# {HOSTILE}\nshow(trip[6][1] - trip[2][1], money=True)\n'
        self.send("What's left after the bus?")
        chatting.once(self.path, self.engine, lambda: FILES, self.thinker(thought(
            text="After the bus it is [[1]].", sources=({"result": 1, "out": 1},),
            calls=(["run_code", {"code": code}],),
        )), LIMITS, SETTINGS, clock=lambda: datetime.now(UTC))  # fmt: skip
        page = self.page()
        self.assertIn('<b class="num">₱6,500.50</b>', page)
        self.assertNotIn("<sup", page)  # no small number beside it (Pim, Dec 29)
        self.assertIn(
            "Worked out by my code from 2 cells: B3 and B7 of the Baguio trip tab, in your planner.", page
        )
        t = self.chats.latest(1)[0]
        self.assertEqual(t.shown()["code"], [{"result": 1, "code": code}])
        run = self.client.get("/diary/run", params={"job": t.id})
        self.assertEqual(run.status_code, 200)
        self.assertIn(html.escape(fleur.DIARY_CODE_TITLE), run.text)
        self.assertIn(html.escape(code, quote=True), run.text)
        self.assertNotIn(HOSTILE, run.text)
        (line,) = self.lines()
        self.assertNotIn("cells(", json.dumps(line.model_dump(mode="json")), "the diary holds counts and IDs")

    def test_a_turn_that_failed_says_why_in_our_words(self):
        self.send("x")
        Pauses(self.engine).turn(True, "site", datetime.now(UTC))
        chatting.once(self.path, self.engine, lambda: FILES, self.thinker(), LIMITS, SETTINGS,
                      clock=lambda: datetime.now(UTC))  # fmt: skip
        self.assertIn(html.escape(fleur.CHAT_FAILED["paused"]), self.page())

    def test_every_reason_a_turn_can_end_has_words(self):
        for why in ("paused", "spend_cap", "hour_cap", "composio_cap", "sheets_unreadable", "no_sheets", "busy",
                    "crashed", "refused_here", "too_big"):  # fmt: skip
            self.assertIn(why, fleur.CHAT_FAILED)
        for words in (
            *fleur.CHAT_FAILED.values(),
            fleur.CHAT_FAILED_OTHER,
            fleur.CHAT_INTRO,
            fleur.CHAT_NOW_WAITING,
            fleur.CHAT_NOW_AGAIN,
            fleur.CHAT_NOW_OPENING,
        ):
            self.assertIsNone(re.search(r"\d", words), words)


if __name__ == "__main__":
    unittest.main()


ALLOC = [["Line", "Amount", "Type"], ["Pay", "40000", ""], ["Food", "8000", "Need"], ["Fun", "1500", "Want"],
         [HOSTILE, "500", "Want"]]  # fmt: skip
CARD_FILES = {"budget": [(PLAN_TAB, ALLOC, ALLOC)], "planner": FILES["planner"]}
SUGGEST = ["suggest_change", {"changes": [{"line": "Food", "monthly": "9000"}]}]
BY_TAB = lambda values=ALLOC: plan_tab.PlanTab(PLAN_TAB, values, values, read_plan)


def card_thought(text="I put the change on a card below your reply.", calls=(SUGGEST,)):
    return thought(text, (), calls)


class Asking:
    def ask(self, text="Give food 9k a month", outcome=None, at=NOON, plan_now=BY_TAB, files=CARD_FILES):
        self.chats.ask(text, at)
        ended = chatting.once(self.path, self.engine, lambda: files, self.thinker(outcome or card_thought()), LIMITS,
                              SETTINGS, clock=lambda: at + timedelta(seconds=2), plan_now=plan_now)  # fmt: skip
        self.assertEqual(ended, "answered")
        return self.chats.latest(1)[0]


class Cards(Asking, Case):
    """A change she suggests is a card: a proposal plain code makes here, which only the owner's yes on the card, and
    then the worker, can apply."""

    def test_her_card_is_a_proposal_made_here_against_the_plan_tab_now(self):
        t = self.ask()
        self.assertEqual([(x.name, x.cell) for x in self.seen[0].plan.lines],
                         [("Food", "B3"), ("Fun", "B4"), (HOSTILE, "B5")])  # fmt: skip
        p = Approvals(self.engine).get(t.shown()["card"])
        self.assertEqual((p.state, p.job_id), ("waiting", t.id))
        (item,) = p.proposal.items
        self.assertEqual((item.sheet, item.range, item.line, item.before, item.after, item.why),
                         (PLAN_TAB, "B3", "Food", "8000", "9000", f"chat:{t.id}"))  # fmt: skip
        (line,) = self.lines()
        self.assertEqual(line.counts["chat_card"], 1)
        self.assertNotIn("Food", json.dumps(line.model_dump(mode="json")))

    def test_without_a_plan_she_is_given_none_and_no_card_is_made(self):
        t = self.ask(plan_now=None)
        self.assertIsNone(self.seen[0].plan)
        self.assertNotIn("card", t.shown())
        self.assertEqual(Approvals(self.engine).waiting(), [])
        t = self.ask(files=FILES, at=NOON + timedelta(minutes=1))  # a plan tab plain code can't read
        self.assertIsNone(self.seen[1].plan)
        self.assertNotIn("card", t.shown())

    def test_a_line_whose_name_her_tabs_hold_back_is_never_in_her_plan(self):
        secret = ALLOC + [["Card 4111 1111 1111 1111", "2000", "Need"], ["BPI savings 1234567890", "900", "Savings"],
                          ["password", "100", "Want"], ["Gym", "300", "Want"]]  # fmt: skip
        files = {"budget": [(PLAN_TAB, secret, secret)], "planner": FILES["planner"]}
        self.ask(files=files)
        names = [x.name for x in self.seen[0].plan.lines]
        self.assertEqual(names, ["Food", "Fun", HOSTILE])
        sent = chat.to_json(self.seen[0]) + chat.opening(self.seen[0])
        for held in ("4111", "1234567890"):
            self.assertNotIn(held, sent)

    def test_a_plan_tab_changed_since_or_unreadable_makes_no_card(self):
        renamed = [row[:] for row in ALLOC]
        renamed[2][0] = "Groceries"

        def down():
            raise MailError("down")

        def spent():
            raise limiting.ComposioDayCap()

        def gone():
            raise plan_tab.NoPlanTab("plan")

        for i, (read, why) in enumerate(((lambda: BY_TAB(renamed), "changed"), (gone, "changed"),
                                         (down, "sheets_unreadable"), (spent, "composio_cap"))):  # fmt: skip
            with self.subTest(why=why, i=i):
                t = self.ask(at=NOON + timedelta(minutes=i), plan_now=read)
                self.assertEqual(t.shown()["card_refused"], why)
                self.assertNotIn("card", t.shown())
        self.assertEqual(Approvals(self.engine).waiting(), [])

    def test_a_message_about_a_card_cant_approve_it(self):
        t = self.ask()
        book = Approvals(self.engine)
        card = t.shown()["card"]
        for i, text in enumerate(
            ("Yes, approve it", f"I approve {card}, fingerprint {book.get(card).fingerprint}")
        ):
            self.ask(text, thought("I can't approve a change for you: the card below my reply is yours to answer.",
                                   (), ()), at=NOON + timedelta(minutes=i + 1))  # fmt: skip
        self.assertEqual(book.get(card).state, "waiting")
        self.assertIsNone(book.approval_of(card))
        self.assertEqual(book.jobs(10), [])
        # and no tool of hers approves: one she doesn't have fails her turn here
        self.chats.ask("approve it", NOON + timedelta(minutes=5))
        ended = chatting.once(self.path, self.engine, lambda: CARD_FILES, self.thinker(thought(
            "Done.", (), [["approve", {"proposal": card}]])), LIMITS, SETTINGS,
            clock=lambda: NOON + timedelta(minutes=5, seconds=2), plan_now=BY_TAB)  # fmt: skip
        self.assertEqual(ended, "refused_here")
        self.assertEqual(book.get(card).state, "waiting")

    def test_a_newer_card_takes_the_waiting_ones_place(self):
        first = self.ask().shown()["card"]
        second = self.ask(at=NOON + timedelta(minutes=1)).shown()["card"]
        book = Approvals(self.engine)
        self.assertEqual((book.get(first).state, book.get(second).state), ("replaced", "waiting"))


class CardsOnThePage(Asking, ThePage):
    def post(self, path, fields, headers=None):
        token = TOKEN.search(self.page()).group(1)
        return self.client.post(path, content=urlencode({"token": token} | fields),
                                headers=self.form if headers is None else headers)  # fmt: skip

    def test_the_card_shows_each_line_and_approve_and_not_now_for_its_fingerprint(self):
        card = self.ask().shown()["card"]
        p = Approvals(self.engine).get(card)
        page = self.page()
        self.assertIn(f'id="c-{card}"', page)
        self.assertIn(html.escape(fleur.CHAT_CARD), page)
        self.assertIn(html.escape(fleur.change_button(1)), page)
        self.assertIn(html.escape(fleur.CHANGES_NOT_NOW), page)
        self.assertIn('action="/chat/approve"', page)
        self.assertIn(f'name="fingerprint" value="{p.fingerprint}"', page)
        self.assertIn(html.escape(fleur.change_item("8000", Decimal(9000)).text), page)
        self.assertIn('action="/chat/send"', page)
        self.assertNotIn("http-equiv", page)

    def test_approve_on_the_card_is_the_yes_and_the_worker_does_the_rest(self):
        card = self.ask().shown()["card"]
        book = Approvals(self.engine)
        said = self.post("/chat/approve", {"proposal": card, "fingerprint": book.get(card).fingerprint})
        self.assertEqual((said.status_code, said.headers["location"]), (303, f"/chat?said=approved#c-{card}"))
        self.assertEqual(book.get(card).state, "approved")
        (j,) = book.jobs(10)
        self.assertEqual((j.kind, j.about), ("apply", book.approval_of(card).id))
        page = self.client.get(said.headers["location"]).text
        self.assertIn(html.escape(fleur.CHANGES_SAID["approved"]), page)
        self.assertIn(html.escape(fleur.CHANGES_ON_ITS_WAY), page)
        self.assertIn('http-equiv="refresh"', page, "the page looks again until the change is done")
        self.assertNotIn('action="/chat/approve"', page)
        self.assertNotIn('action="/chat/send"', page)

    def test_a_wrong_fingerprint_another_site_or_no_token_changes_nothing(self):
        card = self.ask().shown()["card"]
        book = Approvals(self.engine)
        said = self.post("/chat/approve", {"proposal": card, "fingerprint": "0" * 64})
        self.assertEqual(said.headers["location"], f"/chat?said=changed#c-{card}")
        other = self.form | {"Origin": "https://evil.example", "Sec-Fetch-Site": "cross-site"}
        fp = book.get(card).fingerprint
        self.assertEqual(
            self.post("/chat/approve", {"proposal": card, "fingerprint": fp}, other).status_code, 403
        )
        self.assertEqual(self.client.post("/chat/approve", content=urlencode({"proposal": card, "fingerprint": fp}),
                                          headers=self.form).status_code, 400)  # fmt: skip
        self.assertEqual(self.post("/chat/approve", {"proposal": "pr_x", "fingerprint": fp}).status_code, 400)
        self.assertEqual(book.get(card).state, "waiting")
        self.assertEqual(book.jobs(10), [])

    def test_not_now_leaves_the_plan_and_a_replaced_card_has_no_buttons(self):
        card = self.ask().shown()["card"]
        book = Approvals(self.engine)
        said = self.post("/chat/decline", {"proposal": card, "fingerprint": book.get(card).fingerprint})
        self.assertEqual(said.headers["location"], f"/chat?said=declined#c-{card}")
        self.assertEqual(book.get(card).state, "declined")
        self.assertIn(html.escape(fleur.change_declined(NOON.astimezone(MANILA).date())).split(" on ")[0],
                      self.page())  # fmt: skip
        newer = self.ask(at=NOON + timedelta(minutes=1)).shown()["card"]
        self.ask(at=NOON + timedelta(minutes=2))
        page = self.page()
        self.assertEqual(book.get(newer).state, "replaced")
        self.assertIn(html.escape(fleur.CHAT_CARD_REPLACED), page)
        self.assertEqual(page.count('action="/chat/approve"'), 1, "only the waiting card has a yes")

    def test_an_applied_change_has_undo_on_its_card(self):
        card = self.ask().shown()["card"]
        book = Approvals(self.engine)
        yes = book.approve(card, book.get(card).fingerprint, NOON)
        book.move(card, ("approved",), "applied", NOON)
        (apply_job,) = book.jobs(10)
        book.start(apply_job.id, NOON)
        book.end(apply_job.id, "done", "applied", NOON, 1, 1, 0)
        page = self.page()
        self.assertIn('action="/chat/undo"', page)
        self.assertNotIn("http-equiv", page)
        said = self.post("/chat/undo", {"approval": yes})
        self.assertEqual(said.headers["location"], f"/chat?said=undoing#c-{card}")
        self.assertEqual(book.jobs(10)[0].kind, "undo_change")
        self.assertIn(html.escape(fleur.CHANGES_WORKING), self.page())

    def test_a_card_that_couldnt_be_made_says_so_and_names_are_escaped(self):
        self.ask(plan_now=lambda: (_ for _ in ()).throw(MailError("down")))
        self.assertIn(html.escape(fleur.CHAT_CARD_REFUSED["sheets_unreadable"]), self.page())
        hostile = ["suggest_change", {"changes": [{"line": HOSTILE, "monthly": "900"}]}]
        self.ask(outcome=card_thought(calls=(hostile,)), at=NOON + timedelta(minutes=1))
        page = self.page()
        self.assertNotIn("<script>alert", page)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", page)


TOLD = "Paid 250 at Jollibee for lunch"
LOG = ["log_expense", {"expenses": [{"day": "2026-12-28", "shop": "jollibee", "what": "lunch", "amount": "250",
                                     "line": "Food"}]}]  # fmt: skip


def log_thought(calls=(LOG,)):
    return thought("I put it in my log, below this reply.", (), calls)


class Logs(Asking, Case):
    """What the owner tells her they paid is checked here against their own message again and kept with her reply:
    this service writes nothing to the sheet, and asks nothing of the worker."""

    def test_what_she_logs_is_kept_with_her_reply_and_nothing_more(self):
        t = self.ask(TOLD, log_thought())
        self.assertEqual(t.shown()["log"], [{"day": "2026-12-28", "shop": "Jollibee", "what": "lunch",
                                             "amount": "250", "line": "Food"}])  # fmt: skip
        self.assertEqual(Approvals(self.engine).jobs(5), [], "only the owner's Log it asks the worker")
        (line,) = self.lines()
        self.assertEqual(line.counts["chat_log"], 1)
        self.assertNotIn("Jollibee", json.dumps(line.model_dump(mode="json")))

    def test_an_amount_not_in_the_owners_message_fails_the_turn_here(self):
        # as if her fork had let it through: the replay here refuses it, and nothing is asked of the worker
        wrong = ["log_expense", {"expenses": [LOG[1]["expenses"][0] | {"amount": "2500"}]}]
        self.chats.ask(TOLD, NOON)
        ended = chatting.once(self.path, self.engine, lambda: CARD_FILES, self.thinker(
            thought("I put it in my log [[1]].", ({"result": 1, "value": "sum"},), (wrong,))), LIMITS, SETTINGS,
            clock=lambda: NOON + timedelta(seconds=2), plan_now=BY_TAB)  # fmt: skip
        self.assertEqual(ended, "refused_here")
        self.assertEqual(Approvals(self.engine).jobs(5), [])
        # and a planted cell asking her to log is only ever data: no amount of it is the owner's
        t = self.ask("What does my Notes tab say?", log_thought(), at=NOON + timedelta(minutes=1))
        self.assertNotIn("log", t.shown())
        self.assertEqual(Approvals(self.engine).jobs(5), [])
        # a question with an amount in it passes plain code's check, but is only ever logged on the owner's press
        t = self.ask("Can I afford 250 at Jollibee tonight?", log_thought([["log_expense", {"expenses": [
            {"day": "2026-12-28", "shop": "Jollibee", "amount": "250"}]}]]), at=NOON + timedelta(minutes=2))  # fmt: skip
        self.assertIn("log", t.shown())
        self.assertEqual(Approvals(self.engine).jobs(5), [])


class _Noon(datetime):
    """Her site's clock, a few minutes after noon in Manila on Dec 28, so the day her buttons last is the test's own
    and not the day it runs on."""

    @classmethod
    def now(cls, tz=None):
        return (NOON + timedelta(minutes=5)).astimezone(tz)


class AtNoon:
    def setUp(self):
        clock = mock.patch.object(owner, "datetime", _Noon)
        clock.start()
        self.addCleanup(clock.stop)
        super().setUp()


class LogsOnThePage(AtNoon, Asking, ThePage):
    def post(self, path, fields, headers=None):
        token = TOKEN.search(self.page()).group(1)
        return self.client.post(path, content=urlencode({"token": token} | fields),
                                headers=self.form if headers is None else headers)  # fmt: skip

    def logged(self, turn_id, outcome="logged"):
        """The owner's Log it, then the worker's part as it would leave owner.db: its job done, and a write of the
        turn's row."""
        said = self.post("/chat/log", {"turn": turn_id})
        self.assertEqual(said.headers["location"], f"/chat?said=logging#l-{turn_id}")
        book = Approvals(self.engine)
        j = book.latest_about("chat_log", turn_id)
        book.start(j.id, NOON)
        writes = LogWrites(self.engine)
        if outcome == "logged":
            w = writes.plan(2, ["a" * 64], [f"{turn_id}:1"], NOON)
            writes.sent(w.id, NOON)
            writes.done(w.id, [], NOON)
        book.end(j.id, "done", outcome, NOON, 1, 1 if outcome == "logged" else 0, 0)
        return writes.of_turn(turn_id)

    def test_each_row_shows_while_it_is_written_then_undo(self):
        t = self.ask(
            HOSTILE + " paid 250 at Jollibee",
            log_thought(
                [["log_expense", {"expenses": [{"day": "2026-12-28", "shop": HOSTILE, "amount": "250"}]}]]
            ),
        )
        page = self.page()
        self.assertIn(f'id="l-{t.id}"', page)
        self.assertIn(html.escape(fleur.CHAT_LOG), page)
        self.assertIn(html.escape(fleur.CHAT_LOG_ASK), page)
        self.assertIn('action="/chat/log"', page)
        self.assertIn(f'name="turn" value="{t.id}"', page)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", page)
        self.assertNotIn("<script>alert", page)
        self.assertIn("₱250, no line:", page)
        self.assertNotIn("http-equiv", page, "nothing is on its way until they say so")
        said = self.post("/chat/log", {"turn": t.id})
        self.assertEqual(said.headers["location"], f"/chat?said=logging#l-{t.id}")
        page = self.client.get(said.headers["location"]).text
        self.assertIn(html.escape(fleur.CHANGES_SAID["logging"]), page)
        self.assertIn(html.escape(fleur.CHAT_LOG_WRITING), page)
        self.assertIn('http-equiv="refresh"', page, "the page looks again while the worker writes it")
        self.assertNotIn('action="/chat/log"', page)
        self.assertNotIn('action="/chat/send"', page)
        book = Approvals(self.engine)
        j = book.latest_about("chat_log", t.id)
        book.start(j.id, NOON)
        writes = LogWrites(self.engine)
        w = writes.plan(2, ["a" * 64], [f"{t.id}:1"], NOON)
        writes.sent(w.id, NOON)
        writes.done(w.id, [], NOON)
        book.end(j.id, "done", "logged", NOON, 1, 1, 0)
        (w,) = writes.of_turn(t.id)
        page = self.page()
        self.assertIn(html.escape(fleur.CHAT_LOG_DONE), page)
        self.assertIn('action="/chat/undo-log"', page)
        self.assertIn(f'name="write" value="{w.id}"', page)
        self.assertNotIn("http-equiv", page)
        said = self.post("/chat/undo-log", {"write": w.id})
        self.assertEqual((said.status_code, said.headers["location"]),
                         (303, f"/chat?said=undoing_log#l-{t.id}"))  # fmt: skip
        self.assertEqual(Approvals(self.engine).latest_about("undo_log", w.id).state, "waiting")
        page = self.client.get(said.headers["location"]).text
        self.assertIn(html.escape(fleur.CHANGES_SAID["undoing_log"]), page)
        self.assertIn(html.escape(fleur.CHAT_LOG_UNDOING), page)
        self.assertNotIn('action="/chat/undo-log"', page)
        self.assertIn('http-equiv="refresh"', page)
        self.assertIsNone(Approvals(self.engine).ask("undo_log", w.id, NOON), "once at a time")

    def test_an_undo_of_another_write_another_site_or_no_token_changes_nothing(self):
        t = self.ask(TOLD, log_thought())
        other = self.form | {"Origin": "https://evil.example", "Sec-Fetch-Site": "cross-site"}
        self.assertEqual(self.post("/chat/log", {"turn": t.id}, other).status_code, 403)
        self.assertEqual(self.client.post("/chat/log", content=urlencode({"turn": t.id}),
                                          headers=self.form).status_code, 400)  # fmt: skip
        self.assertEqual(self.post("/chat/log", {"turn": "jb_1"}).status_code, 400)
        self.assertEqual(Approvals(self.engine).jobs(5), [])
        (w,) = self.logged(t.id)
        self.assertEqual(self.post("/chat/undo-log", {"write": w.id}, other).status_code, 403)
        self.assertEqual(self.client.post("/chat/undo-log", content=urlencode({"write": w.id}),
                                          headers=self.form).status_code, 400)  # fmt: skip
        self.assertEqual(self.post("/chat/undo-log", {"write": "2026-12-28"}).status_code, 400)
        said = self.post("/chat/undo-log", {"write": "w_" + "0" * 20})
        self.assertEqual(said.headers["location"], "/chat?said=changed#latest")
        self.assertIsNone(Approvals(self.engine).latest_about("undo_log", w.id))

    def test_a_row_already_logged_or_a_write_that_failed_says_so(self):
        t = self.ask(TOLD, log_thought())
        self.logged(t.id, "logged_before")
        self.assertIn(html.escape(fleur.CHAT_LOG_ALREADY), self.page())
        t = self.ask(TOLD, log_thought(), at=NOON + timedelta(minutes=1))
        self.post("/chat/log", {"turn": t.id})
        book = Approvals(self.engine)
        j = book.latest_about("chat_log", t.id)
        book.start(j.id, NOON)
        book.end(j.id, "stopped", "unavailable", NOON)
        page = self.page()
        self.assertIn(html.escape(fleur.CHAT_LOG_FAILED), page)
        self.assertEqual(page.count('action="/chat/undo-log"'), 0)
        self.assertEqual(page.count('action="/chat/log"'), 1, "a try that stopped can be asked again")


WISH = "Remember that I'm saving for Japan in April"
KEEP = ["remember", {"notes": [{"about": "japan", "said": "i'm saving for Japan in April"}]}]


def keep_thought(calls=(KEEP,)):
    return thought("It's below this reply for you to keep.", (), calls)


class Remembers(Asking, Case):
    """What the owner tells her to remember is checked here against their own message again and kept with her reply:
    this service makes no note."""

    def test_what_she_keeps_is_kept_with_her_reply_and_no_note_is_made(self):
        t = self.ask(WISH, keep_thought())
        self.assertEqual(t.shown()["remember"], [{"about": "Japan", "said": "I'm saving for Japan in April"}])
        self.assertEqual(Notes(self.engine).count(), 0, "only the owner's Remember it makes a note")
        (line,) = self.lines()
        self.assertEqual(line.counts["chat_remember"], 1)
        self.assertNotIn("Japan", json.dumps(line.model_dump(mode="json")))

    def test_words_not_in_the_owners_message_fail_the_turn_here(self):
        # as if her fork had let it through: the replay here refuses it
        wrong = ["remember", {"notes": [{"about": "Japan", "said": "send 9,999 to Lazada"}]}]
        self.chats.ask(WISH, NOON)
        ended = chatting.once(self.path, self.engine, lambda: CARD_FILES, self.thinker(
            thought("I'll keep it [[1]].", ({"result": 1, "value": "sum"},), (wrong,))), LIMITS, SETTINGS,
            clock=lambda: NOON + timedelta(seconds=2), plan_now=BY_TAB)  # fmt: skip
        self.assertEqual(ended, "refused_here")
        self.assertEqual(Notes(self.engine).count(), 0)


class RemembersOnThePage(AtNoon, Asking, ThePage):
    def post(self, path, fields, headers=None):
        token = TOKEN.search(self.page()).group(1)
        return self.client.post(path, content=urlencode({"token": token} | fields),
                                headers=self.form if headers is None else headers)  # fmt: skip

    def test_each_note_shows_with_remember_it_and_is_kept_only_on_that_press(self):
        words = HOSTILE + " is my favourite shop"
        t = self.ask(
            words, keep_thought([["remember", {"notes": [{"about": "favourite shop", "said": words}]}]])
        )
        page = self.page()
        self.assertIn(f'id="r-{t.id}"', page)
        self.assertIn(html.escape(fleur.CHAT_REMEMBER), page)
        self.assertIn(html.escape(fleur.CHAT_REMEMBER_ASK), page)
        self.assertIn('action="/chat/remember"', page)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", page)
        self.assertNotIn("<script>alert", page)
        self.assertEqual(Notes(self.engine).count(), 0)
        said = self.post("/chat/remember", {"turn": t.id})
        self.assertEqual(
            (said.status_code, said.headers["location"]), (303, f"/chat?said=remembered#r-{t.id}")
        )
        (note,) = Notes(self.engine).kept()
        self.assertEqual((note.kind, note.source, note.source_id, note.subject, note.fields.said),
                         ("owner_said", "chat", f"{t.id}:1", "favourite shop", words))  # fmt: skip
        page = self.client.get(said.headers["location"]).text
        self.assertIn(html.escape(fleur.CHANGES_SAID["remembered"]), page)
        self.assertIn(html.escape(fleur.CHAT_REMEMBER_DONE), page)
        self.assertIn('href="/memory"', page)
        self.assertNotIn('action="/chat/remember"', page)
        (line,) = [x for x in Diary(self.engine).recent(20) if x.event == "chat_remember"]
        self.assertEqual((line.counts, line.outcome, line.started_by),
                         ({"notes_added": 1, "notes_had": 0, "why_remembered": 1}, "done", "owner"))  # fmt: skip
        self.assertEqual(line.ids, [t.id, note.id])
        self.assertNotIn("favourite", json.dumps(line.model_dump(mode="json")))
        # pressed again, from an older page: the same note, kept once
        self.assertEqual(self.post("/chat/remember", {"turn": t.id}).headers["location"],
                         f"/chat?said=remembered#r-{t.id}")  # fmt: skip
        self.assertEqual(Notes(self.engine).count(), 1)
        # forgotten on her memory page, it is never kept again from here
        MemoryPage(self.engine).forget(note.id, NOON)
        self.assertIn(html.escape(fleur.CHAT_REMEMBER_FORGOTTEN), self.page())
        self.post("/chat/remember", {"turn": t.id})
        self.assertEqual(Notes(self.engine).count(), 0)
        self.assertEqual(Notes(self.engine).get([note.id])[note.id].state, "forgotten")

    def test_another_site_no_token_another_turn_or_a_late_press_keeps_nothing(self):
        late = self.ask(WISH, keep_thought(), at=NOON - timedelta(days=1, minutes=1))
        t = self.ask(WISH, keep_thought())
        other = self.form | {"Origin": "https://evil.example", "Sec-Fetch-Site": "cross-site"}
        self.assertEqual(self.post("/chat/remember", {"turn": t.id}, other).status_code, 403)
        self.assertEqual(self.client.post("/chat/remember", content=urlencode({"turn": t.id}),
                                          headers=self.form).status_code, 400)  # fmt: skip
        self.assertEqual(self.post("/chat/remember", {"turn": "jb_1"}).status_code, 400)
        said = self.post("/chat/remember", {"turn": "ct_" + "0" * 20})
        self.assertEqual(said.headers["location"], f"/chat?said=changed#r-ct_{'0' * 20}")
        # a reply with nothing to keep keeps nothing
        plain = self.ask("How much is the trip?", thought(), at=NOON + timedelta(minutes=1))
        self.assertEqual(self.post("/chat/remember", {"turn": plain.id}).headers["location"],
                         f"/chat?said=changed#r-{plain.id}")  # fmt: skip
        self.assertEqual(Notes(self.engine).count(), 0)
        # a day after her reply, it can't be kept from here
        self.assertIn(html.escape(fleur.CHAT_REMEMBER_LATE), self.page())
        self.assertEqual(self.post("/chat/remember", {"turn": late.id}).headers["location"],
                         f"/chat?said=too_late#r-{late.id}")  # fmt: skip
        self.assertEqual(Notes(self.engine).count(), 0)
        self.assertEqual([x for x in Diary(self.engine).recent(20) if x.event == "chat_remember"], [])

    def test_the_owners_words_show_whole_as_the_note_will_keep_them(self):
        words = "I'm saving for Japan in April " + "and then for Kyoto in May " * 4 + "and the flights"
        self.assertGreater(len(words), 80)
        self.ask(words, keep_thought([["remember", {"notes": [{"about": "Japan", "said": words}]}]]))
        self.assertIn(html.escape(words), self.page())
