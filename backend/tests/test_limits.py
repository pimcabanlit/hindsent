"""Her limits and the pause (build plan, Phase 8, task 4). Done when: each cap is hit on purpose and the site explains
why. Each limit is hit here on purpose in a daily run against a fake Gmail, Sheets and Pinecone: her hourly and daily
spend on Claude, her day's calls to Composio and to Pinecone, counted from her own trace, and the owner's pause, at
the start of a run and in the middle of one. Then her site's limits page says what stopped each run, and its switch
takes the same cross-site check as every other form of hers. No network."""

import ast
import re
from datetime import timedelta
from pathlib import Path

from hindsent.core.settings import LimitSettings
from hindsent.domain import brief as brief_
from hindsent.domain import fleur
from hindsent.domain.brief import Brief
from hindsent.infrastructure.db.owner.repository import Briefs, Diary, DiaryLine, Pauses, job
from hindsent.infrastructure.mail import LogWriter, MailReader, MailSettings, SheetSettings
from hindsent.infrastructure.memory import Memory
from hindsent.services import limits, wake
from hindsent.services.trace import Tracer, tool_name
from hindsent.services.wake import WakeSettings

from .fake_sheets import BUDGET, PLANNER
from .test_changes_page import Site
from .test_memory import WithMemory, settings
from .test_wake import SEVEN, START, Case, receipt

APP = Path(__file__).resolve().parents[1] / "hindsent"
MANILA_MIDNIGHT = SEVEN - timedelta(hours=7)  # Dec 28, 0:00 Manila


def spent(engine, at, dollars):
    Diary(engine).write(DiaryLine(at=at, event="task", started_by="owner", cost=round(dollars * 1_000_000),
                                  outcome="done"))  # fmt: skip


def called(engine, at, tool, n=1):
    for _ in range(n):
        Diary(engine).write(DiaryLine(at=at, event="tool_call", started_by="owner", counts={tool: 1, "ms": 1},
                                      outcome="done"))  # fmt: skip


class Room(Case):
    """What her tasks spent, from the diary's task lines, by the Manila day and the last hour."""

    def test_a_task_needs_room_in_the_day_and_in_the_hour(self):
        caps = LimitSettings(_env_file=None, dollars_a_day=5, dollars_an_hour=4)
        self.assertIsNone(limits.room(self.engine, SEVEN, 2, caps))
        spent(self.engine, SEVEN - timedelta(minutes=30), 2.5)
        self.assertEqual(limits.room(self.engine, SEVEN, 2, caps), "hour_cap")  # 2.5 + 2 > 4
        self.assertIsNone(limits.room(self.engine, SEVEN, 1.5, caps))  # a smaller task fits
        self.assertIsNone(limits.room(self.engine, SEVEN + timedelta(minutes=31), 2, caps))  # an hour on
        spent(self.engine, SEVEN - timedelta(hours=3), 1)
        self.assertEqual(
            limits.room(self.engine, SEVEN + timedelta(minutes=31), 2, caps), "spend_cap"
        )  # 3.5 + 2
        self.assertIsNone(limits.room(self.engine, MANILA_MIDNIGHT + timedelta(days=1), 2, caps))  # a new day

    def test_the_days_limit_is_said_first(self):
        spent(self.engine, SEVEN - timedelta(minutes=5), 4.5)
        self.assertEqual(limits.room(self.engine, SEVEN, 2, LimitSettings(_env_file=None)), "spend_cap")

    def test_yesterdays_spend_and_calls_count_for_nothing_today(self):
        spent(self.engine, MANILA_MIDNIGHT - timedelta(minutes=1), 4)
        called(self.engine, MANILA_MIDNIGHT - timedelta(minutes=1), "tool_gmail_fetch_emails", 3)
        used = limits.use(self.engine, MANILA_MIDNIGHT + timedelta(minutes=30))
        self.assertEqual((used.spent_today, used.spent_this_hour, used.composio_today), (0, 4_000_000, 0))


