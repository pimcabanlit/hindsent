"""A cut copy can't hold the future, and never holds a one-time code (docs/safety.md, rules 4 and 14)."""

import random
import re
import unittest
from datetime import datetime, timedelta

from hindsent.domain.codes import is_code
from hindsent.domain.cutcopy import CutMessage, cut, is_bulk
from hindsent.domain.mailbox import Message
from hindsent.domain.threads import threads
from hindsent.infrastructure.mail_shape import read
from practice.engine import CUTOFFS
from practice.make import make

from .fake_gmail import FakeGmail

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

    def test_a_clue_in_what_gmail_sends(self):
        """The same, from Gmail's own answer. Labels, the preview line and the counts are as they are today."""

        def bytes_of(late_mail, *labels, **today):
            gmail = FakeGmail()
            for number, when in enumerate(("20 Aug", "30 Aug", *(["2 Sep"] if late_mail else [])), 1):
                gmail.add(
                    f"From: Ana <ana@x.example>\nTo: mika.reyes@example.com\nSubject: Letter {number}\n"
                    f"Message-ID: <{number}@x.example>\nIn-Reply-To: <{number - 1}@x.example>\n"
                    f"Date: {when} 2026 10:00:00 +0800\n\n{CLUE if number == 3 else 'Kumusta'}\n".encode(),
                    "INBOX", "CATEGORY_UPDATES", *labels,
                )  # fmt: skip
            found = read([gmail.full(i, True) | {"threadId": "t1"} | today for i in gmail.mail])
            self.assertEqual((len(found.messages), found.unreadable), (3 if late_mail else 2, ()))
            return data([m.message for m in found.messages])

        before = bytes_of(False)
        self.assertNotIn(CLUE.encode(), before)
        self.assertEqual(bytes_of(True), before)
        self.assertEqual(bytes_of(True, "STARRED", "IMPORTANT", "UNREAD", f"Label_{CLUE}"), before)
        now = {
            name: CLUE
            for name in ("preview", "snippet", "historyId", "sizeEstimate", "display_url", "messageText")
        }
        self.assertEqual(bytes_of(True, **now), before)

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
    ("482913 is your Facebook confirmation code", "Hi Mika, use it to confirm your account."),
    ("482913 is your Instagram code", ""),
    ("Your code", "482913"),
    ("Confirm your email address", "Enter 482913 to confirm your email."),
    ("Confirm your email", "Enter this confirmation code in the app: 482913"),
    ("Your Kape Pay confirmation code", "Please enter it in the app to finish signing up.\n\n482913"),
    ("Verify your email", "Please enter the code below to verify your email address.\n\n482913"),
    ("Verify your email", "Use the code below.\n\n482913"),
    (
        "Your single-use code",
        "We received your request for a single-use code to use with your account. Your single-use code is: 482913",
    ),
    (
        "Finish signing in",
        "Tap the button to continue. https://x.example/t/abc This link expires in 15 minutes.",
    ),
    ("Sign in to Slack", "Confirm your email address to sign in. https://x.example/t/abc"),
    (
        "Account access",
        "Follow the link to regain access to your account: https://x.example/abc. It expires in 1 hour.",
    ),
    ("Password help", "Click here to set your password: https://x.example/r/abc"),
    ("Resetting your password", "Follow https://x.example/r"),
    ("Create your password", "Follow https://x.example/r This link expires in 24 hours."),
    ("Set up your password", "Tap here https://x.example/r This link expires in 24 hours."),
    ("Kape Pay", "Code: 482913"),
    ("Kape Pay", "Enter code 482913 to log in."),
    ("Kape Pay", "Use code 482913 to sign in to your account. Valid for 5 minutes."),
    ("Kape Pay", "482913 is your code for Kape Pay."),
    ("Kape Pay", "482913 is your Kape Pay code. Don't share it."),
    ("Kape Pay", "Passcode: 482913"),
    ("Kape Pay", "PIN: 482913. Do not share."),
    ("Kape Pay", "Your PIN is 482913"),
    ("Kape Pay", "Your MPIN is 4829"),
    ("Kape Pay", "Your TAC is 482913"),
    ("Kape Pay", "Please use the following to verify your identity: 482913"),
    ("Kape Pay", "Here is the code you requested. 482913"),
    ("Kape Pay", "Your verification code is: 4 8 2 9 1 3"),
    ("Kape Pay", "Your verification code is below. Enter it in the app.\n\n482913"),
    ("Kape Pay", "Here's your verification code. It expires in 10 minutes.\n482913"),
    ("Kape Pay", "Please find your One-Time PIN below.\n482913"),
    ("Kape Pay", "We sent you a code! 482913"),
    ("Kape Pay", "Your 6-digit code is 482913"),
    ("Kape Pay", "Your 6-digit code: 482913"),
    ("Kape Pay", "Enter the 6-digit code 482913"),
    ("Kape Pay", "Your Kape Pay account code is 482913"),
    ("Kape Pay", "Your password reset code is 482913"),
    ("Kape Pay", "Click here to log in: https://x.example/t/abc. Valid for 10 minutes."),
    ("Kape Pay", "Do not share 482913, your OTP, with anyone."),
    ("Kape Pay", "Your OTP is 2026"),
    ("Kape Pay", "Ang iyong code ay 482913."),
    ("Kape Pay", "Ang code mo ay 482913. Huwag ibigay kahit kanino."),
    ("Kape Pay", "Ito ang iyong code: 482913"),
    ("Kape Pay", "Ilagay ang code na 482913 para mag-log in."),
    ("Kape Pay", "Gamitin ang code na ito: 482913"),
    ("Kape Pay", "I-enter ang 482913 para ma-verify ang account mo."),
    ("Kape Pay", "Ang iyong MPIN ay 4829"),
    ("Kape Pay", "Ang iyong PIN ay 482913"),
    ("Kape Pay", "482913 ang code mo sa Kape Pay. Valid lang ng 5 minuto."),
    ("Kape Pay", "Pang-isahang gamit na code: 482913"),
    ("Kape Pay", "Ang iyong pansamantalang password ay Xk82mQ1p"),
    ("Kape Pay", "Code mo: 482913"),
    ("Kape Pay", "Ito yung code mo: 482913, wag ishare ha"),
    ("Kape Pay", "I-click ang link para i-reset ang password mo. Mag-e-expire ito sa loob ng 24 oras."),
    ("Kape Pay", "Narito ang iyong verification code: 482913"),
    ("Kape Pay", "482913 ang iyong OTP"),
    (
        "Palitan ang iyong password",
        "Pindutin ang link para palitan ang password. Mag-e-expire ito sa loob ng 1 oras.",
    ),
    ("Nakalimutan ang password?", "Pindutin ang link: https://x.example/r"),
    ("Your login attempt", "To finish signing in, type 73914 on the sign-in page."),
    ("GCash", "73914 is your Authentication Code. Never share this."),
    ("New device", "Is this you? If yes, enter: 739145"),
    ("Verify it's you", "739145"),
    ("Welcome to Steamhaus", "Here's the code you need to log in to account mika: QK7PD"),
    ("Security code: 739145", ""),
    ("Account", "We noticed a new sign-in. Approve with 739145."),
    ("Kumpirmahin ang iyong account", "Ilagay ang 739145 sa app."),
    ("Reset request", "Use this link to pick a new password: https://x.example/z"),
    ("Email verification", "https://x.example/verify?token=abc"),
    ("Activate your account", "Click https://x.example/a to activate your account."),
    ("Your Uber code", "is 7391"),
    ("Bank", "Your one time passcode for online transfer is 739145 (valid for 3 mins)."),
    ("Bank", "Transaction PIN 739145"),
    ("Hello", "Your temporary PIN: 7391"),
    ("Transfer", "Please approve using OTP: 739 145"),
    ("Welcome", "Gumawa ng bagong password dito: https://x.example/z"),
    (
        "Action needed",
        "Someone is trying to sign in to your Google Account. If it's you, choose 48 on your phone or enter 551204.",
    ),
    ("Your PayMaya verification", "551204 - do not share this with anyone. Expires in 3 min"),
    ("Netflix: Your sign-in code", "Enter this code to sign in\n\n5512"),
    ("GrabPay", "G-551204 is your Google verification code."),
    ("Your Zoom code", "Your Zoom verification code\n551204\nIt will expire in 10 minutes."),
    (
        "Tap to log in",
        "Log in to Notion https://x.example/login?c=x\nIf you didn't try to login, you can ignore this email. Or paste this temporary login code: plum-ivory-salt-brew",
    ),
    ("Security alert: verify", "Your identification code is 551204"),
    ("Hello Mika", "Your Shopee account's OTP: 551204."),
    ("BPI", "Use 551204 as your One-Time PIN (OTP) for your bills payment of PHP 1,250.00."),
    ("Reset", "You told us you forgot your password. Reset it: https://x.example/z"),
    (
        "Your account",
        "Click below to sign in securely:\nhttps://x.example/t\nThis link can only be used once.",
    ),
    ("Welcome to Trello", "Verify your email address by clicking https://x.example/v"),
    ("Kailangan ng code", "Ang iyong code sa pag-login: 551204"),
    ("Account recovery", "Recovery code 551 204"),
    ("2-step", "551204 is your two-step login code"),
    ("Confirm change of email", "Your code is 551204."),
    ("Device approval", "Was this you? Approve the new device: https://x.example/a"),
    (
        "Password changed",
        "Your password was changed. If this wasn't you, reset your password here: https://x.example/r",
    ),
    ("UnionBank", "Your UnionBank OTP for login is 90817. Do not share."),
    ("Kape app", "Kape: 9081 is what you need to finish logging in."),
    ("Maya", "Never share your OTP. Your OTP is 908172."),
    ("Confirm it's you", "Enter the number below.\n\n908172"),
    ("Verification", "908172"),
    ("Fresh link", "Here's your link to sign in: https://x.example/q. It stops working after 15 minutes."),
    ("Reset your PIN", "https://x.example/p"),
    ("Kumusta", "Ito ang OTP mo: 908172, huwag ibigay sa iba."),
    ("Discord", "Your Discord backup codes: 9081-7263, 1123-5813"),
    ("Someone requested a password change", "If it was you, go to https://x.example/c"),
    ("Kape Pay", "Your authentication number is 908172"),
    ("Join code", "Your household invite. Use security code 908172"),
]
NOT_CODES = [
    ("Confirmation code 88123 for your hotel", "See you on Friday."),
    ("Reminder", "Never share your PIN with anyone. Our branch number is 48213."),
    ("Hi po", "48213"),
    ("Verify", "48213?"),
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
    (
        "Card used",
        "Your card ending in 4829 was used at Kape Kanto for PHP 1500. Never share your OTP or PIN with anyone.",
    ),
    (
        "Card used",
        "Your card ending 4829 paid PHP 1,500.00 on 5 September 2026. We will never ask for your PIN. Call (02) 8888 1234 for help.",
    ),
    ("Bill", "Your bill of PHP 2,400 is due on 15 September 2026. Reference 48213."),
    ("Dev weekly", "Our code review guide for 2026 is out. Read it in 10 minutes."),
    ("Sale", "Use code SUMMER at checkout until 5 September 2026. 50% off!"),
    ("Your booking is confirmed", "Confirmation code KQZPWM. Flight PR 2841 leaves at 1430."),
    ("Your hotel", "Your confirmation code is 88123. Check-in from 2 pm."),
    ("School", "The class code is 48213 for the art fair."),
    ("Lunch", "I left the PIN tumbler at your place, call me at 0917 555 0134"),
    ("Offer ends", "This offer expires in 24 hours. Shop now https://shop.example"),
    ("Files for you", "Ana shared a folder. This link expires in 7 days."),
    ("Security tips", "Change your password often. Read more: https://bank.example/tips"),
    ("Order 48213", "Thanks! Track it with order 48213."),
    ("Welcome", "Your account number is 48213. Visit a branch to set your PIN."),
    ("Policy", "Our new password policy starts in 2026."),
    ("Receipt 48213", "Total PHP 2,340.00. Thank you!"),
    ("Your delivery", "Rider will ask for the PIN of the building. Order 48213."),
    ("Newsletter", "This week: how to code in 30 minutes. 1200 readers joined."),
    ("Your statement", "Statement for account ending 4829 is ready. Log in to view: https://bank.example"),
    ("Meeting", "Zoom link: https://z.example/j/4821. Starts in 10 minutes."),
    ("Lola", "Anak, 2 pm tayo bukas. Dala ka ng pandesal."),
    ("Invoice 77001", "Please use invoice 77001 when you pay."),
    ("Gym", "Your membership number 48213 works at every branch."),
    ("Booking confirmed", "Room 4021 is ready. Reservation code is HX2210. Check in from 2 pm."),
    ("Team lunch", "Please confirm by Friday. We are at 2210 Mabini St."),
    ("Sign in sheet", "Please sign in at the desk when you arrive. Room 2210."),
    ("Your receipt", "Receipt 551204. Enter our raffle!"),
    ("Parking", "The gate opens at 0800. The guard knows you."),
    ("Kape club", "Enter to win 5000 beans! Use code BEAN at checkout."),
    ("Payslip", "Your payslip for August is ready. Log in to the portal to see it."),
    ("School trip", "Confirm your child's slot by 5 September 2026. Fee 1500 pesos."),
    (
        "Password manager review",
        "We tested 12 password managers. Read which one to choose: https://n.example",
    ),
    ("Your ticket", "Ticket 551204 was opened. We reply within 24 hours."),
    ("Webinar", "Join with meeting ID 55120412. Starts in 1 hour."),
    ("Policy renewed", "Policy number 55120412 is active. Sign in to see details."),
    ("Statement", "Your account ending 5512 has a new statement."),
    ("Your parcel", "Parcel 90817263 is out for delivery. It arrives by 6 pm."),
    ("Tuition", "Tuition of PHP 90,817 is due 5 October 2026. Student number 90817263."),
    ("Recital", "Dress code: smart casual. Doors open at 1730."),
    ("Statement ready", "For your security, we never email your balance. Log in at bank.example."),
    ("Reminder", "Your passport expires in 90 days. Reference 90817263."),
    ("Sale", "Valid for 24 hours: everything at PHP 499!"),
    ("Class", "The code we wrote in class 2B is on the drive."),
    ("Hotel", "PIN pad at the gate is broken, please knock. Room 9081."),
    ("Tita Baby", "Ang ganda ng code ng dress mo sa party! 1200 lang."),
]


class Codes(unittest.TestCase):
    def test_every_kind_is_taken_out(self):
        for subject, text in CODES:
            with self.subTest(subject):
                self.assertTrue(is_code(subject, text))
                got = cut([message(1, subject=subject, text=text), message(2)], CUTOFF, KEY)
                self.assertEqual((len(got.copy.messages), got.codes), (1, ("gmail1",)))
                self.assertNotIn((text or subject).encode(), got.copy.data())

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
