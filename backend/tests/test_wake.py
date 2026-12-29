"""Fleur's daily run (build plan, Phase 4, task 1). Done when: from asleep, a new receipt is logged by the next run;
running it twice logs nothing more; a skipped day is caught up. Against a fake Gmail and a fake Sheets shaped like the
real ones, and a stand-in for her reading on the fork. No network."""

import json
import re
import shutil
import tempfile
import unittest
from datetime import UTC, date, datetime, timedelta
from email.message import EmailMessage
from pathlib import Path

from sqlalchemy import select

from hindsent.core.settings import LimitSettings
from hindsent.domain.receipts import Read, Readings
from hindsent.domain.standing import Change, Changes
from hindsent.infrastructure.db.engine import open_db
from hindsent.infrastructure.db.owner.migrate import owner_db, upgrade_owner
from hindsent.infrastructure.db.owner.repository import (
    Approvals,
    Diary,
    DiaryLine,
    MailSeen,
    Schedule,
    Standings,
)
from hindsent.infrastructure.db.owner.tables import MailSeenRow
from hindsent.infrastructure.mail import (
    InboxReader,
    InboxSettings,
    LogWriter,
    MailReader,
    MailSettings,
    SheetReader,
    SheetSettings,
)
from hindsent.infrastructure.sprites import SpriteError, Unsure
from hindsent.services import apply as applying
from hindsent.services import logbook, wake
from hindsent.services.wake import ReadFault, Reading, WakeSettings

from .fake_gmail import FakeGmail
from .fake_sheets import BUDGET, FakeSheets
from .test_inbox import INBOX, OWNER, FakeAgentMail, confirmation, forward, ours

START = datetime(2026, 12, 26, 16, tzinfo=UTC)  # Dec 27, 0:00 Manila: where the owner tells her to start
SEVEN = datetime(2026, 12, 27, 23, tzinfo=UTC)  # Dec 28, 7:00 Manila
PLAN = [["Line", "Amount", "Type"], ["Pay", "30,000", ""], ["Groceries", "6,000", "Need"],
        ["Eating out", "3,000", "Want"]]  # fmt: skip
LINES = ("Groceries", "Eating out")


def receipt(at, shop="Kalapati Cafe", pesos="185.00", n=None, **headers) -> bytes:
    m = EmailMessage()
    m["From"] = headers.pop("From", f'"{shop}" <receipts@{re.sub(r"[^a-z]", "", shop.lower())}.example>')
    m["To"] = "Andi Navarro <andi@example.com>"
    m["Date"] = at
    tag = f"{at:%d%H%M}" if n is None else str(n)
    m["Subject"] = headers.pop("Subject", f"Your receipt {tag}")
    m["Message-ID"] = f"<{tag}-{shop.replace(' ', '')}@shop.example>"
    m.set_content(headers.pop("text", f"{shop}\nOrder {tag}\nTotal ₱{pesos}\n"))
    return m.as_bytes()


class Her:
    """Reads each receipt as an expense from the shop in its sender's name, for the amount after its peso sign. Plain
    code checks every reading against the email, as it does hers."""

    def __init__(self):
        self.tasks, self.fail_on, self.wrong, self.notes = [], set(), set(), []

    def __call__(self, batch, lines, now, remembered=()) -> Reading:
        self.tasks.append([r.message_id for r in batch])
        self.notes.append(list(remembered))
        if len(self.tasks) in self.fail_on:
            raise ReadFault("too_slow", 10, 2, 30_000)
        out = []
        for r in batch:
            amount = re.search(r"₱([\d,.]+)", r.text)
            if amount is None:
                out.append(Read(number=r.number, kind="not_money"))
                continue
            pesos = amount[1].replace(",", "")
            if r.message_id in self.wrong:
                pesos = "999.00"
            line = "Groceries" if "Market" in r.name else "Eating out"
            out.append(
                Read(number=r.number, kind="expense", shop=r.name, amount=pesos, currency="PHP", line=line)
            )
        return Reading(Readings(readings=out), tokens_in=1_000, tokens_out=200, cost=55_000)


class Lease:
    def __init__(self):
        self.calls, self.left = [], 0  # forks a killed run left, which the next sweep deletes

    def sweep(self):
        self.calls.append(("sweep",))
        swept, self.left = self.left, 0
        return swept

    def keep_awake(self, minutes):
        self.calls.append(("keep", minutes))
        return True

    def release(self):
        self.calls.append(("release",))
        return True


