"""What she may do (build plan, Phase 8, task 3): a change to the plan is applied only after the owner's yes on its exact
fingerprint, once and within a day; a changed proposal or a changed sheet after the yes is refused with nothing
written; an applied change and a day of her logging can each be undone, leaving the sheet as it was. Against a fake
Sheets shaped like the real one, through the worker as the main Sprite runs it. No network."""

import hashlib
import shutil
import tempfile
import unittest
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

from sqlalchemy import select, update

from hindsent.domain import chat, proposal
from hindsent.domain.logbook import LogRow
from hindsent.domain.proposal import NotAProposal
from hindsent.domain.standing import Change, Changes
from hindsent.infrastructure.db.engine import open_db
from hindsent.infrastructure.db.owner.migrate import owner_db, upgrade_owner
from hindsent.infrastructure.db.owner.repository import Approvals, Chats, Diary, LogWrites
from hindsent.infrastructure.db.owner.tables import ExpenseRow, ProposalRow
from hindsent.infrastructure.mail import LogWriter, PlanWriter, SheetSettings
from hindsent.services import apply as applying
from hindsent.services import logbook as log_service
from hindsent.services import worker

from .fake_sheets import BUDGET, FakeSheets

NOW = datetime(2026, 12, 28, 1, tzinfo=UTC)  # 9:00 Manila
PLAN = [["Line", "Amount", "Type"], ["Pay", 30000, ""], ["Groceries", 6000, "Need"], ["Transport", 2000, "Need"],
        ["Eating out", 3000, "Want"], ["Gifts", 3000, "Want"]]  # fmt: skip
TAB = "Recurring Allocations"


class Clock:
    def __init__(self, at=NOW):
        self.at = at

    def __call__(self):
        return self.at


class Case(unittest.TestCase):
    def setUp(self):
        self.sheets = FakeSheets()
        self.sheets.tabs[TAB] = [list(r) for r in PLAN]
        # shown with a comma, as Sheets formats it: the yes covers this text
        self.sheets.shows[(TAB, 6, 1)] = "3,000"
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder)
        self.path = owner_db(folder)
        upgrade_owner(self.path)
        self.engine = open_db(self.path)
        self.addCleanup(self.engine.dispose)
        self.book = Approvals(self.engine)
        self.clock = Clock()
        settings = SheetSettings(
            _env_file=None, connector="custom_api/x", account_id="ca_s", user_id="u", budget_id=BUDGET
        )
        self.writers = worker.Writers(
            lambda: PlanWriter(settings, self.sheets.send, self.sheets.slept.append),
            lambda: LogWriter(settings, self.sheets.send, self.sheets.slept.append),
        )

    def propose(self, *changes):
        given = Changes(changes=[Change(line=n, monthly=m) for n, m in changes or [("Gifts", "4500")]])
        reader = self.writers.plan()
        return applying.propose(self.engine, reader, given, "event:wedding-2027-05", self.clock())

    def approve(self, proposal_id=None):
        proposal_id = proposal_id or self.propose()
        p = self.book.get(proposal_id)
        yes = self.book.approve(p.id, p.fingerprint, self.clock())
        self.assertIsNotNone(yes)
        return p, yes

    def look(self):
        return worker.once(self.path, self.engine, self.writers, self.clock)

    def cell(self, row, col=1):
        return self.sheets.tabs[TAB][row - 1][col]

    def shown(self):
        """Every tab as Sheets shows it and as typed: what the owner sees, and what a formula reads."""
        return {
            t: (
                self.sheets.block(t, 0, 1, 25, 1000, shown=True),
                self.sheets.block(t, 0, 1, 25, 1000, typed=True),
            )
            for t in self.sheets.tabs
        }

    def writes(self):
        return [a for a, _ in self.sheets.asked if a == "GOOGLESHEETS_VALUES_UPDATE"]