class Calls(Case):
    """Her day's calls, counted from her trace's lines."""

    def test_each_call_is_counted_by_its_service_and_her_tools_on_a_fork_are_not(self):
        for tool in ("tool_gmail_fetch_emails", "tool_sheets_batch_get", "tool_other", "tool_pinecone_search",
                     "tool_pinecone_upsert", "tool_sprite_exec", "tool_keep_awake", "tool_hand_in"):  # fmt: skip
            called(self.engine, SEVEN, tool)
        used = limits.use(self.engine, SEVEN)
        self.assertEqual((used.composio_today, used.pinecone_today), (3, 2))

    def test_every_composio_action_of_ours_is_counted_as_one(self):
        """Every GMAIL_ and GOOGLESHEETS_ action in the mail module gets a trace name the count looks for."""
        actions = {
            node.value
            for node in ast.walk(ast.parse((APP / "infrastructure" / "mail.py").read_text()))
            if isinstance(node, ast.Constant) and isinstance(node.value, str)
            and re.fullmatch(r"(GMAIL|GOOGLESHEETS)_[A-Z_]+", node.value)
        }  # fmt: skip
        self.assertGreater(len(actions), 10)
        for action in actions:
            name = "tool_" + tool_name(action)
            self.assertTrue(name.startswith(("tool_gmail_", "tool_sheets_")), action)

    def test_the_allowance_refuses_at_the_cap_without_sending(self):
        sent = []
        allowance = limits.Allowance(
            self.engine, LimitSettings(_env_file=None, composio_a_day=10), lambda: SEVEN
        )
        send = allowance.composio(Tracer(self.engine, lambda: SEVEN).composio(
            lambda action, body: sent.append(action) or (200, {}, b'{"successful": true, "data": {}}')))  # fmt: skip
        called(
            self.engine, SEVEN, "tool_pinecone_search", 20
        )  # another service's calls count for nothing here
        for _ in range(10):
            send("GMAIL_FETCH_EMAILS", b"{}")
        with self.assertRaises(limits.ComposioDayCap):
            send("GMAIL_FETCH_EMAILS", b"{}")
        self.assertEqual((len(sent), allowance.refused["composio"]), (10, 1))
        self.assertEqual(limits.use(self.engine, SEVEN).composio_today, 10)  # the refused one has no line