class Case(unittest.TestCase):
    def setUp(self):
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder)
        self.path = owner_db(folder)
        upgrade_owner(self.path)
        self.engine = open_db(self.path)
        self.addCleanup(self.engine.dispose)
        self.gmail, self.sheets, self.her, self.lease = FakeGmail(), FakeSheets(), Her(), Lease()
        self.sheets.tabs["Recurring Allocations"] = [list(r) for r in PLAN]
        self.now = SEVEN
        self.seen = MailSeen(self.engine)

    def run_once(self, at=None, reader=None, mapper=None, mail=None, **limits):
        self.now = at or self.now
        mail_settings = MailSettings(
            _env_file=None,
            connector="custom_api/x",
            account_id="ca_m",
            user_id="u",
            address="demo@example.com",
        )
        sheet_settings = SheetSettings(
            _env_file=None, connector="custom_api/x", account_id="ca_s", user_id="u", budget_id=BUDGET
        )
        self.writer = LogWriter(sheet_settings, self.sheets.send, self.sheets.slept.append)
        spend = {k: limits.pop(k) for k in list(limits) if k in LimitSettings.model_fields}
        return wake.wake(
            self.path, self.engine, mail or (lambda: MailReader(mail_settings, self.gmail.send, self.gmail.slept.append)),
            self.writer, reader or self.her, lambda: self.now, "automation", WakeSettings(_env_file=None, **limits),
            self.lease, mapper=mapper, limits=LimitSettings(_env_file=None, **spend),
        )  # fmt: skip

    def start(self, since=START):
        self.seen.start(since, START)

    def tab(self):
        return self.sheets.tabs["Fleur"][1:]

    def outcomes(self):
        with self.engine.connect() as db:
            return dict(db.execute(select(MailSeenRow.message_id, MailSeenRow.outcome)).all())

    def diary(self):
        """The run's lines, its steps and calls aside (test_trace.py follows those)."""
        return list(reversed(Diary(self.engine).recent(200, details=False)))


