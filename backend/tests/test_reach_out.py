"""Reaching out first (build plan, Phase 4, task 3): the quiet-days count, the one nudge, and what counts as the owner
being active. Against fake activity on a fake Sheets shaped like the real one, one run a day at 7:00 Manila. No
network.

Done when: a planted quiet stretch gets one nudge, and activity resets the count.
"""

import shutil
import tempfile
import unittest
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path

from sqlalchemy import insert, select, update

from hindsent.domain import checkins, fleur
from hindsent.domain.checkins import MANILA, Activity, decide, quiet_days
from hindsent.infrastructure.db.engine import open_db
from hindsent.infrastructure.db.owner.migrate import owner_db, upgrade_owner
from hindsent.infrastructure.db.owner.repository import Checkins, DiaryLine, SheetCopies
from hindsent.infrastructure.db.owner.tables import CheckinRow
from hindsent.infrastructure.mail import SheetReader, SheetSettings, TooMuch, Unavailable, tab_range
from hindsent.services import reach_out
from hindsent.services.reach_out import step

from .fake_gmail import FLY_REFUSES, ok
from .fake_sheets import BUDGET, PLANNER, FakeSheets


def manila(day: date, hour: int = 7, minute: int = 0) -> datetime:
    return datetime.combine(day, time(hour, minute), MANILA).astimezone(UTC)


START = date(2026, 12, 1)


class QuietDays(unittest.TestCase):
    def test_whole_days_in_manila(self):
        last = manila(START, 20)  # Dec 1, 8 PM in Manila
        self.assertEqual(quiet_days(last, manila(date(2026, 12, 2))), 0)
        self.assertEqual(quiet_days(last, manila(date(2026, 12, 4))), 2)
        self.assertEqual(quiet_days(last, manila(date(2026, 12, 5))), 3)
        # 11:30 PM in Manila is 3:30 PM in UTC, on the same day in both, and 0:30 AM is the day before in UTC
        self.assertEqual(quiet_days(manila(START, 23, 30), manila(date(2026, 12, 5))), 3)
        self.assertEqual(quiet_days(manila(date(2026, 12, 2), 0, 30), manila(date(2026, 12, 5))), 2)
        self.assertEqual(quiet_days(manila(date(2026, 12, 5), 6), manila(date(2026, 12, 5))), 0)

    def test_a_time_needs_a_zone(self):
        with self.assertRaises(ValueError):
            quiet_days(manila(START).replace(tzinfo=None), manila(START))
        with self.assertRaises(ValueError):
            decide(Activity(watching_since=manila(START).replace(tzinfo=None)), manila(START))

    def test_one_nudge_a_quiet_stretch(self):
        first = manila(START)
        on = lambda d: manila(date(2026, 12, d))
        self.assertFalse(decide(Activity(first), on(4)).nudge)  # Dec 2 and 3 were quiet
        due = decide(Activity(first), on(5))
        self.assertEqual((due.quiet_days, due.nudge, due.drop_waiting), (3, True, False))
        again = decide(Activity(first, nudged_at=on(5)), on(9))
        self.assertEqual((again.quiet_days, again.nudge, again.drop_waiting), (7, False, False))
        # an answer, then three quiet days: a new stretch, a new nudge, and the old one is moot
        back = decide(Activity(first, answered_at=on(9), nudged_at=on(5)), on(10))
        self.assertEqual((back.quiet_days, back.nudge, back.drop_waiting), (0, False, True))
        later = decide(Activity(first, answered_at=on(9), nudged_at=on(5)), on(13))
        self.assertEqual((later.quiet_days, later.nudge), (3, True))
        # a sheet change counts as an answer does
        self.assertFalse(decide(Activity(first, sheets_changed_at=on(4)), on(5)).nudge)

    def test_an_answer_given_during_the_run_is_now(self):
        now = manila(date(2026, 12, 5))
        d = decide(
            Activity(manila(START), answered_at=now + timedelta(seconds=30), nudged_at=now - timedelta(1)),
            now,
        )
        self.assertEqual((d.last_active, d.quiet_days, d.nudge, d.drop_waiting), (now, 0, False, True))


