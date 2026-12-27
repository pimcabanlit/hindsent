"""Her weekly self-review (build plan, Phase 7, task 4). Done when: a planted repeated failure comes out as one grouped
issue.

Plain code's grouping on planted trace lines and corrections (`domain/review.py`), then her daily run through a week
against the fake Gmail and Sheets, with a stand-in for her reading (test_wake.py): a shop she keeps putting on the
wrong line, written two ways, and receipt tasks that stop on two mornings, reviewed on the Monday after as one issue
each, the runs those tasks stopped not counted again; then the owner's yes to the shop's fix, the next receipt from it on the owner's line, and the yes taken back.
No network."""

import io
import unittest
from contextlib import redirect_stdout
from datetime import UTC, date, datetime, timedelta
from unittest import mock

from sqlalchemy import select, update

from hindsent.domain import fleur, review
from hindsent.domain.review import Fixed, Line
from hindsent.infrastructure.db.owner.repository import Diary, NotAnAnswer, Reviews
from hindsent.infrastructure.db.owner.tables import CorrectionRow, ReviewIssueRow, ReviewLinkRow, ShopRuleRow
from hindsent.services import review as reviewing
from hindsent.services import trace

from .test_wake import Case, receipt

WEEK = date(2026, 12, 14)  # a Monday


def at(day: int, hour: int = 7, month: int = 12) -> datetime:
    """A time in Manila, in UTC."""
    return datetime(2026, month, day, hour, tzinfo=UTC) - timedelta(hours=8)


def fixed(n: int, shop: str, logged: datetime, seen: datetime, line="Groceries", was="Eating out") -> Fixed:
    return Fixed(f"k_{n}", f"e_{n}", shop, was, line, logged, seen)


def tool(n: int, job: str, when: datetime, name="tool_gmail_fetch_emails", outcome="refused") -> Line:
    return Line(n, when, "tool_call", job, {name: 1, "status": 403, "ms": 120}, outcome)