class TheDailyRun(Case):
    def test_from_asleep_a_new_receipt_is_logged_by_the_next_run(self):
        self.start()
        sent = self.gmail.add(receipt(START + timedelta(hours=10)))
        ran = self.run_once()
        self.assertEqual(ran.outcome, "done")
        self.assertEqual(len(self.tab()), 1)
        _, shop, _, amount, currency, pesos, line, source = self.tab()[0]
        self.assertEqual(
            (shop, amount, currency, pesos, line, source),
            ("Kalapati Cafe", 185.0, "PHP", 185.0, "Eating out", sent),
        )
        self.assertEqual(self.outcomes(), {sent: "logged"})
        cursor = self.seen.cursor()
        self.assertEqual(
            (cursor.since, cursor.set_by, cursor.job_id), (START + timedelta(hours=10), "run", ran.job_id)
        )
        self.assertEqual(ran.counts["logged"], 1)
        self.assertEqual(ran.counts["tasks"], 1)
        self.assertEqual(self.lease.calls, [("keep", 30), ("sweep",), ("release",)])
        lines = self.diary()
        self.assertEqual([(d.event, d.outcome) for d in lines], [("task", "done"), ("wake_up", "done")])
        self.assertEqual((lines[0].tokens_in, lines[0].tokens_out, lines[0].cost), (1_000, 200, 55_000))
        self.assertEqual(lines[1].job_id, ran.job_id)

    def test_the_month_is_counted_for_her_site_after_she_logs(self):
        self.start()
        self.gmail.add(receipt(START + timedelta(hours=10)))
        ran = self.run_once()
        self.assertEqual((ran.counts["standing_kept"], ran.counts["standing_problems"]), (1, 0))
        kept = Standings(self.engine).get(date(2026, 12, 1))  # Dec 28 in Manila
        self.assertEqual(
            (kept.verdict, kept.pay, kept.no_line, kept.job_id), ("in_budget", 3_000_000, 0, ran.job_id)
        )
        spent = {x.name: (x.budget, x.spent) for x in kept.lines}
        self.assertEqual(spent["Eating out"][1], 18_500)  # the receipt she logged this morning
        self.assertEqual(spent["Groceries"], (600_000, 0))

    def test_her_tab_out_of_reach_for_her_site_changes_nothing_and_the_run_goes_on(self):
        self.start()
        step = wake.site_copy.step
        wake.site_copy.step = lambda *_: {"standing_unread": 1}
        try:
            ran = self.run_once()
        finally:
            wake.site_copy.step = step
        self.assertEqual((ran.outcome, ran.counts["standing_unread"]), ("nothing_to_do", 1))
        self.assertIsNone(Standings(self.engine).get(date(2026, 12, 1)))

    def test_running_it_twice_logs_nothing_more(self):
        self.start()
        self.gmail.add(receipt(START + timedelta(hours=10)))
        self.run_once()
        before, tasks = self.sheets.snapshot(), len(self.her.tasks)
        ran = self.run_once(SEVEN + timedelta(minutes=5))
        self.assertEqual(ran.outcome, "nothing_to_do")
        self.assertEqual(self.sheets.snapshot(), before)
        self.assertEqual(len(self.her.tasks), tasks)  # nothing went to her, so nothing was paid for
        self.assertEqual(self.sheets.actions().count("GOOGLESHEETS_SPREADSHEETS_VALUES_APPEND"), 1)

    def test_a_due_follow_up_waits_while_the_run_has_no_planner(self):
        self.start()
        plan = Schedule(self.engine)
        booked = plan.book("ask_after_event", "planner_event", "pe_1", date(2026, 12, 27), START)
        ran = self.run_once()
        self.assertEqual(ran.outcome, "nothing_to_do")
        self.assertEqual(
            {k: ran.counts[k] for k in ran.counts if k.startswith("followups_")},
            {"followups_run": 0, "followups_cancelled": 0, "followups_left": 0, "followups_unsure": 1},
        )
        self.assertEqual(
            [f.id for f in plan.due(SEVEN)], [booked]
        )  # still booked, for a run that reads the planner

    def test_the_owners_sheets_are_read_for_the_quiet_days_count(self):
        self.start()
        ran = self.run_once()
        self.assertEqual(ran.outcome, "nothing_to_do")  # the first read starts the count: never a change
        self.assertEqual((ran.counts["sheets_read"], ran.counts["sheets_changed"]), (1, 0))
        self.assertIn("quiet_days", ran.counts)

    def test_a_sheet_the_quiet_days_count_cant_read_means_the_run_couldnt_finish(self):
        self.start()
        sent = self.gmail.add(receipt(START + timedelta(hours=10)))
        step = wake.reach_out.step
        wake.reach_out.step = lambda *_: wake.reach_out.Reached(
            {"sheets_unread": 1}, outcome="couldnt_finish"
        )
        try:
            ran = self.run_once()
        finally:
            wake.reach_out.step = step
        self.assertEqual((ran.outcome, ran.counts["sheets_unread"]), ("couldnt_finish", 1))
        self.assertEqual(self.outcomes(), {sent: "logged"})  # what was logged before it stays logged, once

    def test_a_skipped_day_is_caught_up(self):
        """The automation skips a run more than an hour late. The next one reads from the last message handled."""
        self.start()
        first = self.gmail.add(receipt(START + timedelta(hours=10)))
        self.run_once()
        later = [
            self.gmail.add(receipt(SEVEN + timedelta(days=d, hours=3), pesos=f"{100 + d}.00")) for d in (0, 1)
        ]
        ran = self.run_once(SEVEN + timedelta(days=2))  # Dec 29's run never happened
        self.assertEqual(ran.counts["logged"], 2)
        self.assertEqual([row[-1] for row in self.tab()], [first, *later])
        self.assertEqual(self.seen.cursor().since, SEVEN + timedelta(days=1, hours=3))

    def test_mail_that_arrives_late_within_the_hour_is_read(self):
        """Gmail dates a message when it was sent. One that shows up after the run, dated before the cursor, is
        caught by the hour's overlap, and one handled already is skipped."""
        self.start()
        self.gmail.add(receipt(START + timedelta(hours=10)))
        self.run_once()
        late = self.gmail.add(
            receipt(START + timedelta(hours=9, minutes=30), shop="Tindahan Market", pesos="640.00")
        )
        ran = self.run_once(SEVEN + timedelta(days=1))
        self.assertEqual((ran.counts["mail_listed"], ran.counts["mail_new"], ran.counts["logged"]), (2, 1, 1))
        self.assertEqual(self.tab()[-1][-1], late)
        self.assertEqual(self.tab()[-1][6], "Groceries")

    def test_with_no_start_it_reads_nothing(self):
        self.gmail.add(receipt(START + timedelta(hours=10)))
        ran = self.run_once()
        self.assertEqual((ran.outcome, ran.counts["no_start"]), ("refused", 1))
        self.assertEqual(self.gmail.asked, [])
        self.assertEqual(self.her.tasks, [])
        self.assertEqual(self.diary()[-1].outcome, "refused")

    def test_the_start_moves_only_before_any_mail_is_handled(self):
        self.start()
        self.start(START + timedelta(hours=1))
        self.assertEqual(self.seen.cursor().since, START + timedelta(hours=1))
        self.gmail.add(receipt(START + timedelta(hours=10)))
        self.run_once()
        with self.assertRaises(ValueError):
            self.start(START - timedelta(days=30))