class InTheRun(Case):
    """Each limit hit on purpose in a daily run."""

    def run_capped(self, caps=None, reader=None):
        mail_settings = MailSettings(_env_file=None, connector="custom_api/x", account_id="ca_m", user_id="u",
                                     address="demo@example.com")  # fmt: skip
        sheet_settings = SheetSettings(_env_file=None, connector="custom_api/x", account_id="ca_s", user_id="u",
                                       budget_id=BUDGET)  # fmt: skip
        caps = caps or LimitSettings(_env_file=None)
        trace, allowance = (
            Tracer(self.engine, lambda: self.now),
            limits.Allowance(self.engine, caps, lambda: self.now),
        )
        gmail = allowance.composio(trace.composio(self.gmail.send))
        sheets = allowance.composio(trace.composio(self.sheets.send))
        self.writer = LogWriter(sheet_settings, sheets, self.sheets.slept.append)
        return wake.wake(
            self.path, self.engine, lambda: MailReader(mail_settings, gmail, self.gmail.slept.append), self.writer,
            reader or self.her, lambda: self.now, "automation", WakeSettings(_env_file=None), self.lease,
            limits=caps,
        )  # fmt: skip

    def note(self) -> Brief:
        return Brief.from_row(Briefs(self.engine).get(SEVEN.astimezone(limits.MANILA).date()))

    def test_her_hourly_limit_on_claude_stops_a_task_and_the_note_says_so(self):
        self.start()
        self.gmail.add(receipt(START + timedelta(hours=2)))
        spent(self.engine, SEVEN - timedelta(minutes=40), 2.5)  # a run by hand, 40 minutes ago
        ran = self.run_capped()
        self.assertEqual((ran.counts["hour_cap"], ran.counts["waiting"], self.her.tasks), (1, 1, []))
        self.assertEqual(ran.counts["spend_cap"], 0)
        self.assertEqual(self.note().trouble, "spend_hour")
        self.assertIn("hourly limit", fleur.note(self.note())[1])
        self.assertEqual(brief_.tap(self.note()), "/limits")
        self.now = SEVEN + timedelta(hours=1)  # an hour on, the same day: room again
        self.assertEqual(self.run_capped().counts["logged"], 1)

    def test_her_daily_limit_on_claude_still_stops_a_task(self):
        self.start()
        self.gmail.add(receipt(START + timedelta(hours=2)))
        spent(self.engine, SEVEN - timedelta(hours=5), 3.5)
        ran = self.run_capped()
        self.assertEqual((ran.counts["spend_cap"], ran.counts["hour_cap"], self.her.tasks), (1, 0, []))
        self.assertEqual((self.note().trouble, brief_.tap(self.note())), ("spend", "/limits"))

    def test_the_days_calls_to_gmail_and_sheets_stop_the_run_where_it_is(self):
        self.start()
        self.gmail.add(receipt(START + timedelta(hours=2)))
        called(
            self.engine, SEVEN - timedelta(hours=1), "tool_sheets_values_update", 10
        )  # the worker's, today
        called(
            self.engine, MANILA_MIDNIGHT - timedelta(hours=1), "tool_gmail_fetch_emails", 50
        )  # yesterday's
        ran = self.run_capped(LimitSettings(_env_file=None, composio_a_day=10))
        self.assertEqual((ran.outcome, ran.counts["composio_day_cap"]), ("couldnt_finish", 1))
        self.assertEqual((self.gmail.actions(), self.sheets.actions()), ([], []))  # nothing more was sent
        self.assertEqual((self.tab(), self.outcomes(), self.her.tasks), ([], {}, []))
        self.assertEqual(self.note().trouble, "calls")
        self.assertIn("today's limit on calls", fleur.note(self.note())[1])
        self.now = SEVEN + timedelta(days=1)  # midnight in Manila gives a new day's calls
        ran = self.run_capped(LimitSettings(_env_file=None, composio_a_day=40))
        self.assertEqual((ran.outcome, ran.counts["logged"]), ("done", 1))
        self.assertLessEqual(limits.use(self.engine, self.now).composio_today, 40)

    def test_the_cap_comes_mid_run_and_the_run_stops_there(self):
        self.start()
        self.gmail.add(receipt(START + timedelta(hours=2)))
        quiet = self.run_capped()  # how many calls a run like this one makes
        used = limits.use(self.engine, self.now).composio_today
        self.gmail.add(receipt(START + timedelta(hours=3), n=1))
        self.now = SEVEN + timedelta(days=1)
        ran = self.run_capped(LimitSettings(_env_file=None, composio_a_day=used - 2))
        self.assertEqual(
            (quiet.outcome, ran.outcome, ran.counts["composio_day_cap"]), ("done", "couldnt_finish", 1)
        )
        self.assertEqual(limits.use(self.engine, self.now).composio_today, used - 2)  # never one past it

    def test_paused_the_run_does_nothing_and_the_note_says_so(self):
        self.start()
        self.gmail.add(receipt(START + timedelta(hours=2)))
        self.assertTrue(Pauses(self.engine).turn(True, "site", SEVEN - timedelta(hours=9)))
        ran = self.run_capped()
        self.assertEqual((ran.outcome, ran.counts["paused"]), ("refused", 1))
        self.assertEqual((self.gmail.actions(), self.sheets.actions(), self.her.tasks), ([], [], []))
        self.assertEqual(self.lease.calls, [])  # not even a lease
        self.assertFalse([k for k in ran.counts if k.startswith("step_")])
        self.assertEqual(Diary(self.engine).tool_calls_since(("tool_*",), START), 0)
        self.assertEqual((self.note().trouble, brief_.tap(self.note())), ("paused", "/limits"))
        self.assertIn("You paused me", fleur.note(self.note())[1])
        Pauses(self.engine).turn(False, "site", SEVEN + timedelta(minutes=5))
        self.now = SEVEN + timedelta(minutes=10)
        self.assertEqual(self.run_capped().counts["logged"], 1)

    def test_paused_mid_run_she_logs_what_she_read_and_stops_before_the_next_step(self):
        self.start()
        for n in range(25):  # two tasks of receipts
            self.gmail.add(receipt(START + timedelta(hours=2, minutes=n), n=n))

        def pausing(batch, lines, now, remembered=()):
            reading = self.her(batch, lines, now, remembered)
            Pauses(self.engine).turn(True, "site", now)  # the owner pauses her while the first task runs
            return reading

        ran = self.run_capped(reader=pausing)
        self.assertEqual((ran.outcome, ran.counts["paused"], len(self.her.tasks)), ("couldnt_finish", 1, 1))
        self.assertEqual(
            (ran.counts["rows_written"], ran.counts["logged"], ran.counts["waiting"]), (20, 20, 5)
        )
        self.assertEqual(len(self.tab()), 20)  # what she read is logged, and its mail marked handled
        self.assertEqual(ran.counts["step_record"], 1)
        self.assertNotIn("step_planner", ran.counts)
        self.assertEqual(self.note().trouble, "paused")
        Pauses(self.engine).turn(False, "command", SEVEN + timedelta(minutes=5))
        self.now = SEVEN + timedelta(minutes=10)
        ran = self.run_capped()
        self.assertEqual((ran.counts["logged"], len(self.tab())), (5, 25))  # the rest, once, nothing twice


