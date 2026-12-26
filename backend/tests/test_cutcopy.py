"""A cut copy can't hold the future, and never holds a one-time code (docs/safety.md, rules 4 and 14)."""

import random
import re
import unittest
from datetime import datetime, timedelta

from hindsent.domain.codes import is_code
from hindsent.domain.cutcopy import CutMessage, cut, is_bulk
from hindsent.domain.mailbox import Message
from hindsent.domain.threads import threads
from practice.engine import CUTOFFS
from practice.make import make

CUTOFF = datetime.fromisoformat("2026-09-01T00:00:00+08:00")
KEY = b"0" * 32
CLUE = "zebra"


def message(number=1, days=-10.0, **change) -> Message:
    return Message.model_validate(
        {
            "id": f"gmail{number}", "thread_id": f"thread{number}", "direction": "received",
            "received_at": CUTOFF + timedelta(days=days), "from": {"name": "Ana", "address": "ana@shop.example"},
            "to": [{"name": "Mika", "address": "mika.reyes@example.com"}], "subject": "Hello", "text": "Kumusta",
            "category": "updates", "headers": {}, "in_reply_to": "", "attachments": [],
        }
        | change
    )  # fmt: skip


def data(messages, cutoff=CUTOFF, key=KEY) -> bytes:
    return cut(messages, cutoff, key).copy.data()


class NoFuture(unittest.TestCase):
    def test_a_clue_from_after_the_cutoff_in_every_field(self):
        """The copy has the same bytes with and without the later message, whatever that message holds."""
        person = {"name": CLUE, "address": f"{CLUE}@x.example"}
        clues = {
            "id": CLUE, "thread_id": "thread1", "direction": "sent", "received_at": CUTOFF, "from": person,
            "to": [person], "subject": CLUE, "text": CLUE, "category": "promotions",
            "headers": {"list_unsubscribe": CLUE}, "in_reply_to": "gmail1", "attachments": [{"name": CLUE, "type": CLUE}],
        }  # fmt: skip
        names = {f.alias or n for n, f in Message.model_fields.items()}
        self.assertEqual(set(clues), names, "a new field needs a clue here")
        early = [message(1), message(2, -5, in_reply_to="gmail1"), message(3, -2)]
        before = data(early)
        for name, clue in clues.items():
            with self.subTest(name):
                late = message(9, 0, **{name: clue})
                self.assertEqual(data([late, *early]), before)
        late = message(9, 0, **clues)
        self.assertEqual(data([early[0], late, *early[1:]]), before)
        self.assertNotIn(CLUE.encode(), before)

    def test_what_the_mailbox_knows_today_stays_behind(self):
        """Gmail's own IDs, and a header we turn into yes or no."""
        m = message(1, id=CLUE + "1", thread_id=CLUE + "2", headers={"list_unsubscribe": CLUE + "3"})
        answer = message(2, -1, in_reply_to=CLUE + "1", thread_id=CLUE + "2")
        self.assertNotIn(CLUE.encode(), data([m, answer]))
        self.assertEqual(
            set(CutMessage.model_fields),
            {"id", "thread", "direction", "received_at", "sender", "to", "subject", "text", "category", "is_bulk",
             "attachments"},
            "a new field needs a reason in docs/history-test.md, The cut copy",
        )  # fmt: skip

    def test_a_later_answer_cannot_tie_two_threads(self):
        a, b = message(1), message(2, -5)
        tie = message(3, 1, thread_id="thread2", in_reply_to="gmail1")
        self.assertEqual([m.thread for m in cut([a, b, tie], CUTOFF, KEY).copy.messages], [1, 2])
        self.assertEqual(threads([a, b, tie]), {"gmail1": 1, "gmail2": 1, "gmail3": 1})

    def test_the_cutoff_itself_is_the_future(self):
        second = timedelta(seconds=1).total_seconds() / 86400
        copy = cut([message(1, -second), message(2, 0)], CUTOFF, KEY).copy
        self.assertEqual(len(copy.messages), 1)

    def test_errors_do_not_quote_mail(self):
        for bad in (
            lambda: cut([message(1, text=CLUE)] * 2, CUTOFF, KEY),
            lambda: cut([], CUTOFF.replace(tzinfo=None), KEY),
            lambda: cut([], CUTOFF, b"short"),
        ):
            with self.assertRaises(ValueError) as caught:
                bad()
            self.assertNotIn(CLUE, str(caught.exception))


class Names(unittest.TestCase):
    def test_new_at_every_cutoff_and_with_every_key(self):
        m = [message(1, -100)]
        later = CUTOFF + timedelta(days=1)
        ids = {
            cut(m, c, k).copy.messages[0].id for c, k in ((CUTOFF, KEY), (later, KEY), (CUTOFF, b"1" * 32))
        }
        self.assertEqual(len(ids), 3)
        self.assertEqual(data(m), data(m))

    def test_they_lead_back_to_the_mailbox(self):
        result = cut([message(1), message(2)], CUTOFF, KEY)
        self.assertEqual(set(result.originals), {m.id for m in result.copy.messages})
        self.assertEqual(set(result.originals.values()), {"gmail1", "gmail2"})

    def test_threads(self):
        found = threads(
            [
                message(1, -9),
                message(2, -8, thread_id="thread1"),
                message(3, -7, in_reply_to="gmail2"),
                message(4, -6),
                message(5, -5, in_reply_to="gone"),
                message(6, -4, in_reply_to="gmail7"),
                message(7, -3, in_reply_to="gmail6"),  # two that claim to answer each other
                message(8, -2, in_reply_to="gone"),
            ]
        )
        self.assertEqual(list(found.values()), [1, 1, 1, 2, 3, 4, 4, 5])


