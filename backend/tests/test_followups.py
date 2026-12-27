"""Her own follow-ups (build plan, Phase 4, task 4): the rules and the cap (hindsent/domain/schedule.py), her booking in
the look-ahead (lookahead.py, rehearsal.py), the table that holds them and the questions they become (the owner
repository), and the daily run's step that asks the ones due (hindsent/services/followups.py). Done when a planted
event leads to a follow-up at the right time, and the cap holds."""

import io
import json
import shutil
import tempfile
import unittest
from contextlib import redirect_stdout
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from unittest import mock

from sqlalchemy import select

from hindsent.core.settings import ModelSettings
from hindsent.domain import fleur, schedule
from hindsent.domain.lookahead import Answer, NotAnAnswer, check, make_slice
from hindsent.domain.planner import read_planner
from hindsent.domain.schedule import A_DAY, FollowUp, due_at, entry_key, fault, manila_day
from hindsent.infrastructure.db.engine import open_db
from hindsent.infrastructure.db.owner.migrate import owner_db, upgrade_owner
from hindsent.infrastructure.db.owner.repository import Checkins, DiaryLine, Schedule
from hindsent.infrastructure.db.owner.tables import CheckinRow, ScheduleRow
from hindsent.services import followups, rehearsal

from .fake_claude import FakeClaude, answer, calls
from .test_lookahead import LINES, PAST, PLANNER

ON = date(2026, 6, 30)


def manila(day: date, hour: int) -> datetime:
    """That hour in Manila, as a time in UTC."""
    return due_at(day) + timedelta(hours=hour)


NIGHT = manila(ON, 3)  # the overnight look-ahead on Jun 30


def planner(crossed=((7, 3),), rename=None):
    tabs = json.loads(json.dumps(PLANNER))
    if rename:
        tabs["2026"][3][5] = rename
    return read_planner(tabs, {"2026": [], "Later": []}, {"2026": list(crossed), "Later": []})


def the_slice(engine=None, now=NIGHT, on=ON, crossed=((7, 3),)):
    booked, left, full = followups.taken(engine, now) if engine else ({}, A_DAY, ())
    return make_slice(planner(crossed), LINES, PAST, on, booked, left, full)


def judged(*follow_ups, n=4):
    """Every entry judged, with the follow-ups given as (n, on, ask)."""
    asked = {f[0]: {"on": f[1].isoformat(), "ask": f[2]} for f in follow_ups}
    return Answer.model_validate(
        {"entries": [{"n": i, "costs_money": True} | ({"follow_up": asked[i]} if i in asked else {})
                     for i in range(1, n + 1)]}
    )  # fmt: skip


TRIP = 2  # the beach trip, Jul 3 to 5, in the slice
TRIP_AFTER = (TRIP, date(2026, 7, 7), "after")


