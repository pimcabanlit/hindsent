"""Receipts (hindsent/domain/receipts.py): what is held back before she reads, and how her reading is checked after."""

import json
import unittest
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

from hindsent.domain import receipts as R
from hindsent.domain.mailbox import Message, Person

LINES = ["Groceries", "Transport", "Eating out"]
AT = datetime(2026, 7, 7, 3, 0, tzinfo=UTC)  # 11:00 in Manila


def message(text, subject="Your receipt", sender="receipts@shop.example", name="Shop", at=AT, n=1):
    return Message(
        id=f"m{n}", thread_id=f"t{n}", direction="received", received_at=at,
        **{"from": Person(name=name, address=sender)}, to=(Person(name="Ana", address="ana@example.com"),),
        subject=subject, text=text, category="updates", headers={}, in_reply_to="", attachments=(),
    )  # fmt: skip


def one(text, **kw):
    screened = R.screen([message(text, **kw)])
    assert len(screened.receipts) == 1, screened
    return screened.receipts[0]


def read(**kw):
    return R.Read(
        **{"number": 1, "kind": "expense", "shop": "Shop", "amount": "353.00", "currency": "PHP", **kw}
    )


class Screen(unittest.TestCase):
    def test_codes_resets_and_full_numbers_never_go_to_her(self):
        held = R.screen(
            [
                message("Your one-time PIN is 936709 for a purchase of PHP 1,299.00.", n=1),
                message(
                    "Reset your password: https://shop.example/reset (the link in this email works once)",
                    "Reset your password",
                    n=2,
                ),
                message("Card number: 4000 1287 3679 8050\nValid thru: 07/31", n=3),
                message("Account number 0007 2444 3684", n=4),
                message("Total ₱353.00\nReference no. 972374153\nCard ending 8050", n=5),
            ]
        )
        self.assertEqual([(h.message_id, h.why) for h in held.held],
                         [("m1", "code"), ("m2", "code"), ("m3", "full_number"), ("m4", "full_number")])  # fmt: skip
        self.assertEqual([r.message_id for r in held.receipts], ["m5"])

    def test_a_full_number_written_any_usual_way_is_held(self):
        for n, written in enumerate(
            (
                "4111\u00a01111\u00a01111\u00a01111",
                "4111  1111  1111  1111",
                "4111\t1111\t1111\t1111",
                "4111\n1111\n1111\n1111",
                "4111.1111.1111.1111",
                "4111/1111/1111/1111",
                "4111\u20131111\u20131111\u20131111",
                "Card4111111111111111",
                "4111111111111111x",
                "４１１１ １１１１ １１１１ １１１１",
                "4111\u200b1111\u200b1111\u200b1111",
            ),
            1,
        ):
            with self.subTest(n):
                screened = R.screen([message(f"Paid PHP 353.00 with {written}.")])
                self.assertEqual([h.why for h in screened.held], ["full_number"])
        screened = R.screen([message("Paid PHP 353.00.", name="Account 0007 2444 3684")])
        self.assertEqual([h.why for h in screened.held], ["full_number"])

    def test_a_shorter_number_or_a_date_is_not_a_full_number(self):
        """An order number of 12 digits or more is held like a card number: they can't be told apart, and holding fails safe."""
        for text in (
            "Ref 12345678901, PHP 353.00",
            "On 2026-07-07 10:30, PHP 353.00",
        ):
            self.assertEqual(R.screen([message(text)]).held, (), text)

    def test_mail_the_owner_sent_is_never_a_receipt(self):
        sent = message("Paid you PHP 353.00 for lunch.", n=2).model_copy(update={"direction": "sent"})
        screened = R.screen([message("Total PHP 120.00"), sent])
        self.assertEqual([r.message_id for r in screened.receipts], ["m1"])

    def test_the_same_words_within_ten_days_are_a_receipt_sent_again(self):
        same = "Tugtog Premium\nOne month of music: ₱169.00"
        screened = R.screen(
            [
                message(same, n=1),
                message(same, at=AT + timedelta(days=6), n=2),  # sent again
                message(same, at=AT + timedelta(days=31), n=3),  # next month's charge, the same words
                message(same, sender="other@shop.example", at=AT + timedelta(days=1), n=4),  # another sender
            ]
        )
        self.assertEqual([r.message_id for r in screened.receipts], ["m1", "m4", "m3"])
        self.assertEqual(screened.repeats, ("m2",))

    def test_an_email_already_handled_is_a_repeat_on_the_next_run(self):
        first = R.screen([message("Total ₱353.00")]).receipts[0]
        again = R.screen(
            [message("Total ₱353.00", at=AT + timedelta(hours=1), n=2)], {first.words: first.day}
        )
        self.assertEqual((again.receipts, again.repeats), ((), ("m2",)))

    def test_a_long_email_keeps_its_start_and_its_end(self):
        text = (
            "Order TO-1 confirmed\n"
            + "You may also like: socks, now ₱100.00.\n" * 2000
            + "Order total: ₱899.00"
        )
        r = one(text)
        self.assertLessEqual(len(r.text), R.TEXT_MAX + 5)
        self.assertTrue(r.text.startswith("Order TO-1") and r.text.endswith("Order total: ₱899.00"))

    def test_a_cut_never_makes_a_smaller_number(self):
        tail = R.TEXT_MAX - R.HEAD
        for text in (
            "a" * (R.HEAD - 6) + " 1,234,567 b" + "c" * 5000,
            "c" * 5000 + "d 1,234,567 PHP" + "e" * (tail - 10),
        ):
            with self.subTest(len(text)):
                kept = R.cut(text)
                self.assertLessEqual(len(kept), R.TEXT_MAX + 5)
                self.assertNotRegex(
                    kept, r"(?<![\d,])\d{1,3},\d{3}(?!,)"
                )  # never "234,567" or "34,567" alone

    def test_the_day_is_the_day_it_came_in_manila(self):
        self.assertEqual(
            one("Total ₱353.00", at=datetime(2026, 7, 7, 17, 0, tzinfo=UTC)).day, date(2026, 7, 8)
        )

    def test_tasks_hold_twenty_numbered_from_one(self):
        screened = R.screen(message(f"Total ₱{n}.00", n=n) for n in range(1, 46))
        sizes = [[r.number for r in b] for b in R.batches(screened.receipts)]
        self.assertEqual([len(b) for b in sizes], [20, 20, 5])
        self.assertTrue(all(b == list(range(1, len(b) + 1)) for b in sizes))


