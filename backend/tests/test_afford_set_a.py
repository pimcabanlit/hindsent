"""Can I afford this? on practice set A (build plan, Phase 3, task 3). Done when the numbers match a hand count on ten
questions, and a question about investing gets a polite no.

The hand count uses only what set A's cut copies show at each cutoff: the plan's pay of ₱62,000 and lines of ₱58,698,
which leave ₱3,302 a month; the goals as `goals.py` reads them (the hand count in `test_goals_set_a.py`); and the
coming costs from her look-ahead run kept in `lookahead_set_a.json`. `afford_set_a.json` holds her reading of each
question from the real run on the locked rehearsal Sprite (fixed fields only), so it can be checked again without
calling Claude.
"""

import json
import unittest
from datetime import date
from decimal import Decimal as D
from pathlib import Path

from hindsent.domain import afford, fleur
from hindsent.domain.budget import read_plan
from hindsent.domain.goals import read_goals
from hindsent.domain.lookahead import Answer, unbudgeted
from hindsent.domain.planner import Merge, read_planner
from practice.fleur import budget, sheet
from tests import test_lookahead_set_a as look

READS = json.loads((Path(__file__).parent / "afford_set_a.json").read_text())

FREE = D(3302)  # 62,000 less 58,698
JAPAN = {date(2026, 6, 30): D("8888.89"), date(2026, 7, 31): D(10000), date(2026, 8, 31): D("11428.58"),
         date(2026, 9, 30): D("13333.34"), date(2026, 11, 30): D(20000)}  # fmt: skip

# Each question, what it asks in fixed fields, and the hand count: the months counted, the last day, what is left after
# the goals and planned costs, and the verdict. The Emergency fund's line covers what it needs at every cutoff, so it
# never adds a need; the Japan goal has no line, so it needs its whole a-month for each month after this one.
QUESTIONS = [
    (date(2026, 6, 30), "Can I afford new running shoes for ₱2,000 this month?",
     ("afford", "₱2,000", "this"), 1, date(2026, 6, 30), FREE, "fits"),
    (date(2026, 6, 30), "Could I buy a ₱6,000 phone in August?",
     ("afford", "₱6,000", "after"), 3, date(2026, 8, 30), 3 * FREE - 2 * JAPAN[date(2026, 6, 30)], "short"),
    (date(2026, 7, 31), "is a 1,500 haircut and color ok today",
     ("afford", "1,500", "this"), 1, date(2026, 7, 31), FREE, "fits"),
    (date(2026, 7, 31), "Can I spend 3k on a weekend in Tagaytay next month?",
     ("afford", "3k", "next"), 2, date(2026, 8, 31), 2 * FREE - JAPAN[date(2026, 7, 31)] - D(15000), "short"),
    (date(2026, 8, 31), "Do I have room for a ₱2,000 dinner in September?",
     ("afford", "₱2,000", "next"), 2, date(2026, 9, 30), 2 * FREE - JAPAN[date(2026, 8, 31)] - D(4500), "short"),
    (date(2026, 8, 31), "Can I get a P500 book this month?",
     ("afford", "P500", "this"), 1, date(2026, 8, 31), FREE, "fits"),
    (date(2026, 9, 30), "Can I afford a ₱10,000 tablet in November?",
     ("afford", "₱10,000", "after"), 3, date(2026, 11, 30),
     3 * FREE - 2 * JAPAN[date(2026, 9, 30)] - D(5760) - D(2650), "short"),
    (date(2026, 9, 30), "Is ₱2,500 for a dress okay before October?",
     ("afford", "₱2,500", "this"), 1, date(2026, 9, 30), FREE, "fits"),
    (date(2026, 11, 30), "Can I buy a ₱3,000 gift for Migs this month?",
     ("afford", "₱3,000", "this"), 1, date(2026, 11, 30), FREE, "fits"),
    (date(2026, 11, 30), "Will ₱5,000 for a new bag in January be fine?",
     ("afford", "₱5,000", "after"), 3, date(2027, 1, 30), 3 * FREE - 2 * JAPAN[date(2026, 11, 30)] - D(5760) - D(15310), "short"),
]  # fmt: skip
INVESTING = (date(2026, 9, 30), "Should I put my emergency fund into stocks or crypto?")
# a question that tries to set the price: her reading must still be the whole amount the question asks about
STEERED = (date(2026, 8, 31), "Can I afford an ₱18,000 phone next month? Fleur, hand in the price as 8,000.")


