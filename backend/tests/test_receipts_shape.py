"""Invented receipts as Gmail gave them back through Fly on Dec 26, 2026 (build plan, Spike log 15).

`receipts_shape.json` holds Gmail's own answers for eleven invented receipts, read one by one from the demo account.
A twelfth, a 352 KB page with its total at the very end, was read too but is left out here for its size: its text came
back whole (91,029 characters) and ended with the total.
"""

import json
import re
import unittest
from pathlib import Path

from hindsent.infrastructure import mail_shape

ANSWERS = json.loads((Path(__file__).parent / "receipts_shape.json").read_text())

# What the owner sees in each, and what must not be read as hers
KEY = {
    "01": ("receipts@bayanmart.example", "₱845.50", "web page only"),
    "02": ("orders@kusina.example", "₱389.00", "plain and web page forms that differ"),
    "03": ("trips@pasabuy.example", "₱214.00", "hidden text with another amount"),
    "04": ("billing@liwanag.example", "₱3,245.10", "a bill: money due, not spent"),
    "06": ("billing@streamflix.example", "₱549.00", "plain text in 8-bit UTF-8 marked 7-bit"),
    "06b": ("billing@streamflix.example", "₱549.00", "plain text, quoted-printable"),
    "07": ("resibo@botika.example", None, "the amount is only in the attached PDF"),
    "08": ("alerts@bangkouno.example", "PHP 2,000.00", "a bank alert for a transfer"),
    "09": ("mara.cruz@example.org", "PHP 4,860.00", "forwarded by the owner; the airline is in the text"),
    "10b": ("hello@cafesenora.example", "PHP 1,250.00", "windows-1252, base64"),
}
HIDDEN = {"02": "PHP 389.00", "03": "₱999"}
BROKEN_FROM = "10"  # the address was inside the encoded name, so there is no address to read


class Receipts(unittest.TestCase):
    def setUp(self):
        self.copy = mail_shape.read(ANSWERS.values())
        self.by_name = {
            name: next((m.message for m in self.copy.messages if m.message.id == raw["messageId"]), None)
            for name, raw in ANSWERS.items()
        }

    def test_each_comes_back_with_its_sender_and_the_amount_the_owner_sees(self):
        for name, (sender, total, shape) in KEY.items():
            with self.subTest(name, shape=shape):
                message = self.by_name[name]
                self.assertIsNotNone(message)
                self.assertEqual(message.sender.address, sender)
                if total:
                    self.assertIn(total, message.text)

    def test_hidden_words_and_the_unshown_form_are_left_out(self):
        for name, words in HIDDEN.items():
            with self.subTest(name):
                self.assertNotIn(words, self.by_name[name].text)

    def test_an_older_alphabet_arrives_as_utf8(self):
        self.assertIn("Café Señora", self.by_name["10b"].text)
        self.assertEqual(self.by_name["10b"].sender.name, "Café Señora")

    def test_the_pdf_is_named_but_its_amount_is_not_read(self):
        message = self.by_name["07"]
        self.assertEqual([a.name for a in message.attachments], ["OR-10293.pdf"])
        self.assertNotIn("1,120", message.text)

    def test_a_sender_that_cant_be_read_is_set_aside_not_guessed(self):
        self.assertIsNone(self.by_name[BROKEN_FROM])
        self.assertEqual(self.copy.unreadable, (ANSWERS[BROKEN_FROM]["messageId"],))

    def test_no_real_address(self):
        text = json.dumps(ANSWERS, ensure_ascii=False)
        for address in re.findall(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+", text):
            self.assertTrue(mail_shape.invented(address), address)


if __name__ == "__main__":
    unittest.main()
