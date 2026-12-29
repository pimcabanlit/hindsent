"""Her limits and the pause (build plan, Phase 8, task 4). Done when: each cap is hit on purpose and the site explains
why. Each limit is hit here on purpose in a daily run against a fake Gmail, Sheets and Pinecone: her hourly and daily
spend on Claude, her day's calls to Composio and to Pinecone, counted from her own trace, and the owner's pause, at
the start of a run and in the middle of one. Then her site's limits page says what stopped each run, and its switch
takes the same cross-site check as every other form of hers. No network."""

import ast
import io
import json
import os
import re
import shutil
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import timedelta
from pathlib import Path
from unittest import mock

from hindsent.core.settings import LimitSettings
from hindsent.domain import brief as brief_
from hindsent.domain import fleur
from hindsent.domain.brief import Brief
from hindsent.infrastructure.db.engine import open_db
from hindsent.infrastructure.db.owner.migrate import owner_db, upgrade_owner
from hindsent.infrastructure.db.owner.repository import Briefs, Diary, DiaryLine, Pauses, job
from hindsent.infrastructure.mail import LogWriter, MailReader, MailSettings, SheetSettings
from hindsent.infrastructure.memory import Memory
from hindsent.services import limits, owner, wake
from hindsent.services.trace import Tracer, tool_name
from hindsent.services.wake import WakeSettings

from .fake_sheets import BUDGET, PLANNER
from .test_changes_page import SITE, Site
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

    def test_her_own_inbox_has_its_own_cap(self):
        asked = []
        allowance = limits.Allowance(
            self.engine, LimitSettings(_env_file=None, agentmail_a_day=10, composio_a_day=10), lambda: SEVEN
        )
        ask = allowance.agentmail(Tracer(self.engine, lambda: SEVEN).agentmail(
            lambda method, path: asked.append((method, path)) or (200, {}, b"{}")))  # fmt: skip
        called(self.engine, SEVEN, "tool_gmail_fetch_emails", 20)  # Gmail's calls count for nothing here
        for n in range(10):
            ask("GET", "/messages?limit=100" if n == 0 else "/messages/%3Cm%40shop.example%3E")
        with self.assertRaises(limits.AgentMailDayCap):
            ask("DELETE", "/messages/%3Cm%40shop.example%3E")
        self.assertEqual((len(asked), allowance.refused["agentmail"]), (10, 1))
        used = limits.use(self.engine, SEVEN)
        self.assertEqual((used.agentmail_today, used.composio_today), (10, 20))
        lines = Diary(self.engine).recent(50)
        names = {k for line in lines for k in line.counts if k.startswith(("tool_agentmail", "why_"))}
        self.assertEqual(names, {"tool_agentmail_list", "tool_agentmail_get", "tool_agentmail_delete",
                                 "why_agentmail_day_cap"})  # fmt: skip
        self.assertNotIn("shop.example", repr(lines))  # a message's ID is never on a line


def fresh_engine(test):
    folder = Path(tempfile.mkdtemp())
    test.addCleanup(shutil.rmtree, folder)
    path = owner_db(folder)
    upgrade_owner(path)
    engine = open_db(path)
    test.addCleanup(engine.dispose)
    return engine