class TheGrouping(unittest.TestCase):
    """Plain code's issues, on planted lines and corrections."""

    def group(self, lines=(), fixes=(), answered=None):
        return review.group(WEEK, lines, fixes, answered or {})

    def test_a_shop_put_on_the_wrong_line_again_after_a_correction_is_one_issue(self):
        fixes = [
            fixed(1, "Grab Mart", at(14), at(15)),  # logged Monday, moved by the owner, seen Tuesday
            fixed(2, "GrabMart", at(16), at(17)),  # logged after that, written another way
            fixed(3, "GRAB-MART", at(18), at(19)),  # and again
            fixed(4, "Kalapati Cafe", at(15), at(16)),  # moved once: no issue
        ]
        (issue,), cut, answered = self.group(fixes=fixes)
        self.assertEqual((cut, answered), (0, 0))
        self.assertEqual((issue.kind, issue.key, issue.fix), ("shop_line", "grabmart", "shop_rule"))
        self.assertEqual((issue.times, issue.again, issue.runs), (3, 2, 3))
        self.assertEqual((issue.shop, issue.line, issue.was), ("GRAB-MART", "Groceries", "Eating out"))
        self.assertEqual(issue.links, (("correction", "k_1"), ("expense", "e_1"), ("correction", "k_2"),
                                       ("expense", "e_2"), ("correction", "k_3"), ("expense", "e_3")))  # fmt: skip
        self.assertEqual((issue.first_at, issue.last_at), (at(15), at(19)))

    def test_corrections_she_hadnt_been_shown_yet_are_no_issue(self):
        fixes = [
            fixed(1, "Grab Mart", at(14), at(16)),
            fixed(2, "GrabMart", at(15), at(16)),
        ]  # both seen at once
        self.assertEqual(self.group(fixes=fixes)[0], [])

    def test_a_correction_before_the_week_counts_as_having_shown_her(self):
        fixes = [fixed(1, "Grab Mart", at(1), at(2)), fixed(2, "GrabMart", at(15), at(16))]
        (issue,), _, _ = self.group(fixes=fixes)
        self.assertEqual((issue.times, issue.again), (2, 1))
        # but a shop corrected only before the week, or after it, is another week's
        before = [fixed(1, "Grab Mart", at(1), at(2)), fixed(2, "GrabMart", at(3), at(4))]
        after = [fixed(1, "Grab Mart", at(21), at(22)), fixed(2, "GrabMart", at(22), at(23))]
        self.assertEqual(self.group(fixes=before)[0], [])
        self.assertEqual(self.group(fixes=after)[0], [])

    def test_a_shop_moved_to_two_lines_is_two_shops_worth_of_nothing(self):
        fixes = [
            fixed(1, "Grab Mart", at(14), at(15)),
            fixed(2, "GrabMart", at(16), at(17), line="Transport"),
        ]
        self.assertEqual(self.group(fixes=fixes)[0], [])

    def test_a_call_failing_in_two_runs_or_more_is_one_issue(self):
        lines = [tool(1, "j_a", at(15)), tool(2, "j_a", at(15)), tool(3, "j_b", at(16), outcome="couldnt_finish"),
                 tool(4, "j_c", at(17), name="tool_sheets_batch_get"),
                 tool(5, "j_c", at(17), outcome="done")]  # fmt: skip
        (issue,), _, _ = self.group(lines=lines)
        self.assertEqual(
            (issue.kind, issue.key, issue.fix), ("tool_refused", "gmail_fetch_emails", "check_connector")
        )
        self.assertEqual((issue.times, issue.runs), (3, 2))
        self.assertEqual(issue.links, (("diary", "dl_1"), ("diary", "dl_2"), ("diary", "dl_3")))
        self.assertEqual(self.group(lines=lines[:2])[0], [])  # two, in one run, is weather
        three_in_one = [tool(n, "j_a", at(15)) for n in range(3)]
        self.assertEqual(self.group(lines=three_in_one)[0], [])

    def test_a_task_that_stops_the_same_way_twice_is_one_issue_and_its_runs_arent_another(self):
        lines = [
            Line(1, at(15), "task", "j_a", {"receipts": 3, "fault_too_slow": 1}, "couldnt_finish"),
            Line(2, at(15), "wake_up", "j_a", {"step_read": 1, "tasks_failed": 1, "fault_too_slow": 1},
                 "couldnt_finish"),
            Line(3, at(17), "task", "j_b", {"receipts": 1, "fault_too_slow": 1, "cost_unknown": 1}, "couldnt_finish"),
            Line(4, at(17), "wake_up", "j_b", {"step_read": 1, "fault_too_slow": 1}, "couldnt_finish"),
            Line(5, at(18), "task", "j_c", {"receipts": 2}, "done"),
            Line(6, at(18), "wake_up", "j_c", {"step_plan": 1}, "nothing_to_do"),
        ]  # fmt: skip
        issues, _, _ = self.group(lines=lines)
        self.assertEqual([(i.kind, i.key, i.times, i.fix) for i in issues],
                         [("task_fault", "receipts:fault_too_slow", 2, "check_task")])  # fmt: skip

    def test_a_run_that_stops_for_the_same_fault_twice(self):
        lines = [
            Line(1, at(15), "wake_up", "j_a", {"step_mail": 1, "mail_error": 1}, "couldnt_finish"),
            Line(2, at(16), "wake_up", "j_b", {"step_mail": 1, "mail_error": 1}, "couldnt_finish"),
            Line(3, at(17), "wake_up", "j_c", {"step_plan": 1, "plan_lines": 0}, "couldnt_finish"),
        ]  # fmt: skip
        (issue,), _, _ = self.group(lines=lines)
        self.assertEqual(
            (issue.kind, issue.key, issue.runs, issue.fix), ("run_fault", "mail_error", 2, "check_step")
        )
        self.assertEqual(fleur.review_issue(issue.kind, issue.key, issue.times, issue.runs, 0, None, None, None),
                         "My daily run couldn't finish, for mail_error, on 2 mornings.")  # fmt: skip

    def test_lines_outside_the_week_are_left_out(self):
        lines = [
            tool(1, "j_a", at(13)),
            tool(2, "j_b", at(21)),
            tool(3, "j_c", at(21)),
            tool(4, "j_d", at(20)),
        ]
        self.assertEqual(self.group(lines=lines)[0], [])

    def test_an_issue_the_owner_answered_lately_isnt_raised_again(self):
        fixes = [fixed(1, "Grab Mart", at(14), at(15)), fixed(2, "GrabMart", at(16), at(17))]
        lately = {("shop_line", "grabmart", "groceries"): at(1)}
        issues, _, answered = self.group(fixes=fixes, answered=lately)
        self.assertEqual((issues, answered), ([], 1))
        long_ago = {("shop_line", "grabmart", "groceries"): at(1, month=11)}
        self.assertEqual(len(self.group(fixes=fixes, answered=long_ago)[0]), 1)

    def test_a_week_raises_at_most_its_share_of_issues(self):
        lines = [
            tool(n * 10 + j, f"j_{j}", at(15), name=f"tool_t{n:02d}") for n in range(25) for j in range(3)
        ]
        issues, cut, _ = self.group(lines=lines)
        self.assertEqual((len(issues), cut), (review.ISSUES_MAX, 5))

    def test_the_week_reviewed_is_the_one_before_from_its_monday_on(self):
        self.assertEqual(review.week_of(at(21, 0)), date(2026, 12, 21))  # midnight, Monday, in Manila
        self.assertEqual(review.week_of(at(20, 23)), WEEK)
        self.assertEqual(review.due([], at(21)), WEEK)
        self.assertEqual(review.due([WEEK], at(23)), None)
        self.assertEqual(review.due([WEEK], at(28)), date(2026, 12, 21))
        start, end = review.bounds(WEEK)
        self.assertEqual((start, end), (at(14, 0), at(21, 0)))

    def test_a_fingerprint_covers_what_is_shown_and_every_link(self):
        base = ("ri_1", "shop_line", "grabmart", "GrabMart", "Groceries", 2, [("correction", "k_1")])
        same = review.fingerprint(*base)
        self.assertEqual(same, review.fingerprint(*base))
        for changed in (
            ("ri_1", "shop_line", "grabmart", "GrabMart", "Savings", 2, [("correction", "k_1")]),
            ("ri_1", "shop_line", "grabmart", "GrabMart", "Groceries", 2, [("correction", "k_9")]),
            ("ri_1", "shop_line", "grabmart", "GrabMart", "Groceries", 3, [("correction", "k_1")]),
        ):
            self.assertNotEqual(review.fingerprint(*changed), same)

    def test_a_shop_squashed(self):
        self.assertEqual({review.squash(s) for s in ("Grab Mart", "GRAB-MART", "G.R.A.B. Mart", "GrabMart")},
                         {"grabmart"})  # fmt: skip
        self.assertEqual(review.squash("- . -"), "")


