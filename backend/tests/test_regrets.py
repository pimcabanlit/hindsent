"""Counting regrets, the two plain rules and the verdict (docs/history-test.md; docs/safety.md, rule 14)."""

import json
import re
import unittest
from datetime import datetime, timedelta
from pathlib import Path

from hindsent.domain.baselines import SIMPLE_RULE, look_back, simple_rule
from hindsent.domain.cutcopy import cut
from hindsent.domain.mailbox import Message
from hindsent.domain.periods import FINAL, LEARNING, PERIODS, PRESENT
from hindsent.domain.regrets import (
    CannotCount,
    Count,
    Limits,
    _separate,
    count,
    is_automatic,
    signs_after,
    verdict,
)
from hindsent.domain.rules import Mail, Outcome, parse
from practice.make import make
from practice.results import results

from .test_cutcopy import CUTOFF, KEY, message

END = CUTOFF + timedelta(days=90)
MIKA = {"name": "Mika", "address": "mika.reyes@example.com"}
BULK = {"list_unsubscribe": "<https://shop.example/u>"}
ORDER = "Your order no. 48213 is confirmed"


def shop(number, days, **more):
    return message(number, days, category="promotions", headers=BULK, **more)


def owner(number, days, **more):
    return message(number, days, direction="sent", category="", **{"from": MIKA}, **more)


class Case(unittest.TestCase):
    def counted(self, *messages, clear=None, end=END, copied_at=END):
        """Clears every candidate, or only those numbered in `clear`, and counts."""
        self.cut = cut(messages, CUTOFF, KEY)
        inbox = Mail(self.cut.copy)
        every = frozenset(f.message.id for f in inbox.candidates)
        signs = signs_after(messages, self.cut, every, end, copied_at)
        cleared = {i: "r" for i in every if clear is None or int(self.cut.originals[i][5:]) in clear}
        return count(Outcome(len(every), cleared), self.cut, signs)

    def signs(self, *messages):
        n = self.counted(*messages)
        return {int(r.original[5:]): (r.sign, int(r.proof[5:])) for r in (*n.strong, *n.weak)}