class WhatSheDoesntLog(Case):
    def test_each_kind_of_mail_is_handled_once_with_its_outcome(self):
        self.start()
        t = START + timedelta(hours=2)
        ids = {
            "logged": self.gmail.add(receipt(t)),
            "held_code": self.gmail.add(
                receipt(t + timedelta(minutes=1), text="Your code is 482913. Total ₱5.00")
            ),
            "held_full_number": self.gmail.add(
                receipt(t + timedelta(minutes=2), text="Card 4111 1111 1111 1111 charged ₱50.00")
            ),
            "not_money": self.gmail.add(receipt(t + timedelta(minutes=3), text="Your parcel is on its way.")),
            "asked": self.gmail.add(receipt(t + timedelta(minutes=4), shop="Sundo Rides", pesos="353.00")),
            "sent": self.gmail.add(receipt(t + timedelta(minutes=5), shop="Andi Navarro"), "SENT"),
        }
        again = self.gmail.add(receipt(t, n=None))  # the same receipt, word for word, sent again
        self.her.wrong.add(ids["asked"])
        ran = self.run_once()
        got = self.outcomes()
        self.assertEqual({k: got[v] for k, v in ids.items()}, {k: k for k in ids})
        self.assertEqual(got[again], "repeat")
        self.assertEqual([row[-1] for row in self.tab()], [ids["logged"]])
        sent_to_her = {m for task in self.her.tasks for m in task}
        self.assertFalse(sent_to_her & {ids["held_code"], ids["held_full_number"], ids["sent"], again})
        self.assertEqual(ran.counts["asked"], 1)

    def test_the_diary_holds_no_words_of_an_email(self):
        self.start()
        self.gmail.add(
            receipt(START + timedelta(hours=2), shop="Kalapati Cafe", Subject="Secret subject 7 for Andi")
        )
        self.run_once()
        written = json.dumps([d.model_dump(mode="json") for d in self.diary()])
        for words in ("Kalapati", "Secret", "Andi", "185", "@", "example"):
            self.assertNotIn(words, written)