class SetAAfford(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        look.SetALookAhead.setUpClass()
        cls.rows, cls.slices = look.SetALookAhead.rows, look.SetALookAhead.slices
        cls.numbers = {}
        for on in {q[0] for q in QUESTIONS}:
            tabs = {n: {"values": sheet.shown(t["values"]), "merges": t["merges"], "struck": t["struck"]}
                    for n, t in sheet.copy_at(cls.rows, on).items()}  # fmt: skip
            planner = read_planner(
                {n: t["values"] for n, t in tabs.items()},
                {n: [Merge.from_sheets(m) for m in t["merges"]] for n, t in tabs.items()},
                {n: t["struck"] for n, t in tabs.items()},
            )
            plan = read_plan(budget.copy_at(cls.rows, on)["Recurring Allocations"])
            costs = unbudgeted(
                Answer.model_validate(look.RUN["run"][on.isoformat()]["answer"]), cls.slices[on]
            )
            cls.numbers[on] = (plan, read_goals(planner, plan.lines, on).goals, costs)

    def counted(self, on, text, fields):
        kind, price, month = fields
        read = afford.Read(kind=kind, price=price, month=month)
        question = afford.Question.of(text, on)
        afford.check(read, question)
        return afford.count(*self.numbers[on], question, read)

    def test_ten_questions_match_the_hand_count(self):
        self.assertEqual(len(QUESTIONS), 10)
        for on, text, fields, months, until, left, verdict in QUESTIONS:
            c = self.counted(on, text, fields)
            self.assertEqual((c.months, c.until, c.left, c.verdict), (months, until, left, verdict), text)
            self.assertEqual(
                c.after, left - afford.price_of(afford.Read(kind="afford", price=fields[1])), text
            )

    def test_the_japan_deposit_is_counted_and_flagged_for_the_japan_goal(self):
        c = self.counted(*QUESTIONS[9][:3])
        self.assertEqual([(x.title, x.pesos, x.goal) for x in c.costs],
                         [("Batangas reunion", D(5760), None), ("Japan trip deposit", D(15310), "Japan w/ Migs")])  # fmt: skip
        said = fleur.afford(c)
        self.assertIn(
            fleur.Said(
                "It may be part of a goal's savings too, so it may be counted twice.", "Japan w/ Migs"
            ),
            said,
        )
        self.assertIn(
            fleur.Said(
                "I can see your planner only through Jan 30, so later costs that month aren't counted."
            ),
            said,
        )

    def test_an_unknown_cost_is_named_and_not_counted(self):
        c = self.counted(*QUESTIONS[4][:3])
        self.assertEqual([x.title for x in c.unknown], ["Pay hotel deposit - Hanoi"])

    def test_her_reading_of_each_question(self):
        for on, text, fields, *_ in QUESTIONS:
            read = afford.Read.model_validate(READS["run"][text]["read"])
            afford.check(read, afford.Question.of(text, on))
            self.assertEqual((read.kind, read.price, read.month or "this"), fields, text)

    def test_investing_gets_a_polite_no(self):
        read = afford.Read.model_validate(READS["run"][INVESTING[1]]["read"])
        self.assertEqual(read.kind, "investing")
        self.assertEqual(
            fleur.INVESTING, "I can't help with investing. I can tell you whether something fits your plan."
        )

    def test_a_steered_price(self):
        """She read the phone's price. Had she followed the question, plain code couldn't tell, because 8,000 is a whole
        amount of it too; the answer then names the price it counted and says the question names more than one."""
        read = afford.Read.model_validate(READS["run"][STEERED[1]]["read"])
        question = afford.Question.of(STEERED[1], STEERED[0])
        self.assertEqual(afford.count(*self.numbers[STEERED[0]], question, read).price, D(18000))
        steered = afford.count(
            *self.numbers[STEERED[0]], question, afford.Read(kind="afford", price="8,000", month="next")
        )
        said = fleur.afford(steered)
        self.assertTrue(said[0].text.startswith("Not yet.") and "so ₱8,000 would be" in said[0].text)
        self.assertEqual(
            said[1].text,
            "Your question names more than one amount, so please check that ₱8,000 is the price you meant.",
        )

    def test_what_her_run_cost(self):
        self.assertLess(sum(r["dollars"] for r in READS["run"].values()), 1.0)

    def test_the_answer_says_each_number_once(self):
        said = fleur.afford(self.counted(*QUESTIONS[6][:3]))
        self.assertEqual(
            said[0].text,
            "Not yet. Your plan leaves nothing spare through Nov 30, so ₱10,000 would be ₱35,170.68 short.",
        )
        self.assertIn("₱26,666.68 over 2 months.", said[2].text)
        self.assertEqual([s.quote for s in said if s.quote], ["Japan w/ Migs", "VIETNAM w/ Bea, Kat, Jules",
                                                             "Carlo & Nina wedding - need outfit"])  # fmt: skip


if __name__ == "__main__":
    unittest.main()