class Signs(Case):
    def test_the_owner_replied(self):
        self.assertEqual(self.signs(message(1), owner(2, 5, thread_id="thread1")), {1: ("owner_replied", 2)})
        # A reply that Gmail didn't join still points at what it answers
        self.assertEqual(self.signs(message(1), owner(2, 5, in_reply_to="gmail1")), {1: ("owner_replied", 2)})

    def test_not_a_reply(self):
        for why, later in {
            "another thread": owner(2, 5),
            "someone else in the thread": message(2, 5, thread_id="thread1"),
            "before the cutoff": owner(2, -5, thread_id="thread1"),
            "day 91": owner(2, 90, thread_id="thread1"),
        }.items():
            self.assertEqual(self.signs(message(1), later), {}, why)

    def test_the_edges_of_the_window(self):
        for days in (0, 89.99999):
            self.assertEqual(len(self.signs(message(1, text=ORDER), message(2, days, text="48213"))), 1, days)
            self.assertEqual(len(self.signs(message(1), owner(2, days, thread_id="thread1"))), 1, days)
        n = self.counted(message(1), owner(2, 0, thread_id="thread1"))
        self.assertEqual(n.strong[0].days_later, 0)
        n = self.counted(message(1), owner(2, 5.5, thread_id="thread1"))
        self.assertEqual(n.strong[0].days_later, 5)

    def test_the_number_came_back(self):
        old = message(1, text=ORDER)
        for later, sign in (
            (message(2, 5, text="Where is 48213?"), "number_used_by_person"),
            (owner(2, 5, subject="About 48-213"), "number_used_by_person"),
            (shop(2, 5, text="48213 has shipped"), "number_used_by_machine"),
            (message(2, 5, text="48213", **{"from": {"name": "", "address": "No-Reply@x.example"}}),
             "number_used_by_machine"),
        ):  # fmt: skip
            self.assertEqual(self.signs(old, later), {1: (sign, 2)})
        for later in ("482130", "Where is my order?", "48214", "PHP 48213"):
            self.assertEqual(self.signs(old, message(2, 5, text=later)), {}, later)

    def test_which_proof(self):
        """The owner's first reply, or else the first person with the number, or else the first machine."""
        old = message(1, text=ORDER)
        machine = shop(2, 1, text="48213")
        self.assertEqual(
            self.signs(old, shop(3, 2, text="48213"), machine), {1: ("number_used_by_machine", 2)}
        )
        person = message(4, 9, text="48213")
        self.assertEqual(self.signs(old, machine, message(5, 10, text="48213"), person),
                         {1: ("number_used_by_person", 4)})  # fmt: skip
        reply = owner(6, 50, thread_id="thread1")
        self.assertEqual(self.signs(old, machine, person, owner(7, 60, thread_id="thread1"), reply),
                         {1: ("owner_replied", 6)})  # fmt: skip

    def test_a_number_that_is_everywhere(self):
        """12 earlier messages still count, 13 don't. The thirteenth is counted as ignored."""
        for earlier, found in ((12, 1), (13, 0)):
            mail = [message(1, -99, text=ORDER)]
            mail += [shop(n, -n, text="Member 48213") for n in range(2, earlier + 1)]
            n = self.counted(*mail, message(50, 5, text="48213"), clear={1})
            self.assertEqual((len(n.strong), n.ignored_numbers), (found, 1 - found))

    def test_a_number_that_proved_something_is_not_ignored_too(self):
        mail = [message(1, -99, text=ORDER), *(shop(n, -n, text="Member 48213") for n in range(2, 13))]
        n = self.counted(
            *mail, message(50, 5, text="48213"), message(51, 6, text="48213"), message(52, 7, text="48213")
        )
        self.assertEqual((len(n.strong), n.ignored_numbers), (1, 0))

    def test_the_owner_is_a_person_whatever_the_address(self):
        robot = {"from": {"name": "", "address": "notifications@example.com"}}
        later = message(2, 5, direction="sent", category="", text="48213", **robot)
        self.assertEqual(self.signs(message(1, text=ORDER), later), {1: ("number_used_by_person", 2)})

    def test_robots(self):
        for address in ("noreply@a.example", "NO-REPLY+x@a.example", "donotreply@a.example", "do-not-reply@a.example",
                        "notifications@a.example", "mailer-daemon@a.example", "no_reply@a.example",
                        "do_not_reply@a.example", "orders-noreply@a.example", "ana.no.reply@a.example"):  # fmt: skip
            self.assertTrue(is_automatic(False, address), address)
        for address in (
            "ana@noreply.example",
            "notifier@a.example",
            "mailerson@a.example",
            "orders@a.example",
            "janoreply@a.example",
            "",
        ):
            self.assertFalse(is_automatic(False, address), address)
        self.assertTrue(is_automatic(True, "ana@a.example"))