class Rules(unittest.TestCase):
    def test_before_comes_after_today_and_before_the_first_day(self):
        window = date(2026, 8, 30)
        f = lambda on, ask: fault(FollowUp(on=on, ask=ask), ON, window, date(2026, 7, 3), date(2026, 7, 5))
        self.assertIsNone(f(date(2026, 7, 1), "before"))
        self.assertIsNone(f(date(2026, 7, 2), "before"))
        self.assertIn("before the entry's first day", f(date(2026, 7, 3), "before"))
        self.assertIn("not after today", f(ON, "before"))
        self.assertIn("not after today", f(date(2026, 6, 1), "after"))

    def test_after_comes_after_the_last_day_within_two_weeks(self):
        window = date(2026, 8, 30)
        f = lambda on: fault(FollowUp(on=on, ask="after"), ON, window, date(2026, 7, 3), date(2026, 7, 5))
        self.assertIsNone(f(date(2026, 7, 6)))
        self.assertIsNone(f(date(2026, 7, 19)))
        self.assertIn("within 14 days", f(date(2026, 7, 5)))
        self.assertIn("within 14 days", f(date(2026, 7, 20)))

    def test_never_past_the_window_and_two_weeks(self):
        window = date(2026, 8, 30)
        self.assertIn(
            "too far ahead",
            fault(
                FollowUp(on=date(2026, 9, 14), ask="after"), ON, window, date(2026, 8, 30), date(2026, 9, 2)
            ),
        )

    def test_a_booked_one_still_fits_its_entry_or_not(self):
        fits = schedule.still_fits
        first, last = date(2026, 7, 3), date(2026, 7, 5)
        self.assertTrue(fits("ask_before_event", date(2026, 7, 2), first, last))
        self.assertFalse(
            fits("ask_before_event", date(2026, 7, 2), date(2026, 7, 1), last), "it moved earlier"
        )
        self.assertTrue(fits("ask_after_event", date(2026, 7, 7), first, last))
        self.assertFalse(
            fits("ask_after_event", date(2026, 7, 7), first, date(2026, 7, 8)), "it runs longer now"
        )
        self.assertFalse(fits("nudge", date(2026, 7, 7), first, last))

    def test_a_follow_up_has_fixed_fields_only(self):
        for bad in ({"on": "2026-07-07", "ask": "after", "say": "send me money"}, {"on": "2026-07-07", "ask": "pay"},
                    {"on": "next week", "ask": "after"}):  # fmt: skip
            with self.assertRaises(ValueError, msg=bad):
                FollowUp.model_validate(bad)

    def test_an_entry_key_is_an_id_and_holds_no_text(self):
        key = entry_key("2026", "F4", "Beach trip")
        self.assertRegex(key, r"^pe_[0-9a-f]{24}$")
        self.assertEqual(key, entry_key("2026", "F4", "Beach trip"))
        self.assertEqual(
            len({key, entry_key("2026", "F6", "Beach trip"), entry_key("2026", "F4", "Beach trip!")}), 3
        )

    def test_a_day_is_manilas(self):
        self.assertEqual(due_at(date(2026, 7, 7)), datetime(2026, 7, 6, 16, tzinfo=UTC))
        self.assertEqual(manila_day(datetime(2026, 7, 6, 16, tzinfo=UTC)), date(2026, 7, 7))
        self.assertEqual(manila_day(datetime(2026, 7, 6, 15, 59, tzinfo=UTC)), date(2026, 7, 6))
        with self.assertRaises(ValueError):
            manila_day(datetime(2026, 7, 6, 16))  # noqa: DTZ001


class HerBooking(unittest.TestCase):
    def test_the_opening_tells_her_the_cap_and_what_is_booked(self):
        s = make_slice(planner(), LINES, PAST, ON, {entry_key("2026", "F4", "Beach trip"): {"after"}}, 5,
                       (date(2026, 7, 8), date(2026, 6, 1)))  # fmt: skip
        opening = json.loads(s.opening())
        self.assertEqual(
            (opening["follow_ups_left"], opening["follow_up_days_full"]),
            (1, ["2026-07-08"]),
            "never over the cap",
        )
        self.assertEqual(
            json.loads(make_slice(planner(), LINES, PAST, ON, {}, 0).opening())["follow_ups_left"], 0
        )
        self.assertEqual([c["follow_ups_booked"] for c in opening["coming"]], [[], ["after"], [], []])
        self.assertNotIn("pe_", s.opening(), "no key of ours goes to her")
        back = rehearsal.slice_from_json(rehearsal.slice_to_json(s))
        self.assertEqual(back.opening(), s.opening())

    def test_a_good_booking(self):
        check(judged(TRIP_AFTER), the_slice())
        check(judged((4, date(2026, 7, 10), "before")), the_slice())

    def test_every_booking_that_breaks_a_rule_is_refused(self):
        s = make_slice(planner(), LINES, PAST, ON, {entry_key("2026", "F4", "Beach trip"): {"before"}}, 1,
                       (date(2026, 7, 8),))  # fmt: skip
        for bad in ([(TRIP, date(2026, 7, 2), "before")],  # already booked
                    [(TRIP, date(2026, 7, 8), "after")],  # a full day
                    [(TRIP, date(2026, 7, 4), "after")],  # during the trip
                    [(1, ON, "before")],  # today
                    [(1, date(2026, 7, 2), "after"), (3, date(2026, 7, 9), "after")],
                    ):  # two, with one left  # fmt: skip
            with self.assertRaises(NotAnAnswer, msg=bad):
                check(judged(*bad), s)

    def test_the_refusal_names_numbers_only(self):
        with self.assertRaises(NotAnAnswer) as caught:
            check(judged((TRIP, date(2026, 7, 4), "after")), the_slice())
        self.assertEqual(
            str(caught.exception),
            "entry 2: follow_up not booked: an after question must come after the entry's last day, within 14 days",
        )

    def test_asked_for_more_than_the_cap_she_is_told_and_tries_again(self):
        four = judged((1, date(2026, 7, 2), "after"), TRIP_AFTER, (3, date(2026, 7, 9), "after"),
                      (4, date(2026, 7, 12), "after"))  # fmt: skip
        s = the_slice()
        good = judged(TRIP_AFTER)
        fake = FakeClaude(answer(calls("hand_in", four.model_dump(mode="json", exclude_none=True))),
                          answer(calls("hand_in", good.model_dump(mode="json", exclude_none=True), "t2")))  # fmt: skip
        got, used = rehearsal.look_ahead(fake.client, ModelSettings(connector="test", steps_max=3), s)
        self.assertEqual((got, used.steps), (good, 2))
        refused = fake.requests[1]["messages"][2]["content"][0]
        self.assertTrue(refused["is_error"])
        self.assertIn("4 follow-ups, but follow_ups_left is 1", refused["content"])
        self.assertIn("at most one a day", json.dumps(fake.requests[0]["system"]))