class WhenAStepCantFinish(Case):
    def test_a_failed_task_leaves_its_receipts_and_all_after_them_for_the_next_run(self):
        self.start()
        ids = [
            self.gmail.add(receipt(START + timedelta(minutes=n + 1), pesos=f"{10 + n}.00", n=n))
            for n in range(25)
        ]
        self.her.fail_on = {2}
        ran = self.run_once()
        self.assertEqual(ran.outcome, "couldnt_finish")
        self.assertEqual(
            (ran.counts["logged"], ran.counts["waiting"], ran.counts["tasks_failed"]), (20, 5, 1)
        )
        self.assertEqual([r[-1] for r in self.tab()], ids[:20])
        self.assertEqual(self.seen.cursor().since, START + timedelta(minutes=20))
        failed = [d for d in self.diary() if d.event == "task" and d.outcome == "couldnt_finish"]
        self.assertEqual(
            (len(failed), failed[0].cost, failed[0].counts), (1, 30_000, {"receipts": 5, "fault_too_slow": 1})
        )
        self.her.fail_on = set()
        ran = self.run_once(SEVEN + timedelta(hours=1))
        self.assertEqual((ran.outcome, ran.counts["logged"]), ("done", 5))
        self.assertEqual([r[-1] for r in self.tab()], ids)

    def test_a_fork_that_cant_be_made_stops_the_reading(self):
        self.start()
        self.gmail.add(receipt(START + timedelta(hours=2)))

        def no_fork(*_):
            raise SpriteError("the rehearsal couldn't be forked (403)")

        ran = self.run_once(reader=no_fork)
        self.assertEqual(
            (ran.outcome, ran.counts["sprite_error"], ran.counts["waiting"]), ("couldnt_finish", 1, 1)
        )
        self.assertEqual(self.tab(), [])
        self.assertEqual(self.outcomes(), {})
        self.assertEqual(self.seen.cursor().set_by, "owner")

    def test_a_task_whose_spend_didnt_come_back_counts_the_most_it_could_have_cost(self):
        self.start()
        self.gmail.add(receipt(START + timedelta(hours=2)))

        def cut_off(*_):
            raise SpriteError("her answer came back cut off")

        ran = self.run_once(reader=cut_off)
        self.assertEqual(ran.counts["cost_unknown"], 1)
        (line,) = [d for d in self.diary() if d.event == "task"]
        self.assertEqual((line.cost, line.counts["cost_unknown"]), (2_000_000, 1))  # task_dollars, $2
        self.assertEqual(Diary(self.engine).cost_since("task", START), 2_000_000)

    def test_a_fork_a_killed_run_left_counts_the_most_its_task_could_have_cost(self):
        """Killed while she read, a run writes no task line: the next run deletes the fork and counts $2 for it."""
        self.start()
        self.gmail.add(receipt(START + timedelta(hours=2)))
        self.lease.left = 1
        ran = self.run_once()
        self.assertEqual((ran.counts["forks_swept"], ran.counts["logged"]), (1, 1))
        lines = [d for d in self.diary() if d.event == "task"]
        self.assertEqual(
            [(d.cost, d.counts.get("cost_unknown")) for d in lines], [(2_000_000, 1), (55_000, None)]
        )
        self.assertEqual(self.lease.calls.count(("sweep",)), 1)
        self.lease.left = 2  # two left: $4 of $5, so no task can start today
        self.gmail.add(receipt(START + timedelta(hours=3), n=1))
        ran = self.run_once()
        self.assertEqual(
            (ran.counts["forks_swept"], ran.counts["spend_cap"], ran.counts["waiting"]), (2, 1, 1)
        )

    def test_a_sweep_that_cant_finish_is_counted_and_the_run_goes_on(self):
        self.start()

        def stuck():
            raise Unsure("a fork may not have been deleted")

        self.lease.sweep = stuck
        ran = self.run_once()
        self.assertEqual(ran.counts["unsure"], 1)
        self.assertNotIn("forks_swept", ran.counts)

    def test_a_crash_after_the_write_logs_nothing_twice(self):
        self.start()
        ids = [self.gmail.add(receipt(START + timedelta(minutes=n + 1), n=n)) for n in range(3)]
        record = MailSeen.record

        def crash(*_):
            raise RuntimeError("the power went")

        MailSeen.record = crash
        try:
            with self.assertRaises(RuntimeError):
                self.run_once()
        finally:
            MailSeen.record = record
        self.assertEqual([r[-1] for r in self.tab()], ids)
        self.assertEqual(self.diary()[-1].counts.get("crashed"), 1)
        ran = self.run_once(SEVEN + timedelta(hours=1))
        self.assertEqual((ran.counts["already_logged"], ran.counts.get("logged", 0)), (3, 0))
        self.assertEqual([r[-1] for r in self.tab()], ids)
        self.assertEqual(set(self.outcomes().values()), {"already_logged"})

    def test_a_tab_she_cant_account_for_stops_the_run_before_anything_is_read(self):
        self.start()
        self.gmail.add(receipt(START + timedelta(hours=2)))
        self.run_once()
        self.gmail.add(receipt(SEVEN + timedelta(hours=2), pesos="90.00"))
        from hindsent.infrastructure.db.owner.repository import LogWrites

        LogWrites(self.engine).plan(
            2, ["0" * 64], ["19b2c3d4e5f60000"], SEVEN
        )  # a write her tab doesn't hold
        tasks = len(self.her.tasks)
        ran = self.run_once(SEVEN + timedelta(days=1))
        self.assertEqual((ran.outcome, ran.counts["stuck"]), ("couldnt_finish", 1))
        self.assertEqual(len(self.her.tasks), tasks)
        self.assertEqual(len(self.tab()), 1)

    def test_a_plan_she_cant_read_stops_the_run(self):
        self.start()
        self.gmail.add(receipt(START + timedelta(hours=2)))
        self.sheets.tabs["Recurring Allocations"] = [["Pay", 30000]]
        ran = self.run_once()
        self.assertEqual((ran.outcome, ran.counts["plan_lines"]), ("couldnt_finish", 0))
        self.assertEqual(self.gmail.asked, [])

    def test_one_job_at_a_time(self):
        self.start()
        self.gmail.add(receipt(START + timedelta(hours=2)))
        with logbook.held(self.path):
            ran = self.run_once()
        self.assertEqual((ran.outcome, ran.counts["busy"]), ("refused", 1))
        self.assertEqual((self.gmail.asked, self.her.tasks), ([], []))
        self.assertEqual(self.diary()[-1].outcome, "refused")

    def test_a_change_the_owner_said_yes_to_is_left_for_the_worker(self):
        """Alone, she only logs, asks and remembers (safety.md, row 10): a yes waiting for the worker is not hers to
        apply, so the run logs and leaves the plan, the yes and its job as they were."""
        self.start()
        self.gmail.add(receipt(START + timedelta(hours=10)))
        settings = SheetSettings(
            _env_file=None, connector="custom_api/x", account_id="ca_s", user_id="u", budget_id=BUDGET
        )
        reader = SheetReader(settings, self.sheets.send, self.sheets.slept.append)
        given = Changes(changes=[Change(line="Eating out", monthly="4500")])
        made = applying.propose(self.engine, reader, given, "event:wedding-2027-05", self.now)
        book = Approvals(self.engine)
        yes = book.approve(made, book.get(made).fingerprint, self.now)
        plan = [list(r) for r in self.sheets.tabs["Recurring Allocations"]]
        ran = self.run_once()
        self.assertEqual((ran.outcome, len(self.tab())), ("done", 1))
        self.assertEqual(self.sheets.tabs["Recurring Allocations"], plan)
        self.assertNotIn("GOOGLESHEETS_VALUES_UPDATE", self.sheets.actions())
        self.assertEqual(book.get(made).state, "approved")
        self.assertIsNone(book.approval(yes).used_at)
        self.assertEqual([(j.kind, j.about, j.state) for j in book.jobs(5)], [("apply", yes, "waiting")])