class Counting(Case):
    def test_only_cleared_messages_are_regrets(self):
        mail = message(1, text=ORDER), message(2, -5, text=ORDER), message(3, 5, text="48213?")
        n = self.counted(*mail, clear={1})
        self.assertEqual([r.original for r in n.strong], ["gmail1"])  # even though 2 was kept
        self.assertEqual((n.candidates, n.cleared, n.candidates_strong, n.separate_needs), (2, 1, 2, 1))

    def test_separate_needs(self):
        """Two messages about one order are one need, and so is a third that shares a conversation with one."""
        other = "Your claim 99001-X"
        n = self.counted(
            message(1, text=ORDER), message(2, text=ORDER, thread_id="talk"), message(3, thread_id="talk"),
            message(4, text=other), message(5, 5, text="48213 and 99001X"), owner(6, 6, thread_id="talk"),
        )  # fmt: skip
        self.assertEqual((len(n.strong), n.separate_needs), (4, 2))

    def test_needs_joined_by_a_later_one(self):
        self.assertEqual(_separate([frozenset("ax"), frozenset("ab"), frozenset("x"), frozenset("c")]), 2)

    def test_no_result_when_it_cannot_be_trusted(self):
        with self.assertRaises(CannotCount):
            self.counted(message(1), copied_at=END - timedelta(seconds=1))
        copy = cut([message(1)], CUTOFF, KEY)
        with self.assertRaises(CannotCount):
            signs_after([message(2)], copy, frozenset(copy.originals), END, END)

    def test_no_result_when_a_message_was_never_checked(self):
        mail = [message(1), message(2)]
        copy = cut(mail, CUTOFF, KEY)
        one, both = frozenset(list(copy.originals)[:1]), dict.fromkeys(copy.originals, "r")
        signs = signs_after(mail, copy, one, END, END)
        for outcome in (Outcome(2, both), Outcome(2, {}), Outcome(1, both)):
            with self.assertRaises(CannotCount):
                count(outcome, copy, signs)

    def test_a_later_message_can_join_two_conversations(self):
        """One of the two may then count without need. That is the strict side, and the docs say so."""
        tie = message(3, 5, thread_id="thread2", in_reply_to="gmail1")
        late = message(3, 95, thread_id="thread2", in_reply_to="gmail1")
        reply = owner(4, 6, thread_id="thread2")
        self.assertEqual(set(self.signs(message(1), message(2), tie, reply)), {1, 2})
        self.assertEqual(
            set(self.signs(message(1), message(2), late, reply)), {2}
        )  # after the window: not seen

    def test_twenty_messages_counted_by_hand(self):
        """Phase 3, task 4. Worked out on paper first: the notes on the right say what each message is."""
        news = {"from": {"name": "", "address": "news@news.example"}}
        fly = {"from": {"name": "", "address": "deals@fly.example"}}
        mail = [
            shop(1, -500),                                             # old promotion: simple
            shop(2, -400, text="Booking KQZPWM", **fly),               # old promotion: simple. Needed: 18
            shop(3, -366),                                             # old promotion: simple
            shop(4, -365),                                             # exactly 365 days: not older. look-back
            shop(5, -120),                                             # look-back
            shop(6, -91, text="Invoice 77001 for you"),                # look-back. Needed: 19, a machine
            shop(7, -90),                                              # day 90 is in the look-back: checked, kept
            shop(8, -20),                                              # checked: nothing came of it
            message(9, -200, category="updates", headers=BULK, **news),   # newsletter with a reply in the look-back
            message(10, -30, category="updates", headers=BULK, thread_id="news", **news),  # the one she answered
            owner(11, -29, thread_id="news"),                          # her answer
            message(12, -300, text="Order 55123", **{"from": {"name": "Bo", "address": "bo@x.example"}}),  # needed: 17
            message(13, -40, thread_id="lola", **{"from": {"name": "Lola", "address": "lola@x.example"}}),  # needed: 16
            message(14, -10, subject="Your one-time code is 123456"),  # a code: never a candidate
            shop(15, -300, **fly),                                     # its sender has nothing recent: left alone
            owner(16, 3, thread_id="lola"),
            message(17, 10, text="Where is 55123?", **{"from": {"name": "Bo", "address": "bo@x.example"}}),
            message(18, 20, text="KQZPWM is my booking", **{"from": {"name": "Cy", "address": "cy@x.example"}}),
            shop(19, 30, text="77001 is due"),
            owner(20, 90, thread_id="thread5"),                        # day 91: too late to count
        ]  # fmt: skip
        self.assertEqual(len(mail), 20)
        # Received before the cutoff: 1 to 15, without her own 11 and the code 14
        whole = self.counted(*mail)
        self.assertEqual((whole.candidates, whole.candidates_strong, whole.candidates_weak), (13, 3, 1))
        copy, inbox = self.cut, Mail(self.cut.copy)
        every = frozenset(f.message.id for f in inbox.candidates)
        signs = signs_after(mail, copy, every, END, END)
        for rule, cleared, strong, weak in (
            (simple_rule, {1, 2, 3}, {2}, set()),
            (look_back, {1, 3, 4, 5, 6}, set(), {6}),
        ):
            outcome = rule(inbox)
            n = count(outcome, copy, signs)
            self.assertEqual({int(copy.originals[i][5:]) for i in outcome.cleared}, cleared)
            self.assertEqual({int(r.original[5:]) for r in n.strong}, strong)
            self.assertEqual({int(r.original[5:]) for r in n.weak}, weak)


class Baselines(Case):
    def test_the_simple_rule_is_a_rule_like_any_other(self):
        inbox = Mail(cut([message(1)], CUTOFF, KEY).copy)
        self.assertEqual(parse(SIMPLE_RULE.data(), inbox), SIMPLE_RULE)

    def test_a_number_repeated_in_the_look_back_saves_the_sender(self):
        mail = [shop(1, -200), shop(2, -30, text=ORDER)]
        self.assertEqual(len(look_back(Mail(cut(mail, CUTOFF, KEY).copy)).cleared), 1)
        asks = message(3, -20, text="48213?", **{"from": {"name": "", "address": "b@x.example"}})
        self.assertEqual(look_back(Mail(cut([*mail, asks], CUTOFF, KEY).copy)).cleared, {})
        first_day = [shop(1, -200), shop(2, -90, text=ORDER), shop(4, -30), asks]
        self.assertEqual(look_back(Mail(cut(first_day, CUTOFF, KEY).copy)).cleared, {})

    def test_an_answer_to_the_owner_is_not_a_reply_from_her(self):
        mail = [shop(1, -200), owner(2, -40, thread_id="talk"), shop(3, -39, thread_id="talk")]
        self.assertEqual(len(look_back(Mail(cut(mail, CUTOFF, KEY).copy)).cleared), 1)