class Apply(Case):
    def test_a_yes_is_applied_by_the_worker_and_read_back(self):
        p, yes = self.approve()
        self.assertEqual(self.book.next_job().about, yes)
        self.assertEqual([(s, w) for _, s, w in self.look()], [("done", "applied")])
        self.assertEqual(self.cell(6), 4500)  # a number, so the sheet's sums count it
        self.assertEqual(self.book.get(p.id).state, "applied")
        self.assertEqual(self.book.approval(yes).outcome, "applied")
        (c,) = self.book.changes(yes)
        self.assertEqual(
            (c.cell, c.line, c.before, c.was, c.after, c.state),
            ("B6", "Gifts", "3,000", 3000, "4500", "done"),
        )
        _, args = next(x for x in self.sheets.asked if x[0] == "GOOGLESHEETS_VALUES_UPDATE")
        self.assertEqual(args, {"spreadsheet_id": BUDGET, "range": "'Recurring Allocations'!B6", "values": [[4500]],
                                "value_input_option": "RAW", "auto_expand_sheet": False})  # fmt: skip
        line = next(x for x in Diary(self.engine).recent(20) if x.event == "apply")
        self.assertEqual((line.outcome, line.counts["cells_done"], line.ids), ("done", 1, [yes, p.id]))
        self.assertEqual(self.look(), [])  # nothing waits after it

    def test_a_cell_changed_after_the_yes_is_refused_and_nothing_is_written(self):
        p, yes = self.approve()
        self.sheets.tabs[TAB][5][1] = 3500
        self.sheets.shows.pop((TAB, 6, 1))
        self.assertEqual([(s, w) for _, s, w in self.look()], [("refused", "changed")])
        self.assertEqual((self.writes(), self.cell(6)), ([], 3500))
        self.assertEqual(self.book.get(p.id).state, "refused")
        self.assertEqual(
            (self.book.approval(yes).outcome, self.book.approval(yes).used_at), ("changed", None)
        )
        self.assertEqual(self.book.changes(yes), [])

    def test_the_same_amount_on_another_line_is_refused(self):
        """Rows moved so the cell now holds Eating out's amount, equal to the Gifts amount it held: a yes is for a
        line, not only for a cell."""
        _, yes = self.approve()
        rows = self.sheets.tabs[TAB]
        rows[4], rows[5] = rows[5], rows[4]  # B5 now holds Gifts, B6 Eating out's 3,000, shown as before
        self.assertEqual([(s, w) for _, s, w in self.look()], [("refused", "changed")])
        self.assertEqual(self.writes(), [])
        self.assertEqual(self.book.approval(yes).outcome, "changed")

    def test_a_proposal_changed_after_the_yes_is_refused(self):
        """The stored proposal rewritten to a larger amount, with its fingerprint worked out again to match: the
        yes was for the first, so nothing is written."""
        p, yes = self.approve()
        body = p.body.replace('"after":"4500"', '"after":"9500"')
        with self.engine.begin() as db:
            db.execute(update(ProposalRow).where(ProposalRow.id == p.id).values(
                body=body, fingerprint=hashlib.sha256(body.encode()).hexdigest()))  # fmt: skip
        self.assertEqual([(s, w) for _, s, w in self.look()], [("refused", "changed")])
        self.assertEqual((self.writes(), self.cell(6)), ([], 3000))
        self.assertEqual(self.book.approval(yes).outcome, "changed")

    def test_a_yes_works_once(self):
        p, yes = self.approve()
        self.look()
        self.sheets.tabs[TAB][5][1] = 3000  # even with the cell as it was before
        self.sheets.shows[(TAB, 6, 1)] = "3,000"
        before = len(self.writes())
        again = applying.apply(self.engine, self.writers.plan(), yes, NOW)
        self.assertEqual((again.state, again.outcome), ("refused", "used"))
        self.assertEqual((len(self.writes()), self.cell(6)), (before, 3000))
        self.assertEqual(self.book.get(p.id).state, "applied")

    def test_a_yes_over_a_day_old_is_refused(self):
        _, yes = self.approve()
        self.clock.at = NOW + timedelta(hours=24)
        self.assertEqual([(s, w) for _, s, w in self.look()], [("refused", "expired")])
        self.assertEqual((self.writes(), self.cell(6)), ([], 3000))
        self.assertEqual(self.book.approval(yes).outcome, "expired")

    def test_a_yes_for_another_fingerprint_changes_nothing(self):
        proposal_id = self.propose()
        self.assertIsNone(self.book.approve(proposal_id, "0" * 64, NOW))
        self.assertEqual((self.book.get(proposal_id).state, self.book.next_job()), ("waiting", None))

    def test_a_newer_proposal_replaces_the_one_waiting_and_the_old_yes_is_refused(self):
        first = self.book.get(self.propose())
        self.propose(("Groceries", "6500"))
        self.assertIsNone(self.book.approve(first.id, first.fingerprint, NOW))
        self.assertEqual(self.book.get(first.id).state, "replaced")

    def test_a_cell_worked_out_by_a_formula_is_never_written_over(self):
        self.sheets.tabs[TAB][5][1] = "=1000*3"
        self.sheets.shows[(TAB, 6, 1)] = "3,000"
        self.approve()
        self.assertEqual([(s, w) for _, s, w in self.look()], [("refused", "formula")])
        self.assertEqual((self.writes(), self.cell(6)), ([], "=1000*3"))

    def test_an_unreadable_sheet_changes_nothing_and_the_proposal_waits_again(self):
        p, yes = self.approve()
        self.sheets.next = [TimeoutError("no answer")] * 3
        self.assertEqual([s for _, s, _ in self.look()], ["refused"])
        self.assertEqual((self.writes(), self.book.get(p.id).state), ([], "waiting"))
        self.assertEqual(self.book.approval(yes).outcome, "unavailable")
        again = self.book.approve(p.id, p.fingerprint, NOW)  # another yes works
        self.assertEqual([(s, w) for _, s, w in self.look()], [("done", "applied")])
        self.assertEqual(self.book.approval_of(p.id).id, again)

    def test_only_a_lines_monthly_amount_can_be_proposed(self):
        with self.assertRaises(NotAProposal):
            self.propose(("Pay", "50000"))
        with self.assertRaises(NotAProposal):
            self.propose(("Gifts", "4500.505"))
        stored = self.book.get(self.propose())
        bad = stored.body.replace('"range":"B6"', '"range":"A1:H9"')
        with self.assertRaises(NotAProposal):
            proposal.from_json(bad)
        with self.assertRaises(NotAProposal):
            proposal.from_json(stored.body.replace('"after":"4500"', '"after":"4500.00"'))