class TheWeek(Case):
    """A week of her daily run, Monday Dec 14 to Sunday Dec 20, reviewed on Monday Dec 21."""

    def setUp(self):
        super().setUp()
        self.seen.start(at(14, 0), at(14, 0))
        self.gmail.add(receipt(at(14, 12), shop="Grab Mart", pesos="640.00", n=1))
        self.gmail.add(receipt(at(14, 13), shop="Kalapati Cafe", pesos="185.00", n=2))
        self.run_once(at(15))  # both on Eating out
        self.move("Grab Mart", "Groceries")  # the owner moves both
        self.move("Kalapati Cafe", "Groceries")
        self.gmail.add(receipt(at(15, 18), shop="GrabMart", pesos="410.00", n=3))
        self.run_once(
            at(16)
        )  # sees both corrections, then puts GrabMart on Eating out: her note is word for word
        self.move("GrabMart", "Groceries")
        self.run_once(at(17))
        for day in (18, 19):  # receipt tasks that stop on two mornings
            self.gmail.add(receipt(at(day - 1, 20), shop="Palengke Market", pesos="99.00", n=day))
            self.her.fail_on = {len(self.her.tasks) + 1}
            self.run_once(at(day))
        self.her.fail_on = set()
        self.run_once(at(20))
        self.monday = self.run_once(at(21))

    def move(self, shop, line):
        row = next(r for r in self.sheets.tabs["Fleur"] if r[1] == shop)
        row[6] = line

    def issues(self):
        return Reviews(self.engine).issues(WEEK)

    def test_the_planted_repeated_failure_comes_out_as_one_grouped_issue(self):
        shop, task = self.issues()
        self.assertEqual((shop.kind, shop.key, shop.shop, shop.was, shop.line), ("shop_line", "grabmart", "GrabMart",
                                                                                "Eating out", "Groceries"))  # fmt: skip
        self.assertEqual((shop.times, shop.again, shop.state, shop.fix), (2, 1, "waiting", "shop_rule"))
        with self.engine.connect() as db:
            moved = set(db.execute(select(CorrectionRow.id).where(CorrectionRow.subject.in_(["Grab Mart",
                                                                                             "GrabMart"]))).scalars())  # fmt: skip
        self.assertEqual({ref for kind, ref in shop.links if kind == "correction"}, moved)
        self.assertEqual(len([k for k, _ in shop.links if k == "expense"]), 2)
        self.assertEqual((task.kind, task.key, task.times), ("task_fault", "receipts:fault_too_slow", 2))
        diary_ids = {f"dl_{n}" for n in self.line_ids("task", "couldnt_finish")}
        self.assertEqual({ref for _, ref in task.links}, diary_ids)

    def line_ids(self, event, outcome):
        from hindsent.infrastructure.db.owner.tables import DiaryRow

        with self.engine.connect() as db:
            return set(
                db.execute(
                    select(DiaryRow.id).where(DiaryRow.event == event, DiaryRow.outcome == outcome)
                ).scalars()
            )

    def test_the_week_is_reviewed_once_on_the_monday_after(self):
        self.assertEqual((self.monday.counts["weeks_reviewed"], self.monday.counts["review_issues"]), (1, 2))
        self.assertIn("2026-12-14", self.monday.ids)
        kept = Reviews(self.engine).week(WEEK)
        self.assertEqual((kept.outcome, kept.issues, kept.job_id), ("done", 2, self.monday.job_id))
        tuesday = self.run_once(at(22))
        self.assertNotIn("step_review", tuesday.counts)
        self.assertEqual(
            Reviews(self.engine).weeks(), [WEEK]
        )  # the week before her first run is none of hers

    def test_the_diary_has_a_line_for_the_week_in_counts(self):
        (line,) = [d for d in Diary(self.engine).of_job(self.monday.job_id) if d.event == "self_review"]
        self.assertEqual(line.outcome, "done")
        self.assertEqual(line.ids[0], "2026-12-14")
        self.assertEqual(set(line.ids[1:]), {i.id for i in self.issues()})
        self.assertEqual({k: line.counts.get(k) for k in ("issues", "corrections", "shop_line", "run_fault",
                                                          "task_fault")},
                         {"issues": 2, "corrections": 3, "shop_line": 1, "run_fault": None, "task_fault": 1})  # fmt: skip
        self.assertEqual(fleur.DIARY_EVENTS["self_review"], "My weekly self-review")
        said = fleur.diary_summary("self_review", line.counts)
        self.assertTrue(said.startswith("2 issues from ") and said.endswith(" lines and 3 corrections."))
        self.assertIn("2 issues from my week's review", fleur.diary_summary("wake_up", self.monday.counts))
        self.assertTrue(trace.scan(self.engine).clean)  # no shop or line in the diary

    def test_her_words_for_each_issue(self):
        shop, task = self.issues()
        self.assertEqual(
            fleur.review_issue(
                shop.kind, shop.key, shop.times, shop.runs, shop.again, shop.shop, shop.line, shop.was
            ),
            'I put "GrabMart" on "Eating out" and you moved it to "Groceries", twice: once after you had shown me.',
        )
        self.assertEqual(fleur.review_fix(shop.fix, shop.key, shop.shop, shop.line),
                         'Put every receipt from "GrabMart" on "Groceries", however its name is written: spaces, '
                         "dots, dashes and capitals aside.")  # fmt: skip
        self.assertEqual(fleur.review_issue(task.kind, task.key, task.times, task.runs, 0, None, None, None),
                         "A receipt task on a fork stopped twice for fault_too_slow, in 2 runs.")  # fmt: skip

    def test_the_owners_yes_puts_that_shop_on_that_line_and_undo_takes_it_back(self):
        shop = self.issues()[0]
        book = Reviews(self.engine)
        with self.assertRaises(NotAnAnswer):
            book.answer(shop.id, True, at(21, 9), "0" * 64)  # not the issue as shown
        accepted = book.answer(shop.id, True, at(21, 9), shop.fingerprint)
        self.assertEqual(accepted.state, "accepted")
        self.assertEqual(book.rules(), {"grabmart": "Groceries"})
        with self.assertRaises(NotAnAnswer):
            book.answer(shop.id, False, at(21, 9))  # answered already
        self.gmail.add(
            receipt(at(21, 12), shop="G.R.A.B. Mart", pesos="275.00", n=30)
        )  # a third way to write it
        ran = self.run_once(at(22))
        self.assertEqual(ran.counts["lines_from_rules"], 1)
        self.assertEqual(
            next(r for r in self.sheets.tabs["Fleur"] if r[1] == "G.R.A.B. Mart")[6], "Groceries"
        )
        self.assertTrue(book.undo(shop.id, at(22, 9)))
        self.assertEqual(book.rules(), {})
        self.assertFalse(book.undo(shop.id, at(22, 9)))
        self.gmail.add(receipt(at(22, 12), shop="G.R.A.B. Mart", pesos="90.00", n=31))
        ran = self.run_once(at(23))
        self.assertFalse(ran.counts["lines_from_rules"])
        self.assertEqual([r[6] for r in self.sheets.tabs["Fleur"] if r[1] == "G.R.A.B. Mart"],
                         ["Groceries", "Eating out"])  # fmt: skip

    def test_a_yes_to_an_issue_changed_since_it_was_shown_changes_nothing(self):
        shop = self.issues()[0]
        with self.engine.begin() as db:
            first = next(ref for kind, ref in shop.links if kind == "expense")
            db.execute(update(ReviewLinkRow).where(ReviewLinkRow.issue_id == shop.id, ReviewLinkRow.ref == first)
                       .values(ref="e_planted"))  # fmt: skip
        with self.assertRaises(NotAnAnswer):
            Reviews(self.engine).answer(shop.id, True, at(21, 9), shop.fingerprint)
        with self.engine.begin() as db:
            db.execute(update(ReviewIssueRow).where(ReviewIssueRow.id == shop.id).values(line="Savings"))
        with self.assertRaises(NotAnAnswer):
            Reviews(self.engine).answer(shop.id, True, at(21, 9), shop.fingerprint)
        self.assertEqual(Reviews(self.engine).rules(), {})

    def test_undo_leaves_a_rule_a_later_yes_made(self):
        shop = self.issues()[0]
        book = Reviews(self.engine)
        book.answer(shop.id, True, at(21, 9), shop.fingerprint)
        with self.engine.begin() as db:  # as a later week's yes for the same shop would leave it
            db.execute(update(ShopRuleRow).values(issue_id="ri_later", line="Eating out"))
        self.assertFalse(book.undo(shop.id, at(22, 9)))
        self.assertEqual(
            (book.rules(), book.issues(ids=[shop.id])[0].state), ({"grabmart": "Eating out"}, "accepted")
        )

    def test_a_yes_to_a_fix_that_says_what_to_look_at_changes_nothing_by_itself(self):
        task = self.issues()[1]
        done = Reviews(self.engine).answer(task.id, True, at(21, 9), task.fingerprint)
        self.assertEqual((done.state, Reviews(self.engine).rules()), ("accepted", {}))
        self.assertIn("changes nothing by itself", fleur.review_answered(done.state, done.fix))

    def test_the_command_shows_each_issue_with_its_fix_and_takes_the_owners_answer(self):
        said = reviewing.show(self.engine)
        self.assertTrue(said[0].startswith("week of 2026-12-14 done, reviewed 2026-12-21 07:00: "))
        shop = self.issues()[0]
        self.assertIn(f"    fingerprint {shop.fingerprint}", said)
        self.assertIn(f"  {shop.id} waiting", said)
        out = io.StringIO()
        with redirect_stdout(out), mock.patch.object(reviewing, "owner_db", return_value=self.path):
            self.assertEqual(reviewing.main(["accept", shop.id, "f" * 64]), 1)
            self.assertEqual(reviewing.main(["accept", shop.id, shop.fingerprint]), 0)
            self.assertEqual(reviewing.main(["rules"]), 0)
            self.assertEqual(reviewing.main(["weeks"]), 0)
        printed = out.getvalue().splitlines()
        self.assertEqual(printed[0], "refused: that isn't the issue as it was shown: nothing was changed")
        self.assertTrue(printed[1].startswith("Accepted. From the next receipt"))
        self.assertEqual(printed[2], "grabmart -> Groceries")
        self.assertEqual(reviewing.show(self.engine, date(2026, 11, 30)), ["2026-11-30 wasn't reviewed"])

    def test_a_week_with_more_lines_than_a_review_reads_is_kept_with_no_issue(self):
        self.run_once(at(22))  # the week of Dec 21 has two runs' lines
        with mock.patch.object(review, "LINES_MAX", 1):
            ran = self.run_once(at(28))
        self.assertEqual(ran.counts["review_too_big"], 1)
        (line,) = [d for d in Diary(self.engine).of_job(ran.job_id) if d.event == "self_review"]
        self.assertEqual((line.outcome, fleur.diary_summary(line.event, line.counts)),
                         ("couldnt_finish", "More lines than one review reads, 1 at most."))  # fmt: skip
        kept = Reviews(self.engine).week(date(2026, 12, 21))
        self.assertEqual((kept.outcome, kept.issues, kept.lines), ("couldnt_finish", 0, 1))

    def test_owner_db_refusing_the_week_leaves_it_for_the_next_run(self):
        from sqlalchemy.exc import OperationalError

        with mock.patch.object(Reviews, "keep", side_effect=OperationalError("x", {}, Exception())):
            ran = self.run_once(at(28))
        self.assertEqual(ran.counts["review_unkept"], 1)
        self.assertNotIn(date(2026, 12, 21), Reviews(self.engine).weeks())
        self.assertEqual(self.run_once(at(29)).counts["weeks_reviewed"], 1)


if __name__ == "__main__":
    unittest.main()