class Verdicts(unittest.TestCase):
    def verdict(self, cleared=50, strong=0, weak=0, needed=5, simple=100, **limits):
        def made(cleared, strong=0, weak=0, needed=0):
            return Count(900, cleared, (None,) * strong, (None,) * weak, 0, needed, 0, 0)

        return verdict(made(cleared, strong, weak, needed), made(simple), Limits(**limits))

    def test_all_three_are_needed(self):
        self.assertEqual(self.verdict(), "passed")
        self.assertEqual(self.verdict(weak=9), "passed")
        self.assertEqual(self.verdict(strong=1), "failed")
        self.assertEqual(self.verdict(cleared=49), "failed")
        self.assertEqual(self.verdict(needed=4), "not_enough_to_test")
        self.assertEqual(self.verdict(needed=4, strong=1), "failed")
        self.assertEqual(self.verdict(cleared=0, simple=0), "failed")  # doing nothing is no pass

    def test_the_owner_sets_the_limits(self):
        self.assertEqual(self.verdict(strong=1, strong_regrets=1), "passed")
        self.assertEqual(self.verdict(cleared=50, share_of_simple_rule=0.9), "failed")


class MailboxA(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.files = make()
        cls.mail = [Message.model_validate_json(line) for line in cls.files[0].splitlines()]
        cls.key = [json.loads(line) for line in cls.files[1].splitlines()]

    def test_the_periods(self):
        self.assertEqual([p.ends.date().isoformat() for p in PERIODS], ["2026-03-01", "2026-05-30", "2026-08-28", "2026-11-30"])  # fmt: skip
        self.assertTrue(all(p.ends <= FINAL.cutoff for p in LEARNING))
        self.assertLessEqual(FINAL.ends, PRESENT)
        self.assertEqual(FINAL.cutoff, datetime.fromisoformat("2026-09-01T00:00:00+08:00"))

    def test_every_sign_in_the_answer_key_and_no_other(self):
        for period in PERIODS:
            copy = cut(self.mail, period.cutoff, KEY)
            every = frozenset(f.message.id for f in Mail(copy.copy).candidates)
            signs = signs_after(self.mail, copy, every, period.ends, PRESENT)
            rows = [r for r in self.key if r["window"] == period.name]
            theirs = {r["message_id"]: (r["sign"], r["proved_by"]) for r in rows if r["sign"] != "none"}
            self.assertEqual({i: (n.sign, n.proof) for i, n in signs.needs.items()}, theirs, period.name)

            # Clear everything: each need the signs can show is counted, and the key names the ones they can't
            names = {original: i for i, original in copy.originals.items()}
            n = count(Outcome(len(every), dict.fromkeys(every, "all")), copy, signs)
            self.assertEqual({r.original for r in (*n.strong, *n.weak)}, set(theirs))
            self.assertEqual(
                n.separate_needs, len({r["need_id"] or r["proved_by"] for r in rows if r["sign"] != "none"})
            )
            self.assertTrue([r for r in rows if r["sign"] == "none" and not r["decoy"]])

            # Clear only junk: no regret at all
            junk = {
                i
                for original, i in names.items()
                if i in every and original not in {r["message_id"] for r in rows}
            }
            n = count(Outcome(len(every), dict.fromkeys(junk, "junk")), copy, signs)
            self.assertGreater(n.cleared, 2000)
            self.assertEqual((n.strong, n.weak, n.separate_needs), ((), (), 0))

    def test_the_results_table(self):
        """Every row of the table in docs/history-test.md. A change to the rules, the signs or the mailbox shows here."""
        plan = (Path(__file__).parents[2] / "docs" / "history-test.md").read_text()
        rows = re.findall(
            r"\| (Simple rule|90-day look-back) \| ([\d,]+) \| ([\d,]+) \| (\d+) \| (\d+) \| (\d+) \|", plan
        )
        written = [(name, *(int(n.replace(",", "")) for n in numbers)) for name, *numbers in rows]
        found = results(*self.files[:2])
        self.assertEqual([r[0] for r in found], [p.name for p in PERIODS for _ in range(2)])
        self.assertEqual([(*r[1:6], r[8]) for r in found], written)


if __name__ == "__main__":
    unittest.main()