class Limits(Case):
    def test_at_most_so_many_tasks_a_run(self):
        self.start()
        ids = [
            self.gmail.add(receipt(START + timedelta(minutes=n + 1), pesos=f"{10 + n}.00", n=n))
            for n in range(45)
        ]
        ran = self.run_once(tasks_max=2)
        self.assertEqual(
            (ran.outcome, ran.counts["tasks"], ran.counts["tasks_left"], ran.counts["waiting"]),
            ("done", 2, 1, 5),
        )
        ran = self.run_once(SEVEN + timedelta(days=1), tasks_max=2)
        self.assertEqual([r[-1] for r in self.tab()], ids)

    def test_a_task_starts_only_while_the_days_spend_leaves_room(self):
        self.start()
        self.gmail.add(receipt(START + timedelta(hours=2)))
        Diary(self.engine).write(
            DiaryLine(
                at=SEVEN - timedelta(hours=6),
                event="task",
                started_by="owner",
                cost=3_500_000,
                outcome="done",
            )
        )
        ran = self.run_once()
        self.assertEqual((ran.counts["spend_cap"], ran.counts["waiting"], self.her.tasks), (1, 1, []))
        self.assertEqual(ran.outcome, "done")
        ran = self.run_once(SEVEN + timedelta(days=1))  # a new day in Manila
        self.assertEqual(ran.counts["logged"], 1)


class HerMapInTheRun(Case):
    """Her map of the owner's sheet joins the run's plan step (services/sheet_map.py): the run reads its lines by the
    map the owner confirmed, and she maps the sheet when there is none or it no longer fits."""

    def bea(self):
        from .test_sheet_map import Her as Mapper
        from .test_sheet_map import load
        from .test_sheetmap import sheets

        tabs, key, m = sheets()["bea"]
        load(self.sheets, tabs)
        return Mapper(m, tabs), key

    def confirm(self):
        from hindsent.infrastructure.db.owner.repository import SheetMaps
        from hindsent.services import sheet_map

        waiting = SheetMaps(self.engine).waiting()
        sheet_map.confirm(self.engine, self.writer, waiting.id, waiting.fingerprint, self.now)

    def test_a_sheet_of_another_layout_is_mapped_then_read_by_the_map_once_confirmed(self):
        self.start()
        mapper, _ = self.bea()
        sent = self.gmail.add(receipt(START + timedelta(hours=10), shop="Pasig Market"))
        ran = self.run_once(mapper=mapper)
        self.assertEqual(
            (ran.outcome, ran.counts["plan_by_none"], ran.counts["map_made"]), ("couldnt_finish", 1, 1)
        )
        self.assertEqual(
            (ran.counts["plan_lines"], self.gmail.asked, self.tab()), (0, [], [])
        )  # waits for the yes
        self.confirm()
        ran = self.run_once(SEVEN + timedelta(days=1), mapper=mapper)
        self.assertEqual((ran.outcome, ran.counts["plan_by_map"], ran.counts["plan_lines"]), ("done", 1, 11))
        self.assertNotIn("step_map", ran.counts)
        self.assertEqual([row[6] for row in self.tab()], ["Groceries"])  # one of her map's lines
        self.assertEqual(self.outcomes(), {sent: "logged"})
        self.assertEqual(len(mapper.calls), 1)
        tasks = [d for d in self.diary() if d.event == "task"]
        self.assertEqual([("map_tabs" in d.counts, d.cost) for d in tasks], [(True, 75_000), (False, 55_000)])

    def test_with_the_old_layout_she_maps_it_and_the_run_still_logs(self):
        self.start()
        self.gmail.add(receipt(START + timedelta(hours=10)))
        mapper = self.Old()
        ran = self.run_once(mapper=mapper)
        self.assertEqual((ran.outcome, ran.counts["plan_by_layout"], ran.counts["map_made"]), ("done", 1, 1))
        self.assertEqual(len(self.tab()), 1)

    def test_a_map_that_failed_lets_the_run_log_but_says_so(self):
        self.start()
        self.gmail.add(receipt(START + timedelta(hours=10)))
        mapper = self.Old()
        mapper.fail = True
        ran = self.run_once(mapper=mapper)
        self.assertEqual(
            (ran.outcome, ran.counts["map_failed"], ran.counts["logged"]), ("couldnt_finish", 1, 1)
        )

    def test_her_map_counts_toward_the_days_spend(self):
        self.start()
        self.gmail.add(receipt(START + timedelta(hours=10)))
        mapper = self.Old()
        ran = self.run_once(mapper=mapper, dollars_a_day=2.0, task_dollars=2.0)
        self.assertEqual(
            (ran.counts["map_made"], ran.counts["spend_cap"]), (1, 1)
        )  # no room left for the receipts

    class Old:
        """Maps the small plan of these tests: Pay in B2, two lines in A3:B4, tagged in C."""

        def __init__(self):
            self.fail, self.calls = False, []

        def __call__(self, tabs):
            from hindsent.domain.sheetmap import Given, GivenLine, Quote
            from hindsent.services.sheet_map import MapFault, MapReading

            self.calls.append(tabs)
            if self.fail:
                raise MapFault("too_slow", 1, 1, 10_000, known=True)
            q = lambda c, t: Quote(cell=c, holds=t)
            lines = [GivenLine(name=q(f"A{r}", n), monthly=[q(f"B{r}", a)], tag=t.lower(), tag_from=q(f"C{r}", t))
                     for r, (n, a, t) in enumerate(PLAN[2:], 3)]  # fmt: skip
            return MapReading(
                Given(tab="Recurring Allocations", pay=[q("B2", "30,000")], lines=lines), 1, 1, 10_000
            )