class MemoryInTheRun(WithMemory):
    def test_the_days_calls_to_pinecone_leave_her_working_without_her_memory(self):
        called(self.engine, SEVEN - timedelta(hours=2), "tool_pinecone_upsert", 10)
        caps = LimitSettings(_env_file=None, pinecone_a_day=10)
        allowance = limits.Allowance(self.engine, caps, lambda: self.now)
        trace = Tracer(self.engine, lambda: self.now)
        mail_settings = MailSettings(_env_file=None, connector="custom_api/x", account_id="ca_m", user_id="u",
                                     address="demo@example.com")  # fmt: skip
        sheet_settings = SheetSettings(_env_file=None, connector="custom_api/x", account_id="ca_s", user_id="u",
                                       budget_id=BUDGET, planner_id=PLANNER)  # fmt: skip
        ran = wake.wake(
            self.path, self.engine, lambda: MailReader(mail_settings, self.gmail.send, self.gmail.slept.append),
            LogWriter(sheet_settings, self.sheets.send, self.sheets.slept.append), self.her, lambda: self.now,
            "automation", WakeSettings(_env_file=None), self.lease, None, None,
            lambda: Memory(settings(), allowance.pinecone(trace.pinecone(self.index.send)), self.index.slept.append),
            limits=caps,
        )  # fmt: skip
        self.assertIn(ran.outcome, ("done", "nothing_to_do"))
        self.assertEqual((ran.counts["memory_unavailable"], ran.counts["pinecone_day_cap"]), (1, 1))
        self.assertEqual((self.index.calls, allowance.refused["pinecone"]), ([], 1))
        self.assertTrue(self.book.kept())  # her notes wait for the next day's sync