class Written(unittest.TestCase):
    def test_amounts_as_shops_write_them(self):
        cases = [
            ("Total ₱1,560.00", "1560.00", "PHP"), ("Fare: P1,560.00", "1560", "PHP"),
            ("Amount: Php 999.00", "999", "PHP"), ("You sent PHP 18,000.00 to CORA", "18000", "PHP"),
            ("Payment received: US$1.99 (USD 1.99)", "1.99", "USD"), ("Hotel deposit 2.450.000 ₫", "2450000", "VND"),
            ("a purchase of VND 2,450,000 at STAYNEST", "2450000", "VND"), ("Tổng cộng 280.000 ₫", "280000", "VND"),
            ("Total 1.234,50 €", "1234.50", "EUR"), ("Net pay 62,000.00", "62000", "PHP"),
        ]  # fmt: skip
        for text, amount, currency in cases:
            self.assertTrue(R.written(Decimal(amount), currency, text), (text, amount, currency))

    def test_an_amount_not_written_or_in_another_currency_is_refused(self):
        cases = [
            ("Total ₱1,560.00", "1650", "PHP"), ("Total ₱1,560.00", "1560", "USD"),
            ("Payment received: US$1.99", "1.99", "PHP"), ("Distance 11 km\nTotal ₱353.00", "11", "PHP"),
            ("Net pay 62,000.00 USD", "62000", "PHP"), ("Order no. 2026\nTotal ₱353.00", "2026", "PHP"),
        ]  # fmt: skip
        for text, amount, currency in cases:
            self.assertFalse(R.written(Decimal(amount), currency, text), (text, amount, currency))


class Check(unittest.TestCase):
    receipt = None

    @classmethod
    def setUpClass(cls):
        cls.receipt = one(
            "Sundo Rides\nPickup Greenhills, 7:53 AM\nTotal ₱353.00\nPaid with PayDali", name="Sundo Rides"
        )

    def refused(self, r, why):
        with self.assertRaises(R.NotARead) as caught:
            R.check_one(r, self.receipt, LINES)
        self.assertIn(why, str(caught.exception))

    def test_a_reading_the_email_backs_stands(self):
        R.check_one(read(shop="Sundo Rides", what="Pickup Greenhills", line="Transport"), self.receipt, LINES)
        R.check_one(R.Read(number=1, kind="not_money"), self.receipt, LINES)

    def test_an_amount_the_email_doesnt_write_is_refused(self):
        self.refused(read(amount="20000"), "isn't written in the email")  # as a hidden note might ask
        self.refused(read(currency="USD"), "isn't written in the email")
        self.refused(read(amount="353.001"), "plain digits")
        self.refused(read(amount="₱353"), "plain digits")
        self.refused(read(amount="0"), "out of range")

    def test_she_can_copy_words_but_never_add_them(self):
        self.refused(read(shop="Sundo Rides (work trip)"), "shop has 2 word(s)")
        self.refused(read(what="Paid by the owner's employer"), "what has")
        self.refused(read(shop="=HYPERLINK(1)"), "formula")
        self.refused(read(shop=""), "needs the shop")

    def test_a_line_must_be_the_plans_exactly_and_only_for_an_expense(self):
        self.refused(read(line="transport"), "isn't one of the plan's")
        self.refused(read(line="Savings"), "isn't one of the plan's")
        self.refused(read(kind="refund", line="Transport"), "only an expense")
        self.refused(R.Read(number=1, kind="not_money", amount="353.00", currency="PHP"), "not_money takes")

    def test_a_hand_in_reads_each_receipt_once(self):
        two = R.screen([message("Total ₱353.00"), message("Total ₱120.00", n=2)]).receipts
        with self.assertRaises(R.NotARead):
            R.check(R.Readings(readings=[read()]), two, LINES)
        with self.assertRaises(R.NotARead):
            R.check(R.Readings(readings=[read(), read()]), two, LINES)
        R.check(R.Readings(readings=[read(), read(number=2, amount="120")]), two, LINES)