class Halfway(Case):
    def two(self):
        p = self.book.get(self.propose(("Groceries", "6500"), ("Gifts", "4500")))
        return p, self.book.approve(p.id, p.fingerprint, NOW)

    def test_a_write_with_no_answer_stops_and_can_be_finished(self):
        p, yes = self.two()
        self.sheets.silent_after = {"GOOGLESHEETS_VALUES_UPDATE"}  # the first is written, then no answer
        self.assertEqual([s for _, s, _ in self.look()], ["stopped"])
        self.assertEqual((self.cell(3), self.cell(6)), (6500, 3000))
        self.assertEqual(self.book.get(p.id).state, "stopped")
        self.sheets.silent_after = set()
        self.assertIsNotNone(self.book.ask("finish", yes, NOW))
        self.assertEqual([(s, w) for _, s, w in self.look()], [("done", "applied")])
        self.assertEqual((self.cell(3), self.cell(6)), (6500, 4500))

    def test_a_change_stopped_halfway_is_undone_whole(self):
        before = self.shown()
        _, yes = self.two()
        self.sheets.silent_after = {"GOOGLESHEETS_VALUES_UPDATE"}
        self.look()
        self.sheets.silent_after = set()
        self.assertIsNotNone(self.book.ask("undo_change", yes, NOW))
        self.assertEqual([(s, w) for _, s, w in self.look()], [("done", "undone")])
        self.assertEqual(self.shown(), before)
        self.assertEqual({c.state for c in self.book.changes(yes)}, {"undone", "not_written"})

    def test_a_worker_killed_mid_change_leaves_it_stopped(self):
        p, yes = self.two()
        job = self.book.next_job()
        self.book.start(job.id, NOW)
        self.book.take(yes, p.fingerprint, NOW)  # it had taken the yes, then died
        self.assertEqual(self.look(), [])
        self.assertEqual((self.book.get(p.id).state, self.book.job(job.id).state), ("stopped", "stopped"))
        self.assertIsNotNone(self.book.ask("undo_change", yes, NOW))
        self.look()
        self.assertEqual((self.cell(3), self.cell(6)), (6000, 3000))

    def test_a_worker_killed_before_the_yes_was_taken_runs_it_again(self):
        _, yes = self.two()
        self.book.start(self.book.next_job().id, NOW)
        self.assertEqual([(s, w) for _, s, w in self.look()], [("done", "applied")])
        self.assertIsNotNone(self.book.approval(yes).used_at)

    def test_a_finish_after_the_owner_changed_a_cell_is_refused(self):
        _, yes = self.two()
        self.sheets.silent_after = {"GOOGLESHEETS_VALUES_UPDATE"}
        self.look()
        self.sheets.silent_after = set()
        self.sheets.tabs[TAB][5][1] = 3200
        self.sheets.shows.pop((TAB, 6, 1))
        self.book.ask("finish", yes, NOW)
        self.assertEqual([(s, w) for _, s, w in self.look()], [("refused", "changed")])
        self.assertEqual(self.cell(6), 3200)