class LimitsPage(Site):
    """Her site's limits page: the switch, today's use, and what stopped each run."""

    def test_it_shows_todays_use_against_each_limit(self):
        now = self.now
        spent(self.engine, now - timedelta(minutes=10), 0.25)
        called(self.engine, now - timedelta(minutes=10), "tool_gmail_fetch_emails", 7)
        called(self.engine, now - timedelta(minutes=10), "tool_pinecone_search", 3)
        page = self.page("/limits").text
        self.assertIn(fleur.LIMITS_WORKING.replace("'", "&#x27;"), page)
        self.assertIn(fleur.limits_spent(250_000, 5.0), page)
        self.assertIn(fleur.limits_spent_hour(250_000, 4.0), page)
        self.assertIn(fleur.limits_calls(7, 300, "your email and sheets"), page)
        self.assertIn(fleur.limits_calls(3, 300, "my memory"), page)
        self.assertIn(fleur.LIMITS_NONE, page)
        self.assertIn('<span aria-current="page">My limits</span>', page)  # in the row of her pages

    def test_it_explains_what_stopped_each_run_and_links_its_steps(self):
        diary = Diary(self.engine)
        for job_id, counts, outcome in (("j_hour", {"hour_cap": 1, "tasks_left": 1}, "done"),
                                        ("j_calls", {"composio_day_cap": 1}, "couldnt_finish"),
                                        ("j_paused", {"paused": 1}, "refused"),
                                        ("j_fine", {"logged": 2}, "done")):  # fmt: skip
            diary.write(DiaryLine(at=SEVEN, event="wake_up", started_by="automation", job_id=job_id, counts=counts,
                                  outcome=outcome))  # fmt: skip
        page = self.page("/limits").text
        at = SEVEN.astimezone(limits.MANILA)
        for why in ("my hourly limit on what I may spend thinking", "my daily limit on calls to your email and sheets",
                    "your pause"):  # fmt: skip
            self.assertIn(fleur.limits_stopped(at.date(), at.hour, at.minute, [why]), page)
        self.assertEqual(page.count(fleur.LIMITS_FOLLOW), 3)
        self.assertIn("/diary/run?job=j_hour", page)
        self.assertNotIn("j_fine", page)

    def test_the_switch_pauses_her_and_turns_her_back_on(self):
        answer = self.post("/limits/pause", {"token": self.token("/limits")})
        self.assertEqual((answer.status_code, answer.headers["location"]), (303, "/limits?said=paused"))
        self.assertTrue(limits.paused(self.engine))
        page = self.page("/limits?said=paused").text
        self.assertIn(fleur.LIMITS_SAID["paused"], page)
        self.assertIn(fleur.LIMITS_RESUME, page)
        self.assertIn("I&#x27;m paused. You paused me from this page", page)
        (line,) = [d for d in Diary(self.engine).recent(5) if d.event == "pause"]
        self.assertEqual((line.started_by, line.counts), ("owner", {"from_site": 1}))
        self.assertIn("My pause", self.page("/diary").text)
        answer = self.post("/limits/resume", {"token": self.token("/limits")})
        self.assertEqual(answer.headers["location"], "/limits?said=working")
        self.assertFalse(limits.paused(self.engine))
        answer = self.post(
            "/limits/resume", {"token": self.token("/limits")}
        )  # already working: nothing written
        self.assertEqual(answer.headers["location"], "/limits?said=changed")
        self.assertEqual([d.event for d in Diary(self.engine).recent(5)], ["resume", "pause"])

    def test_the_switch_takes_the_same_cross_site_check(self):
        token = self.token("/limits")
        for headers in ({**self.form, "Origin": "https://evil.example"}, {**self.form, "Sec-Fetch-Site": "cross-site"},
                        {k: v for k, v in self.form.items() if k != "Origin"}):  # fmt: skip
            self.assertEqual(self.post("/limits/pause", {"token": token}, headers).status_code, 403)
        self.assertEqual(self.post("/limits/pause", {"token": "x" * 43}).status_code, 403)  # a made-up token
        self.assertEqual(self.post("/limits/pause", {"token": token, "more": "1"}).status_code, 400)
        self.assertFalse(limits.paused(self.engine))
        self.assertEqual(self.post("/limits/pause", {"token": token}).status_code, 303)
        self.assertEqual(self.post("/limits/resume", {"token": token}).status_code, 403)  # used once
        self.assertTrue(limits.paused(self.engine))

    def test_a_command_on_the_sprite_turns_the_same_switch(self):
        with job("j_cmd", "owner"):
            Pauses(self.engine).turn(True, "command", self.now)
        self.assertIn("with a command on my Sprite", self.page("/limits").text)
        self.assertIn("From a command on my Sprite.", self.page("/diary").text)