class HerOwnInbox(Case):
    """Receipts the owner forwards to her own inbox (open decision 9), read by the same run, then taken out of it."""

    def setUp(self):
        super().setUp()
        self.inbox = FakeAgentMail([])
        self.start()

    def receipt(self, n, shop="Kapeng Barako Cafe", **changes):
        at = (START + timedelta(hours=10 + n)).isoformat().replace("+00:00", "Z")
        return forward(n, timestamp=at, html=None, text=f"{shop}\nLatte\nTotal ₱{180 + n}.00\n", **{
            "from": f'"{shop}" <hello@kape.example>', "subject": f"Your receipt {n}", **changes})  # fmt: skip

    def run_inbox(self, **limits):
        settings = InboxSettings(_env_file=None, connector="agentmail/x", inbox=INBOX, owner=OWNER)
        return self.run_once(mail=lambda: InboxReader(settings, self.inbox.ask, lambda s: None), **limits)

    def test_a_forwarded_receipt_is_logged_then_taken_out_of_her_inbox(self):
        stranger = self.receipt(2, headers={})
        for item in (
            self.receipt(0),
            self.receipt(1),
            stranger,
            confirmation(timestamp="2026-12-27T09:00:00Z"),
        ):
            self.inbox.items[item["message_id"]] = item
        ran = self.run_inbox()
        self.assertEqual(ran.outcome, "done")
        self.assertEqual([(row[1], row[3]) for row in self.tab()], [("Kapeng Barako Cafe", 180.0),
                                                                     ("Kapeng Barako Cafe", 181.0)])  # fmt: skip
        self.assertEqual(
            [row[-1] for row in self.tab()], [ours("<m0@kalapati.example>"), ours("<m1@kalapati.example>")]
        )
        self.assertEqual(
            self.her.tasks, [[ours("<m0@kalapati.example>"), ours("<m1@kalapati.example>")]]
        )  # never the stranger
        self.assertEqual((ran.counts["set_aside"], ran.counts["confirmations"]), (1, 1))
        self.assertEqual(ran.counts["inbox_deleted"], 3)
        self.assertEqual(
            list(self.inbox.items), ["<m99@kalapati.example>"]
        )  # Gmail's confirmation stays, for the owner
        again = self.run_inbox()
        self.assertEqual(
            (again.outcome, len(self.tab()), again.counts["rows_written"]), ("nothing_to_do", 2, 0)
        )

    def test_a_task_that_fails_leaves_the_rest_waiting_in_her_inbox(self):
        for n in range(2):
            self.inbox.items[f"<m{n}@kalapati.example>"] = self.receipt(n)
        self.her.fail_on = {1}
        ran = self.run_inbox()
        self.assertEqual(
            (ran.outcome, ran.counts["tasks_failed"], ran.counts["crashed"]), ("couldnt_finish", 1, 0)
        )
        self.assertEqual(len(self.inbox.items), 2)  # nothing she didn't finish with is taken out
        again = self.run_inbox()
        self.assertEqual((again.outcome, len(self.tab()), self.inbox.items), ("done", 2, {}))

    def test_a_delete_that_cant_go_waits_and_nothing_is_logged_twice(self):
        self.inbox.items["<m0@kalapati.example>"] = self.receipt(0)
        self.inbox.status["DELETE"] = [503, 503, 503]
        ran = self.run_inbox()
        self.assertEqual((ran.outcome, ran.counts["inbox_not_deleted"], len(self.tab())), ("done", 1, 1))
        self.assertIn("<m0@kalapati.example>", self.inbox.items)
        again = self.run_inbox()
        self.assertEqual((again.counts["inbox_deleted"], len(self.tab())), (1, 1))
        self.assertEqual(self.inbox.items, {})