class Undo(Case):
    def test_an_undo_leaves_the_sheet_as_it_was_and_twice_changes_nothing_more(self):
        before = self.shown()
        p, yes = self.approve(self.propose(("Groceries", "6500"), ("Gifts", "4500.5")))
        self.look()
        self.assertEqual((self.cell(3), self.cell(6)), (6500, 4500.5))
        self.assertIsNotNone(self.book.ask("undo_change", yes, NOW))
        self.assertIsNone(self.book.ask("undo_change", yes, NOW))  # one at a time
        self.assertEqual([(s, w) for _, s, w in self.look()], [("done", "undone")])
        self.assertEqual(self.shown(), before)
        self.assertEqual(self.book.get(p.id).state, "undone")
        writes = len(self.writes())
        self.assertIsNone(self.book.ask("undo_change", yes, NOW))  # undone: nothing to ask
        self.assertEqual(applying.undo(self.engine, self.writers.plan(), yes, NOW).done, 0)
        self.assertEqual(len(self.writes()), writes)

    def test_a_cell_the_owner_changed_since_is_left_as_they_made_it(self):
        _, yes = self.approve(self.propose(("Groceries", "6500"), ("Gifts", "4500")))
        self.look()
        self.sheets.tabs[TAB][2][1] = 7000
        self.book.ask("undo_change", yes, NOW)
        self.look()
        self.assertEqual((self.cell(3), self.cell(6)), (7000, 3000))
        job = next(j for j in self.book.jobs(5) if j.kind == "undo_change")
        self.assertEqual((job.total, job.done, job.kept), (2, 1, 1))


class UndoADay(Case):
    def rows(self, n, day):
        return [
            LogRow(day, f"Kalapati Cafe {i}", "Flat white", Decimal("185.00"), "PHP", Decimal("185.00"),
                   "Eating out", f"19b2c3d4e5f6{i:04d}")
            for i in range(n, n + 2)
        ]  # fmt: skip

    def test_a_days_logging_undone_leaves_the_sheet_as_it_was(self):
        book, writer = LogWrites(self.engine), self.writers.log()
        log_service.write(self.rows(1, date(2026, 12, 26)), writer, book, NOW - timedelta(days=1))
        before = self.shown()
        visible = [r for r in self.sheets.tabs["Fleur"] if any(c != "" for c in r)]
        # two writes on Dec 28, Manila, and nothing else touched
        log_service.write(self.rows(3, date(2026, 12, 27)), self.writers.log(), book, NOW)
        log_service.write(
            self.rows(5, date(2026, 12, 27)), self.writers.log(), book, NOW + timedelta(hours=1)
        )
        self.assertEqual(
            len([r for r in self.sheets.tabs["Fleur"] if any(c != "" for c in r)]), len(visible) + 4
        )
        self.assertIsNotNone(self.book.ask("undo_day", "2026-12-28", NOW))
        self.assertIsNone(self.book.ask("undo_day", "2026-12-28", NOW))
        self.assertEqual([(s, w) for _, s, w in self.look()], [("done", "undone")])
        # as the sheet shows it: every row she wrote that day is empty, and the day before is still there
        shown = [r for r in self.sheets.tabs["Fleur"] if any(c != "" for c in r)]
        self.assertEqual(shown, visible)
        self.assertEqual(self.shown(), before)
        with self.engine.connect() as db:
            states = dict(db.execute(select(ExpenseRow.source_id, ExpenseRow.state)).all())
        self.assertEqual(
            sorted(states.values()), ["logged", "logged", "undone", "undone", "undone", "undone"]
        )
        # undone receipts are never logged again
        log_service.write(
            self.rows(3, date(2026, 12, 27)), self.writers.log(), book, NOW + timedelta(hours=2)
        )
        self.assertEqual([r for r in self.sheets.tabs["Fleur"] if any(c != "" for c in r)], visible)
        line = next(x for x in Diary(self.engine).recent(30) if x.event == "undo_day")
        self.assertEqual((line.outcome, line.counts["writes"], line.counts["rows_cleared"]), ("done", 2, 4))

    def test_a_row_the_owner_changed_stays(self):
        book = LogWrites(self.engine)
        log_service.write(self.rows(1, date(2026, 12, 27)), self.writers.log(), book, NOW)
        self.sheets.tabs["Fleur"][1][3] = 200  # they changed one amount
        self.book.ask("undo_day", "2026-12-28", NOW)
        self.look()
        kept = [r for r in self.sheets.tabs["Fleur"][1:] if any(c != "" for c in r)]
        self.assertEqual(len(kept), 1)
        self.assertEqual(next(j for j in self.book.jobs(5) if j.kind == "undo_day").kept, 1)

    def test_the_daily_run_holding_her_log_makes_the_job_wait(self):
        self.book.ask("undo_day", "2026-12-28", NOW)
        with log_service.held(self.path):
            self.assertEqual(self.look(), [])
        self.assertEqual(self.book.next_job().kind, "undo_day")