class LiveFile(unittest.TestCase):
    """Her limits are read again from one file at each check, so a change counts from her next call with no restart
    (services/limits.py, LiveLimits). Only a file its owner alone can write is trusted, and only one that passes the
    same check as LimitSettings; anything else leaves every limit at LimitSettings' own, and says why."""

    def setUp(self):
        self.folder = Path(tempfile.mkdtemp()) / "fleur"
        self.addCleanup(shutil.rmtree, self.folder.parent)
        self.folder.mkdir(mode=0o755)
        os.chmod(self.folder, 0o755)
        self.path = self.folder / "limits.json"
        self.live = limits.LiveLimits(self.path, os.getuid())
        env = {k: v for k, v in os.environ.items() if not k.startswith("HINDSENT_LIMITS_")}
        patcher = mock.patch.dict(os.environ, env, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)

    def put(self, text, mode=0o644):
        self.path.write_text(text)
        os.chmod(self.path, mode)

    def test_with_no_file_her_limits_are_the_codes(self):
        found = self.live.read()
        self.assertEqual((found.source, found.limits), ("code", LimitSettings()))
        self.assertEqual(found.limits.dollars_a_day, 5.0)

    def test_the_file_sets_what_it_names_and_the_environment_the_rest(self):
        self.put('{"dollars_a_day": 3, "composio_a_day": 120}')
        with mock.patch.dict(
            os.environ, {"HINDSENT_LIMITS_PINECONE_A_DAY": "50", "HINDSENT_LIMITS_DOLLARS_A_DAY": "9"}
        ):
            found = self.live.read()
        self.assertEqual(found.source, "file")
        self.assertEqual((found.limits.dollars_a_day, found.limits.dollars_an_hour, found.limits.composio_a_day,
                          found.limits.pinecone_a_day), (3.0, 4.0, 120, 50))  # fmt: skip
        self.assertIsNotNone(found.at)

    def test_each_check_reads_the_file_again(self):
        engine = fresh_engine(self)
        spent(engine, SEVEN - timedelta(hours=3), 2)
        self.assertIsNone(limits.room(engine, SEVEN, 2, self.live))
        self.put('{"dollars_a_day": 3.5}')  # lowered while she runs: the same object sees it
        self.assertEqual(limits.room(engine, SEVEN, 2, self.live), "spend_cap")
        self.put('{"dollars_a_day": 10, "dollars_an_hour": 1.5}')
        self.assertEqual(limits.room(engine, SEVEN, 1, self.live), None)
        spent(engine, SEVEN - timedelta(minutes=10), 1)
        self.assertEqual(limits.room(engine, SEVEN, 1, self.live), "hour_cap")
        self.path.unlink()  # back to the code's
        self.assertIsNone(limits.room(engine, SEVEN, 1, self.live))

    def test_the_allowance_reads_the_cap_before_each_call(self):
        engine, sent = fresh_engine(self), []
        allowance = limits.Allowance(engine, self.live, lambda: SEVEN)
        send = allowance.composio(Tracer(engine, lambda: SEVEN).composio(
            lambda action, body: sent.append(action) or (200, {}, b'{"successful": true, "data": {}}')))  # fmt: skip
        for _ in range(12):
            send("GMAIL_FETCH_EMAILS", b"{}")
        self.put('{"composio_a_day": 12}')  # lowered mid-run: the next call is held back
        with self.assertRaises(limits.ComposioDayCap) as said:
            send("GMAIL_FETCH_EMAILS", b"{}")
        self.assertIn("12 calls", str(said.exception))
        self.put('{"composio_a_day": 13}')
        send("GMAIL_FETCH_EMAILS", b"{}")
        self.assertEqual((len(sent), allowance.refused["composio"]), (13, 1))

    def test_a_file_she_cant_trust_leaves_every_limit_at_the_codes(self):
        cases = {
            "the file isn't root's alone": ('{"dollars_a_day": 1}', 0o664),
            "the file isn't root's alone ": ('{"dollars_a_day": 1}', 0o646),
            "unknown name 'dollars_a_dya'": ('{"dollars_a_dya": 1}', 0o644),
            "dollars_a_day isn't a number": ('{"dollars_a_day": "1"}', 0o644),
            "composio_a_day isn't a number": ('{"composio_a_day": true}', 0o644),
            "dollars_an_hour isn't a number": ('{"dollars_an_hour": NaN}', 0o644),
            "pinecone_a_day isn't a number": ('{"pinecone_a_day": Infinity}', 0o644),
            "outside its bounds: dollars_a_day": ('{"dollars_a_day": 50}', 0o644),
            "outside its bounds: composio_a_day": ('{"composio_a_day": 1.5}', 0o644),
            "not JSON": ('{"dollars_a_day": 1', 0o644),
            "not an object": ("[1]", 0o644),
            "too long": ('{"dollars_a_day": 1' + " " * 5000 + "}", 0o644),
        }
        for why, (text, mode) in cases.items():
            with self.subTest(why):
                self.put(text, mode)
                found = self.live.read()
                self.assertEqual(
                    (found.source, found.why, found.limits), ("refused", why.strip(), LimitSettings())
                )
        self.put('{"dollars_a_day": 1}')
        self.assertEqual(
            limits.LiveLimits(self.path, os.getuid() + 1).read().why, "the folder isn't root's alone"
        )
        os.chmod(self.folder, 0o777)
        self.assertEqual(self.live.read().why, "the folder isn't root's alone")
        os.chmod(self.folder, 0o755)
        self.path.unlink()
        other = self.folder / "elsewhere.json"
        other.write_text('{"dollars_a_day": 1}')
        self.path.symlink_to(other)  # a link isn't followed
        self.assertEqual(self.live.read().source, "refused")
        self.path.unlink()
        self.path.mkdir()
        self.assertEqual(self.live.read().source, "refused")

    def test_a_write_is_checked_first_and_lands_whole(self):
        limits.write(self.path, {"dollars_a_day": 2.5})
        self.assertEqual(oct(self.path.stat().st_mode & 0o777), "0o644")
        self.assertEqual(self.live.read().limits.dollars_a_day, 2.5)
        for given in ({"dollars_a_day": 21}, {"dollars_an_hour": 0}, {"nope": 1}, {"composio_a_day": 5}):
            with self.subTest(given), self.assertRaises(ValueError):
                limits.write(self.path, given)
        self.assertEqual(json.loads(self.path.read_text()), {"dollars_a_day": 2.5})  # unchanged
        self.assertEqual(
            [p.name for p in self.folder.iterdir()], ["limits.json"]
        )  # no half-written file left

    def command(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = limits.main(list(argv), self.live)
        return code, out.getvalue() + err.getvalue()

    def test_set_and_unset_change_the_file_from_her_next_call(self):
        self.assertEqual(
            self.command("set", "dollars_an_hour", "2"),
            (0, "dollars_an_hour 4.0 to 2.0, from her next call\n"),
        )
        self.assertEqual(self.command("set", "pinecone_a_day", "80")[0], 0)
        self.assertEqual(json.loads(self.path.read_text()), {"dollars_an_hour": 2.0, "pinecone_a_day": 80})
        self.assertEqual(self.live.now().dollars_an_hour, 2.0)
        code, said = self.command("set", "dollars_a_day", "25")  # past the code's ceiling
        self.assertEqual(code, 1)
        self.assertIn("outside its bounds: dollars_a_day; nothing changed", said)
        self.assertEqual(self.command("set", "composio_a_day", "1.5")[0], 1)
        self.assertEqual(
            self.command("unset", "dollars_an_hour"), (0, "dollars_an_hour 2.0 to 4.0, from her next call\n")
        )
        self.assertEqual(json.loads(self.path.read_text()), {"pinecone_a_day": 80})
        os.chmod(self.path, 0o666)
        code, said = self.command("set", "dollars_a_day", "1")  # a refused file isn't written over
        self.assertEqual(code, 1)
        self.assertIn("is refused (the file isn't root's alone)", said)

    def test_only_root_can_write_it_on_her_sprite(self):
        """On her Sprite the file and its folder are root's, and her site and her runs are `sprite`: the folder's
        own mode is what stops them, so a write by anyone else is refused before anything changes."""
        if os.getuid() == 0:
            self.skipTest("root writes any folder; the mode check above covers the rest")
        os.chmod(self.folder, 0o555)
        self.addCleanup(os.chmod, self.folder, 0o755)
        code, said = self.command("set", "dollars_a_day", "1")
        self.assertEqual(code, 1)
        self.assertIn("only root can write", said)

    def test_her_code_reads_her_limits_live_everywhere_they_are_checked(self):
        """Every place outside limits.py and the tests that checks a limit is given LiveLimits, not numbers read once
        at its start, so no service needs a restart for a change."""
        for path in sorted((APP / "services").glob("*.py")):
            if path.name == "limits.py":
                continue
            text = path.read_text()
            self.assertNotIn("LimitSettings()", text, path.name)

    def test_her_limits_page_says_where_the_numbers_come_from(self):
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder)
        from fastapi.testclient import TestClient

        config = owner.OwnerSettings(_env_file=None, site=SITE, public_key=folder / "none.txt")
        client = TestClient(owner.app(config, folder, self.live), follow_redirects=False)
        page = client.get("/limits").text
        self.assertIn(fleur.limits_spent(0, 5.0), page)
        self.assertIn(fleur.LIMITS_FROM_CODE.replace("'", "&#x27;"), page)
        self.put('{"dollars_a_day": 2, "composio_a_day": 40}')
        page = client.get("/limits").text  # the same site, no restart
        self.assertIn(fleur.limits_spent(0, 2.0), page)
        self.assertIn(fleur.limits_calls(0, 40, "your email and sheets"), page)
        at = owner._manila(self.live.read().at)
        self.assertIn(fleur.limits_from_file(at.date(), at.hour, at.minute), page)
        os.chmod(self.path, 0o666)
        page = client.get("/limits").text
        self.assertIn(fleur.limits_spent(0, 5.0), page)
        self.assertIn(fleur.LIMITS_REFUSED.replace("'", "&#x27;"), page)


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

    def test_a_lower_limit_in_her_file_holds_back_her_next_task_with_no_restart(self):
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder)
        os.chmod(folder, 0o755)
        live = limits.LiveLimits(folder / "limits.json", os.getuid())
        self.start()
        self.gmail.add(receipt(START + timedelta(hours=2)))
        spent(self.engine, SEVEN - timedelta(hours=5), 1)
        limits.write(live.path, {"dollars_a_day": 2.5})  # 1 spent + 2 for her task > 2.5
        ran = self.run_capped(live)
        self.assertEqual((ran.counts["spend_cap"], self.her.tasks), (1, []))
        self.assertEqual(self.note().trouble, "spend")
        limits.write(live.path, {"dollars_a_day": 3})  # raised: the same live limits, the next run
        self.now = SEVEN + timedelta(minutes=5)
        self.assertEqual(self.run_capped(live).counts["logged"], 1)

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