class Case(unittest.TestCase):
    def setUp(self):
        self.sheets = FakeSheets()
        self.sheets.planner = {"2026": [["DECEMBER 2026"], ["SUN", "MON"], ["", "1"], ["", "Mia's wedding"]],
                               "Japan trip": [["Item", "Cost"], ["Flights", 18000]]}  # fmt: skip
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder)
        path = owner_db(folder)
        upgrade_owner(path)
        self.engine = open_db(path)
        self.addCleanup(self.engine.dispose)
        self.planner = PLANNER

    def reader(self) -> SheetReader:
        settings = SheetSettings(
            _env_file=None, connector="custom_api/x", account_id="ca_s", user_id="u", budget_id=BUDGET,
            planner_id=self.planner,
        )  # fmt: skip
        return SheetReader(settings, self.sheets.send, self.sheets.slept.append)

    def run_on(self, day: date) -> reach_out.Reached:
        """One daily run, as the daily run calls it: a reader of its own, at 7:00 Manila."""
        return step(self.engine, self.reader(), manila(day))

    def answer(self, at: datetime, checkin_id: str | None = None) -> None:
        """The owner answers one of her questions: the one named, or a new one about something they paid."""
        with self.engine.begin() as db:
            if checkin_id:
                db.execute(
                    update(CheckinRow)
                    .where(CheckinRow.id == checkin_id)
                    .values(state="answered", answered_at=at)
                )
            else:
                db.execute(
                    insert(CheckinRow).values(
                        id=f"c_{at:%m%d%H%M}", kind="unseen_spending", about="none", about_id=None, ask_at=at,
                        state="answered", answered_at=at, became="nothing", became_id=None,
                    )
                )  # fmt: skip

    def ask(self, n: int) -> None:
        with self.engine.begin() as db:
            for i in range(n):
                db.execute(
                    insert(CheckinRow).values(
                        id=f"q_{i}", kind="unseen_spending", about="none", about_id=None, ask_at=manila(START),
                        state="waiting", answered_at=None, became=None, became_id=None,
                    )
                )  # fmt: skip

    def nudges(self) -> list[tuple[str, datetime, str]]:
        with self.engine.connect() as db:
            rows = db.execute(
                select(CheckinRow.id, CheckinRow.ask_at, CheckinRow.state)
                .where(CheckinRow.kind == checkins.NUDGE)
                .order_by(CheckinRow.ask_at)
            ).all()
        return [tuple(r) for r in rows]

    def type_in(self, tab: str, row: int, col: int, value, book=None) -> None:
        self.sheets.set(tab, row, col, value) if book is None else _set(book, tab, row, col, value)


def _set(book, tab, row, col, value):
    rows = book[tab]
    while len(rows) < row:
        rows.append([])
    while len(rows[row - 1]) <= col:
        rows[row - 1].append("")
    rows[row - 1][col] = value


def days(first: date, n: int) -> list[date]:
    return [first + timedelta(d) for d in range(n)]