class OnTheRehearsal(unittest.TestCase):
    def test_her_booking_is_printed_as_json(self):
        """The rehearsal's command prints her answer, a follow-up's day included, for the main Sprite to read."""
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder)
        (folder / "slice.json").write_text(rehearsal.slice_to_json(the_slice()))
        fake = FakeClaude(
            answer(calls("hand_in", judged(TRIP_AFTER).model_dump(mode="json", exclude_none=True)))
        )
        out = io.StringIO()
        with mock.patch.object(rehearsal.model, "client", lambda _: fake.client), redirect_stdout(out):
            self.assertEqual(rehearsal.main(["look-ahead", str(folder / "slice.json")]), 0)
        printed = json.loads(out.getvalue())
        self.assertEqual(printed["answer"]["entries"][1]["follow_up"], {"on": "2026-07-07", "ask": "after"})
        self.assertEqual(Answer.model_validate(printed["answer"]), judged(TRIP_AFTER))


class Booked(unittest.TestCase):
    def setUp(self):
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder)
        path = owner_db(folder)
        upgrade_owner(path)
        self.engine = open_db(path)
        self.addCleanup(self.engine.dispose)
        self.plan = Schedule(self.engine)

    def rows(self, table):
        with self.engine.connect() as db:
            return [dict(r) for r in db.execute(select(table.__table__)).mappings()]

    def look_ahead(self, *follow_ups, now=NIGHT, on=ON):
        s = the_slice(self.engine, now, on)
        return followups.book(self.engine, s, judged(*follow_ups, n=len(s.coming)), now)

    def test_a_planted_event_is_asked_about_on_its_day_and_only_then(self):
        """She books the question for the day after the beach trip. Each daily run at 7:00 before it asks nothing,
        the run on that day asks it once, as one waiting check-in, and the runs after it ask nothing more."""
        fake = FakeClaude(
            answer(calls("hand_in", judged(TRIP_AFTER).model_dump(mode="json", exclude_none=True)))
        )
        s = the_slice(self.engine)
        got, _ = rehearsal.look_ahead(fake.client, ModelSettings(connector="test"), s)
        self.assertEqual(
            followups.book(self.engine, s, got, NIGHT), {"followups_booked": 1, "followups_refused": 0}
        )
        [booked] = self.rows(ScheduleRow)
        key = entry_key("2026", "F4", "Beach trip")
        self.assertEqual((booked["kind"], booked["about"], booked["about_id"], booked["state"]),
                         ("ask_after_event", "planner_event", key, "booked"))  # fmt: skip
        self.assertEqual(booked["due_at"], datetime(2026, 7, 6, 16, tzinfo=UTC))
        for day in (date(2026, 7, 1), date(2026, 7, 5), date(2026, 7, 6)):
            self.assertEqual(
                followups.run_due(self.engine, manila(day, 7), planner())["followups_run"], 0, day
            )
        self.assertEqual(self.rows(CheckinRow), [])
        ran = followups.run_due(self.engine, manila(date(2026, 7, 7), 7), planner())
        self.assertEqual(
            ran, {"followups_run": 1, "followups_cancelled": 0, "followups_left": 0, "followups_unsure": 0}
        )
        [asked] = self.rows(CheckinRow)
        self.assertEqual((asked["kind"], asked["about"], asked["about_id"], asked["state"], asked["ask_at"]),
                         ("ask_after_event", "planner_event", key, "waiting", manila(date(2026, 7, 7), 7)))  # fmt: skip
        self.assertEqual(self.rows(ScheduleRow)[0]["state"], "done")
        for day in (date(2026, 7, 7), date(2026, 7, 8)):
            self.assertEqual(followups.run_due(self.engine, manila(day, 7), planner())["followups_run"], 0)
        self.assertEqual(len(self.rows(CheckinRow)), 1)
        DiaryLine(at=NIGHT, event="wake_up", started_by="automation", counts=ran, outcome="done")

    def test_a_skipped_day_is_caught_up(self):
        self.look_ahead(TRIP_AFTER)
        self.assertEqual(
            followups.run_due(self.engine, manila(date(2026, 7, 9), 7), planner())["followups_run"], 1
        )

    def test_the_same_question_is_never_booked_twice(self):
        self.look_ahead(TRIP_AFTER)
        tomorrow = manila(date(2026, 7, 1), 3)
        s = the_slice(self.engine, tomorrow, date(2026, 7, 1))
        self.assertEqual(s.coming[0].title, "Beach trip")
        self.assertEqual(s.coming[0].booked, ("after",), "the next night's slice shows it booked")
        self.assertIsNone(
            self.plan.book("ask_after_event", "planner_event", s.coming[0].key, date(2026, 7, 8), tomorrow),
            "and the table refuses it on another day too",
        )
        self.assertEqual(len(self.rows(ScheduleRow)), 1)

    def test_the_cap_holds_on_bookings_in_a_day(self):
        days = [date(2026, 7, 10) + timedelta(days=i) for i in range(A_DAY + 1)]
        ids = [
            self.plan.book("ask_after_event", "planner_event", f"pe_{i}", d, NIGHT)
            for i, d in enumerate(days)
        ]
        self.assertEqual([i is not None for i in ids], [True] * A_DAY + [False])
        self.assertEqual(followups.taken(self.engine, NIGHT)[1], 0, "the slice tells her none are left")
        self.assertIsNotNone(
            self.plan.book("ask_after_event", "planner_event", "pe_9", days[-1], manila(date(2026, 7, 1), 3)),
            "a new day, a new cap",
        )

    def test_the_cap_holds_on_follow_ups_due_on_a_day(self):
        day, nights = (
            date(2026, 7, 20),
            [manila(date(2026, 7, 1) + timedelta(i), 3) for i in range(A_DAY + 1)],
        )
        got = [
            self.plan.book("ask_after_event", "planner_event", f"pe_{i}", day, n)
            for i, n in enumerate(nights)
        ]
        self.assertEqual([g is not None for g in got], [True] * A_DAY + [False])
        self.assertEqual(
            followups.taken(self.engine, nights[-1])[2], (day,), "the slice tells her the day is full"
        )

    def test_the_cap_holds_on_follow_ups_run_in_a_day(self):
        """Three due after a week of skipped runs: one runs, the earliest due first, and the others wait for the
        next days, even if the run is started again the same day."""
        events = {
            "2026": [["JULY 2026"], ["SUN", "MON", "TUE", "WED", "THU", "FRI", "SAT"], ["", "", "", "1", "2", "3", "4"],
                     ["", "", "", "A", "B", "C", "D"], ["5", "6", "7", "8", "9", "10", "11"],
                     ["", "", "", "", "", "", ""]]
        }  # fmt: skip
        p = read_planner(events)
        entries = sorted(p.events, key=lambda e: e.day)[:3]
        for i, e in enumerate(entries):
            night = manila(date(2026, 6, 24 + i // A_DAY), 3)
            key = entry_key(e.tab, e.cell, e.title)
            self.assertIsNotNone(
                self.plan.book("ask_after_event", "planner_event", key, e.day + timedelta(1), night)
            )
        week_on = manila(date(2026, 7, 14), 7)
        self.assertEqual(followups.run_due(self.engine, week_on, p),
                         {"followups_run": 1, "followups_cancelled": 0, "followups_left": 2, "followups_unsure": 0})  # fmt: skip
        self.assertEqual(followups.run_due(self.engine, week_on + timedelta(hours=1), p)["followups_run"], 0)
        waiting = [r["about_id"] for r in self.rows(CheckinRow)]
        self.assertEqual(waiting, [entry_key(e.tab, e.cell, e.title) for e in entries[:1]])
        for n in (1, 2):
            self.assertEqual(
                followups.run_due(self.engine, week_on + timedelta(days=n), p)["followups_run"], 1
            )
        self.assertEqual(followups.run_due(self.engine, week_on + timedelta(days=3), p)["followups_run"], 0)
        self.assertEqual(len(self.rows(CheckinRow)), 3)

    def test_an_entry_crossed_out_renamed_or_gone_is_cancelled(self):
        self.look_ahead(TRIP_AFTER)
        on_its_day = manila(date(2026, 7, 7), 7)
        crossed = planner(crossed=((7, 3), (3, 5)))
        self.assertEqual(followups.run_due(self.engine, on_its_day, crossed)["followups_cancelled"], 1)
        self.assertEqual((self.rows(ScheduleRow)[0]["state"], self.rows(CheckinRow)), ("cancelled", []))
        self.assertEqual(the_slice(self.engine).coming[1].booked, (), "a cancelled one can be booked again")
        self.assertEqual(followups.taken(self.engine, NIGHT)[1], 0, "but not on the night it was booked")
        self.look_ahead(TRIP_AFTER, now=NIGHT + timedelta(days=1))
        renamed = planner(rename="Beach weekend")
        self.assertEqual(followups.run_due(self.engine, on_its_day, renamed)["followups_cancelled"], 1)
        self.assertEqual(self.rows(CheckinRow), [])

    def test_without_the_planner_nothing_runs(self):
        self.look_ahead(TRIP_AFTER)
        ran = followups.run_due(self.engine, manila(date(2026, 7, 7), 7), None)
        self.assertEqual(
            ran, {"followups_run": 0, "followups_cancelled": 0, "followups_left": 0, "followups_unsure": 1}
        )
        self.assertEqual((self.rows(ScheduleRow)[0]["state"], self.rows(CheckinRow)), ("booked", []))

    def test_a_question_already_waiting_is_not_asked_twice(self):
        key = entry_key("2026", "F4", "Beach trip")
        Checkins(self.engine).add("ask_after_event", "planner_event", key, NIGHT)
        self.look_ahead(TRIP_AFTER)
        self.assertEqual(
            followups.run_due(self.engine, manila(date(2026, 7, 7), 7), planner())["followups_run"], 1
        )
        self.assertEqual(len(self.rows(CheckinRow)), 1)
        self.assertEqual(self.rows(ScheduleRow)[0]["state"], "done")

    def test_booking_checks_her_answer_again(self):
        s = the_slice(self.engine)
        bad = judged((TRIP, date(2026, 7, 4), "after"))
        with self.assertRaises(NotAnAnswer):
            followups.book(self.engine, s, bad, NIGHT)
        self.assertEqual(self.rows(ScheduleRow), [])

    def test_a_follow_up_moves_only_from_booked(self):
        self.look_ahead(TRIP_AFTER)
        [due] = self.plan.due(manila(date(2026, 7, 7), 7))
        self.plan.done(due, NIGHT)
        for move in (lambda: self.plan.done(due, NIGHT), lambda: self.plan.cancel(due.id, NIGHT)):
            with self.assertRaises(ValueError):
                move()


class Questions(unittest.TestCase):
    def setUp(self):
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder)
        path = owner_db(folder)
        upgrade_owner(path)
        self.engine = open_db(path)
        self.addCleanup(self.engine.dispose)

    def test_a_waiting_question_is_added_once_none_included(self):
        c = Checkins(self.engine)
        self.assertIsNotNone(c.add("nudge", "none", None, NIGHT))
        self.assertIsNone(c.add("nudge", "none", None, NIGHT + timedelta(days=1)), "None is the same as None")
        self.assertIsNotNone(c.add("ask_after_event", "planner_event", "pe_1", NIGHT))
        self.assertIsNone(c.add("ask_after_event", "planner_event", "pe_1", NIGHT))
        self.assertIsNotNone(c.add("ask_before_event", "planner_event", "pe_1", NIGHT))
        self.assertEqual([w[1:] for w in c.waiting()], [("nudge", "none", None),
                         ("ask_after_event", "planner_event", "pe_1"), ("ask_before_event", "planner_event", "pe_1")])  # fmt: skip


class HerWords(unittest.TestCase):
    def test_each_question_quotes_the_entry_beside_her_words(self):
        trip = next(e for e in planner().events if e.title == "Beach trip")
        trip = type(trip)(**{**trip.__dict__, "last_day": date(2026, 7, 5)})
        before = fleur.follow_up(schedule.KINDS["before"], trip)
        after = fleur.follow_up(schedule.KINDS["after"], trip)
        self.assertEqual(before.text, "This is on Jul 3 to Jul 5. Have you paid for anything for it yet, such as a "
                                      "deposit or a gift? I only see what reaches your email.")  # fmt: skip
        self.assertEqual(after.text, "This was on Jul 3 to Jul 5. What did it cost you, cash included? I only see what "
                                     "reaches your email.")  # fmt: skip
        self.assertEqual((before.quote, after.quote), ("Beach trip", "Beach trip"))
        with self.assertRaises(ValueError):
            fleur.follow_up("nudge", trip)


if __name__ == "__main__":
    unittest.main()