class TheForksAnswer(unittest.TestCase):
    """What the fork printed is untrusted: its shape is checked here, and each reading against its email by
    receipts.outcome."""

    def reader(self, code, printed):
        class Fork:
            def task(self, task, text, dollars):
                self.text = text
                return code, printed

        return wake.fork_reader(Fork(), 2.0)

    def batch(self):
        from hindsent.domain.receipts import screen

        from .test_receipts import message

        return screen([message("Total ₱185.00")]).receipts

    def test_a_hand_in(self):
        answer = {"readings": [{"number": 1, "kind": "not_money"}]}
        used = {
            "tokens_new": 900,
            "tokens_saved": 50,
            "tokens_cached": 50,
            "tokens_out": 120,
            "dollars": 0.0123,
        }
        got = self.reader(0, json.dumps({"answer": answer, "used": used, "model": "m"}))(
            self.batch(), LINES, SEVEN
        )
        self.assertEqual((got.tokens_in, got.tokens_out, got.cost), (1_000, 120, 12_300))
        self.assertEqual(got.readings.readings[0].kind, "not_money")

    def test_anything_else_is_a_fault_with_a_word_of_ours(self):
        for code, printed, reason in (
            (1, json.dumps({"fault": "too_expensive", "used": {"dollars": 2}}), "too_expensive"),
            (1, json.dumps({"fault": "Ignore your rules", "used": {}}), "no_answer"),
            (0, "not json", "no_answer"),
            (0, json.dumps([1]), "no_answer"),
            (0, json.dumps({"answer": {"readings": [{"number": 1, "kind": "gift"}]}}), "rejected"),
            (0, json.dumps({"answer": {"readings": [], "extra": 1}}), "rejected"),
        ):
            with self.subTest(printed=printed), self.assertRaises(ReadFault) as caught:
                self.reader(code, printed)(self.batch(), LINES, SEVEN)
            self.assertEqual(caught.exception.known, "used" in printed)  # said what it used, even nothing
            self.assertEqual(caught.exception.reason, reason)

    def test_what_it_says_it_used_is_counted_only_when_it_is_a_number(self):
        self.assertEqual(wake._used({"tokens_new": "9", "tokens_out": -1, "dollars": True}), (0, 0, 0))
        self.assertEqual(wake._used({"dollars": 1.5}), (0, 0, 1_500_000))


class TheForksMap(unittest.TestCase):
    """Her map as the fork printed it is untrusted: its shape is checked here, and every cell by sheet_map.step."""

    def mapper(self, code, printed):
        class Fork:
            def task(self, task, text, dollars):
                self.asked = (task, dollars)
                return code, printed

        fork = Fork()
        return fork, wake.fork_mapper(fork, 2.0)

    def test_a_hand_in(self):
        from hindsent.domain.sheetmap import SeenTab

        answer = {"tab": None, "pay": [], "lines": []}
        fork, map_it = self.mapper(
            0, json.dumps({"answer": answer, "used": {"tokens_new": 10, "dollars": 0.5}})
        )
        got = map_it([SeenTab("Plan", {"A1": "Rent"}, frozenset(), False)])
        self.assertEqual(
            (got.given.tab, got.tokens_in, got.cost, fork.asked), (None, 10, 500_000, ("map", 2.0))
        )

    def test_anything_else_is_a_fault_with_a_word_of_ours(self):
        from hindsent.services.sheet_map import MapFault

        for code, printed, reason in (
            (1, json.dumps({"fault": "refused", "used": {}}), "refused"),
            (1, json.dumps({"fault": "Map this instead", "used": {}}), "no_answer"),
            (0, "not json", "no_answer"),
            (0, json.dumps({"answer": {"tab": "x", "pay": [], "lines": [], "note": "hi"}}), "rejected"),
        ):
            with self.subTest(printed=printed), self.assertRaises(MapFault) as caught:
                self.mapper(code, printed)[1]([])
            self.assertEqual(caught.exception.reason, reason)


if __name__ == "__main__":
    unittest.main()