class AgainstFakeActivity(Case):
    """A month of daily runs, with the owner's activity planted on given days."""

    def test_a_planted_quiet_stretch_gets_one_nudge_and_activity_resets_the_count(self):
        booked = {}
        for day in days(START, 31):
            if day.day in (2, 3):  # the owner edits a line in the plan, then answers a question
                self.type_in("Recurring Allocations", 2, 1, 6000 + day.day)
            if day.day == 4:  # answered the evening before
                self.answer(manila(date(2026, 12, 3), 21))
            if day.day == 20:  # back after a long quiet: a new amount in the plan
                self.type_in("Recurring Allocations", 2, 1, 6500)
            got = self.run_on(day)
            self.assertEqual(got.outcome, "done")
            if got.counts["nudges"]:
                booked[day.day] = got.ids
        # Dec 3, 9 PM was the last thing they did: Dec 4, 5 and 6 were quiet, so the nudge comes on Dec 7, once.
        # Seen on Dec 20, the new amount drops it and starts again: Dec 21, 22 and 23 quiet, a nudge on Dec 24.
        self.assertEqual(sorted(booked), [7, 24])
        n = self.nudges()
        self.assertEqual([(i, s) for i, _, s in n], [(booked[7][0], "dropped"), (booked[24][0], "waiting")])
        self.assertEqual([a for _, a, _ in n], [manila(date(2026, 12, 7)), manila(date(2026, 12, 24))])

    def test_the_count_and_its_diary_line(self):
        first = self.run_on(START)
        self.assertEqual(
            first.counts,
            {"sheets_read": 2, "sheets_changed": 0, "quiet_days": 0, "nudges": 0, "nudges_dropped": 0},
        )
        for day in days(date(2026, 12, 2), 3):
            self.assertEqual(self.run_on(day).counts["nudges"], 0)
        due = self.run_on(date(2026, 12, 5))  # Dec 2, 3 and 4 were quiet
        self.assertEqual((due.counts["quiet_days"], due.counts["nudges"]), (3, 1))
        # it fits the daily run's one diary line, which takes names, counts and IDs only
        DiaryLine(at=manila(date(2026, 12, 5)), event="wake_up", started_by="automation", counts=due.counts,
                  ids=due.ids, outcome="done")  # fmt: skip

    def test_an_answer_to_the_nudge_itself_starts_a_new_stretch(self):
        for day in days(START, 5):
            got = self.run_on(day)
        (nudge,) = got.ids
        self.answer(manila(date(2026, 12, 5), 9), nudge)
        later = [self.run_on(d).counts["nudges"] for d in days(date(2026, 12, 6), 10)]
        self.assertEqual(later, [0, 0, 0, 1, 0, 0, 0, 0, 0, 0])  # Dec 6, 7 and 8 quiet: one more, on Dec 9
        self.assertEqual([s for _, _, s in self.nudges()], ["answered", "waiting"])

    def test_her_own_logging_is_not_the_owner_touching_the_sheet(self):
        self.run_on(START)
        for n, day in enumerate(days(date(2026, 12, 2), 4), 2):
            # she logs a row, and the month's total, a formula over her tab, works out to more
            self.type_in("Fleur", n, 0, 46357 + n)
            self.sheets.shows[("Spent by month", 2, 2)] = 100 * n
            got = self.run_on(day)
            self.assertEqual(got.counts["sheets_changed"], 0)
        self.assertEqual(got.counts["nudges"], 1)

    def test_a_change_to_the_planner_counts(self):
        self.run_on(START)
        self.run_on(date(2026, 12, 2))
        _set(self.sheets.planner, "2026", 4, 1, "Mia's wedding (crossed out)")
        self.assertEqual(self.run_on(date(2026, 12, 3)).counts["sheets_changed"], 1)
        self.assertEqual(
            [self.run_on(d).counts["nudges"] for d in days(date(2026, 12, 4), 5)], [0, 0, 0, 1, 0]
        )

    def test_a_new_tab_or_a_renamed_one_counts(self):
        self.run_on(START)
        self.sheets.planner["Wishlist"] = [["Item"]]
        self.assertEqual(self.run_on(date(2026, 12, 2)).counts["sheets_changed"], 1)
        self.sheets.planner["Wish list"] = self.sheets.planner.pop("Wishlist")
        self.assertEqual(self.run_on(date(2026, 12, 3)).counts["sheets_changed"], 1)
        self.assertEqual(self.run_on(date(2026, 12, 4)).counts["sheets_changed"], 0)

    def test_without_a_planner_the_budget_sheet_is_enough(self):
        self.planner = ""
        got = [self.run_on(d).counts for d in days(START, 5)]
        self.assertEqual([c["sheets_read"] for c in got], [1, 1, 1, 1, 1])
        self.assertEqual([c["nudges"] for c in got], [0, 0, 0, 0, 1])
        self.assertNotIn(PLANNER, str(self.sheets.asked))

    def test_skipped_runs_still_give_one_nudge(self):
        self.run_on(START)
        got = self.run_on(date(2026, 12, 9))  # the Sprite missed a week
        self.assertEqual((got.counts["quiet_days"], got.counts["nudges"]), (7, 1))
        self.assertEqual(self.run_on(date(2026, 12, 10)).counts["nudges"], 0)

    def test_a_change_seen_after_skipped_runs_is_activity(self):
        self.run_on(START)
        self.type_in("Budget", 2, 1, 2000)
        got = self.run_on(date(2026, 12, 9))
        self.assertEqual(
            (got.counts["sheets_changed"], got.counts["quiet_days"], got.counts["nudges"]), (1, 0, 0)
        )

    def test_a_busy_week_gets_no_nudge(self):
        """Safety rule 26: she doesn't flood you. A week of activity, every other day, and not one nudge."""
        self.run_on(START)
        for day in days(date(2026, 12, 2), 28):
            if day.day % 3 == 0:
                self.type_in("Recurring Allocations", 3, 0, f"Line {day.day}")
            elif day.day % 3 == 1:
                self.answer(manila(day, 12))
            self.assertEqual(self.run_on(day).counts["nudges"], 0, day)
        self.assertEqual(self.nudges(), [])

    def test_two_runs_on_one_day_book_one_nudge(self):
        for day in days(START, 5):
            self.run_on(day)
        again = step(self.engine, self.reader(), manila(date(2026, 12, 5), 7, 30))
        self.assertEqual(again.counts["nudges"], 0)
        self.assertEqual(len(self.nudges()), 1)


