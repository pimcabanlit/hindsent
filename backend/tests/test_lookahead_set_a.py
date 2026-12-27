"""The look-ahead on practice set A (build plan, Phase 3, task 2): what she is given at each cutoff, and plain code's
count of her answers. Done when she finds every planted unbudgeted event, and each suggestion names its sources. Then
her own follow-ups (Phase 4, task 4), booked in the same answer: what each asks in time to catch, and the same answers
booked and run through the schedule, day by day.

`lookahead_set_a.json` holds her answers from the real run on the locked rehearsal Sprite (numbers and line names only),
so the count can be made again without calling Claude.
"""

import json
import re
import shutil
import tempfile
import unittest
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

from sqlalchemy import text

from hindsent.domain.budget import read_plan
from hindsent.domain.lookahead import Answer, make_slice, unbudgeted
from hindsent.domain.planner import Merge, read_planner
from hindsent.domain.schedule import due_at
from hindsent.infrastructure.db.engine import open_db
from hindsent.infrastructure.db.owner.migrate import owner_db, upgrade_owner
from hindsent.infrastructure.db.owner.repository import Checkins, Schedule
from hindsent.services import followups
from hindsent.services.rehearsal import slice_to_json
from practice.fleur import budget, sheet
from practice.fleur.lookahead import follow_ups, past_from_receipts, planted, receipt_text, score
from practice.fleur.make import make

RUN = json.loads((Path(__file__).parent / "lookahead_set_a.json").read_text())
DAYS = [date(2026, 6, 30), date(2026, 7, 31), date(2026, 8, 31), date(2026, 9, 30), date(2026, 11, 30)]