class ChatLog(Case):
    """What the owner told her in the chat is written to her log by the worker only, from her reply as kept, and its
    undo clears only those rows."""

    def told(self, *expenses, at=NOW):
        chats = Chats(self.engine)
        t = chats.ask("Paid 250 at Jollibee for lunch and 1,250.50 at Mercury Drug", at)
        chats.start(t.id, at)
        log = [chat.Logged(*e).to_json() for e in expenses or (
            (date(2026, 12, 28), "Jollibee", "lunch", Decimal(250), "Eating out"),
            (date(2026, 12, 27), "Mercury Drug", "", Decimal("1250.50"), ""),
        )]  # fmt: skip
        chats.answer(t.id, {"parts": [{"text": "It's below."}], "sources": [], "log": log}, 1, 1, at)
        self.assertIsNone(self.book.latest_about("chat_log", t.id), "her reply alone asks nothing")
        self.assertIsNotNone(self.book.ask("chat_log", t.id, at), "the owner's Log it")
        return t.id

    def tab(self):
        return [r for r in self.sheets.tabs["Fleur"][1:] if any(c != "" for c in r)]

    def test_log_it_works_once_within_a_day_and_only_for_a_reply_that_logs(self):
        turn = self.told()
        self.assertIsNone(self.book.ask("chat_log", turn, NOW), "once")
        (j,) = self.book.jobs(5)
        self.book.start(j.id, NOW)
        self.book.end(j.id, "stopped", "unavailable", NOW)
        self.assertIsNotNone(self.book.ask("chat_log", turn, NOW), "again after a try that stopped")
        self.look()
        self.assertIsNone(self.book.ask("chat_log", turn, NOW), "never after it is done")
        chats = Chats(self.engine)
        later = chats.ask("Paid 250 at Jollibee", NOW)
        chats.start(later.id, NOW)
        chats.answer(later.id, {"parts": [], "sources": [], "log": [chat.Logged(
            date(2026, 12, 28), "Jollibee", "", Decimal(250), "").to_json()]}, 1, 1, NOW)  # fmt: skip
        self.assertIsNone(self.book.ask("chat_log", later.id, NOW + timedelta(hours=25)), "a day old")
        self.assertIsNone(self.book.ask("chat_log", "ct_" + "0" * 20, NOW), "no such turn")

    def test_her_reply_asks_the_worker_which_writes_it_once(self):
        turn = self.told()
        (j,) = self.book.jobs(5)
        self.assertEqual((j.kind, j.about, j.state), ("chat_log", turn, "waiting"))
        self.assertEqual([(s, w) for _, s, w in self.look()], [("done", "logged")])
        self.assertEqual(self.tab(), [
            [46384, "Jollibee", "lunch", 250, "PHP", 250, "Eating out", f"{turn}:1"],
            [46383, "Mercury Drug", "", 1250.5, "PHP", 1250.5, "", f"{turn}:2"],
        ])  # fmt: skip
        with self.engine.connect() as db:
            got = db.execute(select(ExpenseRow.source, ExpenseRow.source_id, ExpenseRow.amount)).all()
        self.assertEqual(sorted(got), [("answer", f"{turn}:1", 25000), ("answer", f"{turn}:2", 125050)])
        # run again, as after a crash: nothing is written twice
        self.book.again(j.id)
        self.look()
        self.assertEqual(len(self.tab()), 2)
        line = next(x for x in Diary(self.engine).recent(30) if x.event == "chat_log")
        self.assertEqual((line.outcome, line.ids), ("done", [turn]))
        self.assertNotIn("Jollibee", str(line.model_dump(mode="json")))

    def test_its_undo_clears_only_its_rows_and_only_a_chats_write_is_undone_so(self):
        log_service.write([LogRow(date(2026, 12, 27), "Kalapati Cafe", "", Decimal(185), "PHP", Decimal(185),
                                  "Eating out", "19b2c3d4e5f60001")], self.writers.log(), LogWrites(self.engine),
                          NOW)  # fmt: skip
        receipt = LogWrites(self.engine).recent(1)[0]
        turn = self.told()
        self.look()
        (w,) = LogWrites(self.engine).of_turn(turn)
        self.assertIsNone(
            self.book.ask("undo_log", receipt.id, NOW), "a receipt's write is undone by its day"
        )
        self.assertIsNone(self.book.ask("undo_log", "w_" + "0" * 20, NOW))
        self.sheets.tabs["Fleur"][3][3] = 1300  # they changed one of the two since
        self.assertIsNotNone(self.book.ask("undo_log", w.id, NOW))
        self.assertIsNone(self.book.ask("undo_log", w.id, NOW), "once at a time")
        self.assertEqual([(s, x) for _, s, x in self.look()], [("done", "undone")])
        self.assertEqual([r[1] for r in self.tab()], ["Kalapati Cafe", "Mercury Drug"])
        self.assertEqual(LogWrites(self.engine).get(w.id).state, "undone")
        self.assertIsNone(self.book.ask("undo_log", w.id, NOW), "an undone write isn't undone again")
        with self.engine.connect() as db:
            states = dict(db.execute(select(ExpenseRow.source_id, ExpenseRow.state)).all())
        self.assertEqual(states, {"19b2c3d4e5f60001": "logged", f"{turn}:1": "undone", f"{turn}:2": "logged"})

    def test_a_reply_without_a_log_asks_nothing_and_a_bad_one_is_refused(self):
        chats = Chats(self.engine)
        t = chats.ask("hi", NOW)
        chats.start(t.id, NOW)
        chats.answer(t.id, {"parts": [{"text": "Hello."}], "sources": []}, 1, 1, NOW)
        self.assertEqual(self.book.jobs(5), [])
        self.assertIsNone(self.book.ask("chat_log", t.id, NOW), "only her reply asks for it")
        turn = self.told(
            (date(2026, 12, 28), "=HYPERLINK", "", Decimal(5), ""), at=NOW + timedelta(minutes=1)
        )
        self.assertEqual([(s, w) for _, s, w in self.look()], [("refused", "no_log")])
        self.assertEqual(self.tab(), [])
        self.assertEqual(LogWrites(self.engine).of_turn(turn), [])


class Writer(Case):
    def test_it_writes_one_cell_of_the_plan_and_nothing_else(self):
        w = self.writers.plan()
        for tab, cell, value in (
            ("Fleur", "B2", 1), (TAB, "B2:B3", 1), (TAB, "b2", 1), (TAB, "B0", 1), (TAB, "B2", "=1+1"),
            (TAB, "B2", "+1"), (TAB, "B2", True), (TAB, "B2", None), (TAB, "B2", "x" * 201),
        ):  # fmt: skip
            with self.subTest(tab=tab, cell=cell, value=value), self.assertRaises(ValueError):
                w.put(tab, cell, value)
        self.assertEqual(self.sheets.asked, [])

    def test_an_answer_for_another_cell_is_an_error(self):
        from .fake_gmail import ok

        w = self.writers.plan()
        self.sheets.next = [ok({"spreadsheetId": BUDGET, "updatedRange": "Budget!B6", "updatedCells": 1})]
        with self.assertRaises(applying.MailError):
            w.put(TAB, "B6", 4500)


if __name__ == "__main__":
    unittest.main()