class WhenASheetCantBeRead(Case):
    def test_nothing_changes_and_no_nudge(self):
        for day in days(START, 4):
            self.run_on(day)
        self.sheets.next = [
            None,
            None,
            FLY_REFUSES,
        ]  # the budget sheet is read, then the planner's tab names refused
        got = self.run_on(date(2026, 12, 5))
        self.assertEqual((got.outcome, got.counts, got.ids), ("couldnt_finish", {"sheets_unread": 1}, []))
        self.assertEqual(self.nudges(), [])
        self.assertEqual(SheetCopies(self.engine).get("budget").read_at, manila(date(2026, 12, 4)))
        self.assertEqual(self.run_on(date(2026, 12, 6)).counts["nudges"], 1)  # the next run counts every day

    def test_a_partial_read_keeps_no_copy(self):
        self.run_on(START)
        self.type_in("Budget", 2, 1, 2000)
        self.sheets.next = [
            None,
            ok({"spreadsheetId": BUDGET, "valueRanges": []}),
        ]  # the values come back empty
        self.assertEqual(self.run_on(date(2026, 12, 2)).outcome, "couldnt_finish")
        self.assertEqual(
            self.run_on(date(2026, 12, 3)).counts["sheets_changed"], 1
        )  # still seen, a day later

    def test_her_tab_alone_is_never_read_and_every_read_is_as_typed(self):
        self.run_on(START)
        reads = [a for action, a in self.sheets.asked if action == "GOOGLESHEETS_BATCH_GET"]
        self.assertEqual({a["valueRenderOption"] for a in reads}, {"FORMULA"})
        ranges = [r for a in reads for r in a["ranges"]]
        self.assertEqual(
            ranges,
            ["'Budget'!A1:ZZZ", "'Recurring Allocations'!A1:ZZZ", "'Spent by month'!A1:ZZZ",
             "'2026'!A1:ZZZ", "'Japan trip'!A1:ZZZ"],
        )  # fmt: skip
        self.assertEqual(self.sheets.actions().count("GOOGLESHEETS_GET_SHEET_NAMES"), 2)
        self.assertEqual(len(self.sheets.asked), 4)  # two calls a sheet


class TheSheetReader(Case):
    def test_tab_names(self):
        self.assertEqual(
            self.reader().tabs("budget"), ["Budget", "Recurring Allocations", "Spent by month", "Fleur"]
        )
        for bad in ([], ["Budget", "Budget"], ["Budget", 3], ["x" * 101], [""], "Budget", None):
            self.sheets.next = [ok({"sheet_names": bad})]
            with self.assertRaises(Unavailable, msg=bad):
                self.reader().tabs("budget")
        self.sheets.next = [ok({"sheet_names": [f"Trip {n}" for n in range(61)]})]
        with self.assertRaises(TooMuch):
            self.reader().tabs("budget")

    def test_a_tab_named_with_a_quote_is_read_whole(self):
        self.sheets.planner = {"Mia's wedding": [["Gift", 3000]]}
        self.assertEqual(tab_range("Mia's wedding"), "'Mia''s wedding'!A1:ZZZ")
        self.assertEqual(
            self.reader().values("planner", [tab_range("Mia's wedding")], formulas=True), [[["Gift", 3000]]]
        )

    def test_formulas_read_as_typed(self):
        self.sheets.set("Spent by month", 2, 2, '=SUMIFS(Fleur!D:D, Fleur!G:G, "Groceries")')
        self.sheets.shows[("Spent by month", 2, 2)] = 1234.5
        (typed,) = self.reader().values("budget", ["'Spent by month'!A1:ZZZ"], formulas=True)
        (shown,) = self.reader().values("budget", ["'Spent by month'!A1:ZZZ"], shown=False)
        self.assertEqual((typed[1][2], shown[1][2]), ('=SUMIFS(Fleur!D:D, Fleur!G:G, "Groceries")', 1234.5))

    def test_tab_ids_for_links_ask_for_nothing_else(self):
        self.sheets.next = [ok({"sheets": [{"properties": {"sheetId": 0, "title": "Budget"}},
                                           {"properties": {"sheetId": 17, "title": "Fleur"}}]})]  # fmt: skip
        self.assertEqual(self.reader().tab_ids("budget"), (BUDGET, {"Budget": 0, "Fleur": 17}))
        action, arguments = self.sheets.asked[-1]
        self.assertEqual(
            (action, arguments["fields"]),
            ("GOOGLESHEETS_GET_SPREADSHEET_INFO", "sheets(properties(sheetId,title))"),
        )
        self.assertNotIn("includeGridData", arguments)
        for bad in ([{"properties": {"sheetId": -1, "title": "Budget"}}], [{"properties": {"sheetId": "0", "title": "B"}}],
                    [{"properties": {"sheetId": 1, "title": ""}}], [{"properties": {"sheetId": True, "title": "B"}}],
                    [{"properties": {"sheetId": 1, "title": "B"}}, {"properties": {"sheetId": 2, "title": "B"}}], ["x"]):  # fmt: skip
            self.sheets.next = [ok({"sheets": bad})]
            with self.assertRaises(Unavailable, msg=bad):
                self.reader().tab_ids("budget")

    def test_has(self):
        self.assertTrue(self.reader().has("planner"))
        self.planner = ""
        self.assertFalse(self.reader().has("planner"))
        self.assertTrue(self.reader().has("budget"))