class Outcome(unittest.TestCase):
    def test_only_expenses_that_stand_are_logged(self):
        given = R.screen(
            [
                message("Total ₱353.00", n=1),
                message("We've refunded ₱899.00 to your card.", "Refund processed", n=2),
                message(
                    "Hotel deposit 2.450.000 ₫", "Payment confirmed", "bookings@stay.example", "StayNest", n=3
                ),
                message("Total ₱120.00", n=4),
                message("Total ₱75.00", n=5),
            ]
        ).receipts
        readings = R.Readings(
            readings=[
                read(what="Total", line="Transport"),
                R.Read(number=2, kind="refund", amount="899", currency="PHP"),
                read(number=3, shop="StayNest", what="Hotel deposit", amount="2450000", currency="VND"),
                read(number=4, amount="210"),  # not in the email: the owner is asked
            ]  # number 5 isn't read: asked too
        )
        out = R.outcome(readings, given, LINES)
        self.assertEqual(
            out.rows,
            (
                ("2026-07-07", "Shop", "Total", "353.00", "PHP", "353.00", "Transport", "m1"),
                ("2026-07-07", "StayNest", "Hotel deposit", "2450000.00", "VND", "", "", "m3"),
            ),
        )
        self.assertEqual((out.asked, out.not_spending), (("m4", "m5"), (("m2", "refund"),)))

    def test_a_receipt_read_twice_is_asked_about_not_logged(self):
        given = R.screen([message("Total ₱353.00")]).receipts
        out = R.outcome(R.Readings(readings=[read(), read(amount="353")]), given, LINES)
        self.assertEqual((out.rows, out.asked), ((), ("m1",)))


class Files(unittest.TestCase):
    def test_the_task_file_holds_the_screened_receipts_and_lines_only(self):
        given = R.screen(
            [message("Total ₱353.00", n=n) for n in (1, 2)] + [message("Your OTP is 123456", n=3)]
        )
        text = R.to_json(given.receipts, LINES, date(2026, 7, 7))
        self.assertNotIn("123456", text)
        self.assertEqual(R.from_json(text), (given.receipts, tuple(LINES), date(2026, 7, 7), ()))
        self.assertEqual(sorted(json.loads(R.opening(given.receipts, LINES, date(2026, 7, 7)))),
                         ["budget_lines", "receipts", "today"])  # fmt: skip
        self.assertNotIn("notes", json.loads(text))  # with no notes, the task is as it was before her memory
        with self.assertRaises(ValueError):
            R.to_json((), LINES, date(2026, 7, 7))

    def test_the_owners_notes_go_with_their_receipt(self):
        given = R.screen([message(f"Total ₱35{n}.00", n=n) for n in (1, 2)]).receipts
        said = 'The owner puts payments to "Shop" on the line "Transport", not "Eating out".'
        notes = (R.Remembered(2, "n_1", said),)
        text = R.to_json(given, LINES, date(2026, 7, 7), notes)
        self.assertEqual(R.from_json(text)[3], notes)
        opening = json.loads(R.opening(given, LINES, date(2026, 7, 7), notes))
        self.assertEqual(opening["owner_notes"], [{"receipt": 2, "note": said}])
        for wrong in (
            (R.Remembered(3, "n_1", said),),  # no such receipt in the task
            tuple(R.Remembered(1, f"n_{i}", said) for i in range(R.NOTES_A_RECEIPT + 1)),
            (R.Remembered(1, "n_1", "x" * (R.NOTE_MAX + 1)),),
        ):
            with self.assertRaises(ValueError):
                R.to_json(given, LINES, date(2026, 7, 7), wrong)


if __name__ == "__main__":
    unittest.main()