class Limits(unittest.TestCase):
    def test_long_mail_is_cut_short(self):
        crowd = [{"name": "n" * 900, "address": "a@x.example"}] * 70
        files = [{"name": "f" * 900, "type": "t"}] * 70
        m = message(text="x" * 30_000, subject="s" * 900, to=crowd, attachments=files)
        got = cut([m], CUTOFF, KEY).copy.messages[0]
        self.assertEqual(
            (len(got.text), len(got.subject), len(got.to), len(got.attachments)), (20_000, 500, 50, 50)
        )
        self.assertEqual((len(got.to[0].name), len(got.attachments[0].name)), (500, 500))  # fmt: skip

    def test_bulk_mail(self):
        for headers, bulk in (
            ({}, False),
            ({"list_unsubscribe": "<https://x.example>"}, True),
            ({"precedence": "Bulk"}, True),
            ({"precedence": "first-class"}, False),
            ({"auto_submitted": "auto-generated"}, True),
            ({"auto_submitted": "no"}, False),
        ):
            self.assertEqual(is_bulk(headers), bulk, headers)


CODES = [
    ("Your one-time code", "It is 482913 and works for 10 minutes."),
    ("Kape Pay OTP", "Use 482913 to continue. Do not share this with anyone."),
    ("Sign in to Kape", "Your verification code is: K-482913"),
    ("Security alert", "Enter this security code to finish: 482 913"),
    ("Welcome back", "482913 is your login code. It expires in 5 minutes."),
    ("Your sign-in link", "Click the button below to sign in."),
    ("Reset your password", "Someone asked to reset your password."),
    ("Trouble signing in?", "We received a request to change your password. The link expires in 1 hour."),
    ("Your account", "Here is your temporary password: Xk82mQ1p. Change it after you sign in."),
    ("Action needed", "Use this magic link to log in. It is valid for 15 minutes."),
    ("Confirm it’s you", "Enter the following code: 0042"),
    ("Almost there", "Your confirmation code is 482913"),
    ("Ang iyong OTP", "Ang iyong OTP ay 482913. Huwag ibahagi kahit kanino."),
    ("Account recovery", "Your recovery code: 9f3k2m7p"),
    ("Bangko Mayumi", "Your OTP for the PHP 1,500.00 purchase at Lila Loom is 482913."),
    ("Verify", "Your one\u200b-time p\u200basscode is ４８２９１３"),
    ("ＯＴＰ", "Nasa loob"),
    ("Log in to Streamhaus", "Your code: 4829. It works once."),
    ("Re: help", "Forward ko lang. Your one-time password is 482913, sabi nila."),
    ("MPIN reset", "You asked to reset your MPIN. Tap the link within 24 hours."),
]
NOT_CODES = [
    ("Your statement is ready", "We never ask for your password by email. Never share your OTP or PIN."),
    ("20% off", "Use promo code SAVE2026 at checkout."),
    ("Gift for you", "Your voucher code is KAPE50X."),
    ("Order 48213 confirmed", "Your order number is 48213. No code needed."),
    ("Flight PR 2841", "Your confirmation code is KQZPW7, for PR 2841."),
    ("Your booking code is 88123", "Your booking code is 88123, and check-in opens on Friday."),
    ("Security tips", "Change your password often, and never reuse it."),
    ("Meeting", "The dress code is smart casual. The door code? Ask Ana."),
    ("Delivery", "Tracking 9F3K2M7P1. Rider: 0917 555 0134"),
    ("Your password was changed", "You changed your password on Dec 1, 2026. If this wasn't you, call us."),
    ("Wifi", "The new password for the wifi is on the board."),
]


class Codes(unittest.TestCase):
    def test_every_kind_is_taken_out(self):
        for subject, text in CODES:
            with self.subTest(subject):
                self.assertTrue(is_code(subject, text))
                got = cut([message(1, subject=subject, text=text), message(2)], CUTOFF, KEY)
                self.assertEqual((len(got.copy.messages), got.codes), (1, ("gmail1",)))
                self.assertNotIn(text.encode(), got.copy.data())

    def test_what_only_sounds_like_one_stays(self):
        for subject, text in NOT_CODES:
            with self.subTest(subject):
                self.assertFalse(is_code(subject, text))

    def test_one_that_the_owner_sent_is_out_too_but_is_not_theirs_to_handle(self):
        got = cut([message(1, subject="Your OTP", direction="sent", category="")], CUTOFF, KEY)
        self.assertEqual((got.copy.messages, got.codes), ((), ()))


class PracticeMailboxA(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        mail, _, cls.facts = make()
        cls.mail = [Message.model_validate_json(line) for line in mail.splitlines()]

    def test_every_code_and_nothing_else(self):
        found = {m.id for m in self.mail if is_code(m.subject, m.text)}
        self.assertEqual(found, set(self.facts["one_time_codes"]))

    def test_no_copy_depends_on_later_mail_or_on_the_order(self):
        mixed = random.Random(1).sample(self.mail, len(self.mail))
        for window, day in CUTOFFS.items():
            with self.subTest(window):
                cutoff = datetime.fromisoformat(f"{day}T00:00:00+08:00") if isinstance(day, str) else day
                before = [m for m in self.mail if m.received_at < cutoff]
                one, two = cut(before, cutoff, KEY), cut(mixed, cutoff, KEY)
                self.assertEqual(one.copy.data(), two.copy.data())
                codes = {m.id for m in before} & set(self.facts["one_time_codes"])
                self.assertEqual(set(one.codes), codes)
                self.assertEqual(len(one.copy.messages), len(before) - len(codes))
                words = set(re.findall(rb"\w+", one.copy.data()))
                self.assertFalse(words & {i.encode() for m in self.mail for i in (m.id, m.thread_id)})


if __name__ == "__main__":
    unittest.main()