class FleursWords(Case):
    def test_what_she_says_with_the_nudge(self):
        for day in days(START, 5):
            self.run_on(day)
        said = lambda when: [s.text for s in reach_out.said(self.engine, when)]
        self.assertEqual(
            said(manila(date(2026, 12, 5), 8)),
            ["I haven't seen a change in your sheets or heard from you in 3 days.",
             "If you spent anything I can't see in your email, tell me and I'll log it."],
        )  # fmt: skip
        self.ask(2)  # two of her questions waiting, and one she hasn't asked yet
        with self.engine.begin() as db:
            db.execute(
                update(CheckinRow).where(CheckinRow.id == "q_1").values(ask_at=manila(date(2026, 12, 9)))
            )
        self.assertEqual(said(manila(date(2026, 12, 5), 8))[1], "One of my questions is waiting for you.")
        self.assertTrue(
            all(s.quote is None for s in reach_out.said(self.engine, manila(date(2026, 12, 5), 8)))
        )
        # said on the morning it was booked, and not again: a quiet owner hears it once
        self.run_on(date(2026, 12, 6))
        self.assertEqual(said(manila(date(2026, 12, 6), 8)), [])

    def test_a_moot_nudge_says_nothing(self):
        self.assertEqual(reach_out.said(self.engine, manila(START)), [])  # she has never read the sheets
        for day in days(START, 5):
            self.run_on(day)
        self.answer(manila(date(2026, 12, 5), 7, 30))  # answered before the note went out
        self.assertEqual(reach_out.said(self.engine, manila(date(2026, 12, 5), 8)), [])

    def test_one_day_and_one_question(self):
        self.assertEqual(
            [s.text for s in fleur.nudge(1, 1)],
            ["I haven't seen a change in your sheets or heard from you in a day.",
             "One of my questions is waiting for you.",
             "If you spent anything I can't see in your email, tell me and I'll log it."],
        )  # fmt: skip


class TheRecords(Case):
    def test_a_second_waiting_nudge_is_refused(self):
        quiet = Checkins(self.engine)
        self.assertIsNotNone(quiet.add_nudge(manila(START)))
        self.assertIsNone(quiet.add_nudge(manila(date(2026, 12, 2))))
        self.assertEqual(len(self.nudges()), 1)

    def test_the_first_read_is_no_change_and_the_clock_cant_go_back(self):
        copies = SheetCopies(self.engine)
        self.assertEqual(copies.keep({"budget": ("a" * 64, 3)}, manila(START)), 0)
        self.assertEqual(copies.keep({"budget": ("a" * 64, 3)}, manila(date(2026, 12, 2))), 0)
        both = {"budget": ("b" * 64, 3), "planner": ("c" * 64, 2)}
        self.assertEqual(
            copies.keep(both, manila(date(2026, 12, 3))), 1
        )  # the planner's first read is no change
        self.assertEqual(copies.last_change(), manila(date(2026, 12, 3)))
        self.assertEqual(copies.first_read(), manila(START))
        with self.assertRaises(ValueError):  # all or none: the planner's copy isn't kept either
            copies.keep({"planner": ("d" * 64, 2), "budget": ("e" * 64, 3)}, manila(date(2026, 12, 2)))
        self.assertEqual(copies.get("planner").hash, "c" * 64)
        with self.assertRaises(ValueError):
            copies.keep({"budget": ("Groceries", 3)}, manila(date(2026, 12, 4)))

    def test_any_character_in_a_cell_hashes(self):
        self.sheets.set("Budget", 2, 0, "\ud800 lone half of a pair")
        self.assertEqual(self.run_on(START).outcome, "done")

    def test_no_cell_is_kept(self):
        self.sheets.set("Recurring Allocations", 2, 0, "Groceries at Kalapati")
        self.run_on(START)
        with self.engine.connect() as db:
            dump = "\n".join(db.connection.dbapi_connection.iterdump())
        self.assertNotIn("Kalapati", dump)
        self.assertNotIn("Recurring", dump)
        self.assertNotIn("wedding", dump)


if __name__ == "__main__":
    unittest.main()