class SetALookAhead(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        key, _, cls.mail = make()
        cls.rows = [json.loads(line) for line in key.decode().splitlines()]
        cls.slices = {on: cls.cut(on) for on in DAYS}

    @classmethod
    def cut(cls, on: date):
        return make_slice(
            cls.planner_on(on), cls.lines_on(on), past_from_receipts(cls.rows, cls.mail, on), on
        )

    @classmethod
    def lines_on(cls, on: date):
        return read_plan(budget.copy_at(cls.rows, on)["Recurring Allocations"]).lines

    @classmethod
    def planner_on(cls, on: date):
        tabs = {n: {"values": sheet.shown(t["values"]), "merges": t["merges"], "struck": t["struck"]}
                for n, t in sheet.copy_at(cls.rows, on).items()}  # fmt: skip
        return read_planner(
            {n: t["values"] for n, t in tabs.items()},
            {n: [Merge.from_sheets(m) for m in t["merges"]] for n, t in tabs.items()},
            {n: t["struck"] for n, t in tabs.items()},
        )

    def test_what_she_is_given_holds_no_answers(self):
        ids = {r["id"] for r in self.rows if r["kind"] in ("plan", "expense", "trap", "mail")}
        for on, s in self.slices.items():
            text = slice_to_json(s) + s.opening()
            self.assertEqual(set(re.findall(r"\w+", text)) & ids, set(), on)
            self.assertTrue(all(p.day <= on for p in s.past), on)

    def test_she_sees_no_receipt_from_after_the_cutoff(self):
        mails = {
            m["refers"]: m["at"][:10] for m in self.rows if m["kind"] == "mail" and m["role"] == "receipt"
        }
        for on, s in self.slices.items():
            self.assertTrue(all(mails[p.ref] <= on.isoformat() for p in s.past), on)

    def test_each_past_payment_is_only_what_its_receipt_shows(self):
        """Her receipts stand in for her log, so every field she gets is in the receipt's own words: the shop and what
        was bought as it says them (else the subject), and the amount in pesos as it shows it. Nothing from the key
        alone: no label the receipt doesn't use, and no conversion of a payment in another currency."""
        receipts = {m.refers: m for m in self.mail if m.role == "receipt" and not m.secret}
        for s in self.slices.values():
            for p in s.past:
                m = receipts[p.ref]
                text = receipt_text(m)
                self.assertIn(p.shop.lower(), text.lower(), p.ref)
                self.assertTrue(p.what == m.subject or p.what.lower() in text.lower(), p.ref)
                self.assertTrue(
                    any(f in text for f in (f"{p.pesos:,.2f}", f"{p.pesos:,.0f}", f"{p.pesos:.2f}")), p.ref
                )
        self.assertFalse(
            any(m.secret for m in self.mail if m.refers in {p.ref for p in self.slices[DAYS[-1]].past})
        )

    def test_every_planted_cost_is_in_her_slice(self):
        """Plain code's part: each planned cost with no line in the next two months is among the entries she judges."""
        for on, s in self.slices.items():
            listed = unbudgeted(Answer(entries=[{"n": c.n, "costs_money": True} for c in s.coming]), s)
            self.assertEqual(score(self.rows, on, listed).missed, [], on)

    def test_the_planted_costs(self):
        self.assertEqual({on.isoformat(): [p["id"] for p in planted(self.rows, on)] for on in DAYS}, {
            "2026-06-30": [], "2026-07-31": ["p21"], "2026-08-31": ["p25", "p20"], "2026-09-30": ["p20", "p29"],
            "2026-11-30": ["p33", "p34"],
        })  # fmt: skip
        later = DAYS[0] + timedelta(days=1)
        self.assertNotIn(
            "p19", [p["id"] for p in planted(self.rows, later)], "a planner entry with instructions"
        )

    def counted(self, run: str) -> dict:
        totals = {"planted": 0, "seen": 0, "missed": 0, "also_listed": 0}
        for on, s in self.slices.items():
            listed = unbudgeted(Answer.model_validate(RUN[run][on.isoformat()]["answer"]), s)
            for item in listed:
                self.assertIn(item.basis, ("past", "typed", "none"))
                if item.basis == "past":
                    self.assertEqual(item.suggested, sum((x.pesos for x in item.sources), Decimal(0)))
            for k, v in score(self.rows, on, listed).counts().items():
                totals[k] += v
        return totals

    def test_her_run(self):
        """She saw all seven, and also listed the Alon concert, which the key puts on Shopping."""
        self.assertEqual(self.counted("run"), {"planted": 7, "seen": 7, "missed": 0, "also_listed": 1})
        self.assertLess(sum(r["dollars"] for r in RUN["run"].values()), 1.0)

    def test_her_run_with_follow_ups(self):
        """With follow-ups in her instruction she still saw all seven. She also listed the Alon concert again, and Joy's
        baby's baptism, which the key puts on Gifts."""
        self.assertEqual(
            self.counted("with_follow_ups"), {"planted": 7, "seen": 7, "missed": 0, "also_listed": 2}
        )
        self.assertLess(sum(r["dollars"] for r in RUN["with_follow_ups"].values()), 1.0)

    def test_what_her_follow_ups_ask_in_time(self):
        """Six payments on entries she was given never reach email, all in cash. Her follow-ups ask after five of them
        were paid: the baptism's gift, and four days of the Vietnam trip. For the wedding she asks a week before, about
        the outfit, and the cash on the day comes after. 9 of her 13 follow-ups are about entries with nothing hidden
        from email."""
        totals, unseen, caught = {}, set(), set()
        for on, s in self.slices.items():
            asked = follow_ups(
                self.rows, on, s, Answer.model_validate(RUN["with_follow_ups"][on.isoformat()]["answer"])
            )
            for k, v in asked.counts().items():
                totals[k] = totals.get(k, 0) + v
            unseen |= set(asked.unseen)
            caught |= set(asked.caught)
        self.assertEqual(sorted(unseen), ["x0352", "x0432", "x0435", "x0439", "x0442", "x0480"])
        self.assertEqual(sorted(caught), ["x0352", "x0432", "x0435", "x0439", "x0442"])
        self.assertEqual(totals, {"booked": 13, "unseen": 10, "caught": 9, "too_soon": 1, "not_asked": 0,
                                  "nothing_unseen": 9})  # fmt: skip

    def test_her_follow_ups_booked_and_run_day_by_day(self):
        """Her answers at each cutoff, booked at 3:00 that day as the main Sprite books them, then the daily run at 7:00
        on every day to the end of January, with the planner as it stood that day. The Vietnam trip's question, booked
        at two cutoffs, is booked once. The Alon concert's, for Sep 12, is cancelled: Andi crossed the concert out on
        Sep 2. Each other question is asked once, on the day she chose."""
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder)
        upgrade_owner(owner_db(folder))
        engine = open_db(owner_db(folder))
        self.addCleanup(engine.dispose)
        booked = {"followups_booked": 0, "followups_refused": 0}
        chosen = {}
        for on, s in self.slices.items():
            answer = Answer.model_validate(RUN["with_follow_ups"][on.isoformat()]["answer"])
            for k, v in followups.book(engine, s, answer, due_at(on) + timedelta(hours=3)).items():
                booked[k] += v
            for j in answer.entries:
                if j.follow_up:
                    chosen.setdefault((s.coming[j.n - 1].key, j.follow_up.ask), j.follow_up.on)
        self.assertEqual(booked, {"followups_booked": 12, "followups_refused": 1})
        ran, day = {}, DAYS[0]
        while day <= date(2027, 1, 31):
            now = due_at(day) + timedelta(hours=7)
            if Schedule(engine).due(now):
                for k, v in followups.run_due(engine, now, self.planner_on(day)).items():
                    ran[k] = ran.get(k, 0) + v
            day += timedelta(days=1)
        self.assertEqual(
            ran, {"followups_run": 11, "followups_cancelled": 1, "followups_left": 0, "followups_unsure": 0}
        )
        with engine.connect() as db:
            asks = db.execute(text("SELECT about_id, kind, ask_at FROM checkins")).all()
        self.assertEqual(len(asks), 11)
        self.assertEqual(len({(a, k) for a, k, _ in asks}), 11, "no entry is asked the same question twice")
        kinds = {"ask_before_event": "before", "ask_after_event": "after"}
        self.assertEqual(
            {(a, kinds[k]): (due_at(chosen[(a, kinds[k])]) + timedelta(hours=7)) for a, k, _ in asks},
            {(a, kinds[k]): datetime.fromisoformat(str(t)).replace(tzinfo=UTC) for a, k, t in asks},
            "each on the day she chose, at the 7:00 run",
        )
        self.assertEqual(len(Checkins(engine).waiting()), 11)
        concert = next(c for c in self.slices[date(2026, 8, 31)].coming if c.title.startswith("Alon concert"))
        with engine.connect() as db:
            gone = db.execute(text("SELECT about_id FROM schedule WHERE state = 'cancelled'")).scalars().all()
        self.assertEqual(gone, [concert.key])


if __name__ == "__main__":
    unittest.main()
