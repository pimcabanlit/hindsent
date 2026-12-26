"""Reference numbers and dates, and agreement with the independent checker on a whole mailbox."""

import time
import unittest
from datetime import date

from hindsent.domain.mailbox import Message
from hindsent.domain.numbers import mentions_date_from, reference_numbers, whole_words
from practice.check import labelled, words
from practice.make import make


class Numbers(unittest.TestCase):
    def test_what_counts(self):
        for text, number in (
            ("Order no. 48213 is on its way", "48213"),
            ("Invoice: INV-2026-0042", "INV20260042"),
            ("Tracking number 9F3K 2M7P 11", "9F3K2M7P11"),
            ("Your booking is KQZPWM.", "KQZPWM"),
            ("PNR KQZPWM", "KQZPWM"),
            ("Booking ref P3NALS", "P3NALS"),  # not three pesos
            ("Ticket 12345 at 10:30", "12345"),
        ):
            self.assertIn(number, reference_numbers("", text), text)
            self.assertIn(number, whole_words("", f"About {number}, thank you"))
        self.assertEqual(reference_numbers("Order 48213", "Thank you"), {"48213"})

    def test_what_does_not(self):
        for text in (
            "Order 4821",  # too short
            "Order A" + "1" * 24,  # too long
            "Order abc123",  # small letters
            "Order KQZPWM",  # six letters count only for airlines
            "Order today, and call us at 0917 555 0134",
            "Ref: +63 917 555 0134",
            "Ticket office: (02) 8123 4567",
            "Your order of PHP 15,000.00 or ₱15000 or 15000 pesos",
            "Booking for 1 September 2026",
            "Booking for Sep 1 2026",
            "Booking for 2026-09-01",
            "Booking 2026",
            "Claim it. Zip code 10001",
            "Order" + " word" * 9 + " 48213",  # too far away
            "48213 is my order",  # before the label
            "Recorder 48213",
        ):
            self.assertEqual(reference_numbers("", text), frozenset(), text)

    def test_the_same_number_written_another_way(self):
        given = reference_numbers("", "Order 1234-5678")
        self.assertEqual(given, {"12345678"})
        for later in ("about 1234 5678?", "about 12345678?", "about 1234-5678."):
            self.assertTrue(given & whole_words("", later), later)
        for later in ("912345678", "1234. 5678", "1234\n5678"):
            self.assertFalse(given & whole_words("", later), later)

    def test_a_wall_of_digits_takes_no_time(self):
        start = time.monotonic()
        whole_words("", "order " + "1 " * 200_000)
        reference_numbers("", "order " * 50_000 + "1-" * 50_000)
        self.assertLess(time.monotonic() - start, 10)

    def test_it_agrees_with_the_checker_on_mailbox_a(self):
        mail = [Message.model_validate_json(line) for line in make()[0].splitlines()]
        everything = set()
        for m in mail:
            found = reference_numbers(m.subject, m.text)
            self.assertEqual(found, labelled(f"{m.subject}\n{m.text}"), m.id)
            everything |= found
        self.assertGreater(len(everything), 500)
        for m in mail:
            theirs = words(f"{m.subject}\n{m.text}") & everything
            self.assertEqual(whole_words(m.subject, m.text) & everything, theirs, m.id)


class Dates(unittest.TestCase):
    CUTOFF, RECEIVED = date(2026, 9, 1), date(2026, 8, 20)

    def later(self, text, received=RECEIVED):
        return mentions_date_from(self.CUTOFF, "", text, received)

    def test_still_ahead(self):
        for text in (
            "1 September 2026", "September 1, 2026", "Sept. 5", "sep 5", "on the 5th of October", "2026-09-01",
            "10/01/2026", "31/12/2026", "02/11/2026",  # 11 February or 2 November: it may be ahead
            "September 2026", "Dec 2026", "See you January 5",
        ):  # fmt: skip
            self.assertTrue(self.later(text), text)

    def test_not_ahead(self):
        for text in (
            "31 August 2026", "August 31", "July 5", "2026-08-31", "August 2026", "8/31/2026", "5 September 2025",
            "February 30, 2027", "You may order 5", "99/99/2027", "2027-13-45", "in 30 days", "",
        ):  # fmt: skip
            self.assertFalse(self.later(text), text)

    def test_a_day_without_a_year_belongs_to_the_mail(self):
        self.assertFalse(self.later("Sale until 5 September", date(2025, 9, 1)))
        self.assertFalse(self.later("See you January 5", date(2025, 12, 20)))
        self.assertFalse(self.later("Photos from 25 December", date(2026, 1, 3)))


if __name__ == "__main__":
    unittest.main()
