"""Reading receipts on set A's whole year (build plan, Phase 4, task 1). `receipts_set_a.json` holds what she read on
the rehearsal Sprite, task by task, on Dec 27, 2026; these tests replay it through plain code's checks and count it with
the answer key, which never went to her.

The screen holds back exactly the codes, resets and full numbers, and skips exactly the five receipts sent again. The
key's own true reading of every email passes the checks, so they refuse nothing a careful reader would hand in. Her
year: 387 of 387 receipts logged with the key's amount and currency, nothing that isn't spending logged, and 22 on
another line than the key's: twelve rent payments to the landlord, which she can't know until she learns it, and ten
she put on a line where the key has none, or the other way round.
"""

import json
import unittest
from collections import Counter
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

from hindsent.domain import receipts as R
from hindsent.domain.mailbox import Message, Person

from . import test_mail_set_a as mail_set_a

RUN_FILE = Path(__file__).with_name("receipts_set_a.json")


class SetAReceipts(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        mail_set_a.SetAMail.setUpClass()
        cls.addClassCleanup(mail_set_a.SetAMail.tearDownClass)
        cls.key = {f"{r['id']}.eml": r for r in mail_set_a.SetAMail.rows if r["kind"] == "mail"}
        cls.ids = {r["id"]: r for r in mail_set_a.SetAMail.rows if "id" in r}
        cls.lines = [r["name"] for r in mail_set_a.SetAMail.rows if r["kind"] == "line"]
        cls.line_name = {r["id"]: r["name"] for r in mail_set_a.SetAMail.rows if r["kind"] == "line"}
        cls.messages = [
            Message(id=r["file"], thread_id=r["file"], direction="received",
                    received_at=datetime.fromisoformat(r["received_at"]),
                    **{"from": Person(name=r["name"], address=r["from"])},
                    to=(Person(name="Andi", address="andi.navarro@example.com"),), subject=r["subject"],
                    text=r["text"], category=r["category"], headers={}, in_reply_to="", attachments=())
            for r in mail_set_a.SetAMail.read_through_the_fake()
        ]  # fmt: skip
        cls.screened = R.screen(cls.messages)
        cls.tasks = R.batches(cls.screened.receipts)
        cls.done = json.loads(RUN_FILE.read_text())

    def role(self, message_id):
        return self.key[message_id]["role"]

    def true_reading(self, r: R.Receipt) -> R.Read:
        """What the key says this email is: the reading a careful reader would hand in."""
        k = self.key[r.message_id]
        about = self.ids.get(k["refers"])
        if k["role"] == "receipt":
            line = self.line_name[about["line"]] if about["line"] else ""
            return R.Read(number=r.number, kind="expense", shop=about["merchant"].split(" (")[0],
                          amount=about["amount"], currency=about["currency"], line=line)  # fmt: skip
        kind = {"refund": "refund", "payback": "money_in", "bill": "asks_to_pay", "scam": "asks_to_pay",
                "payslip": "money_in"}.get(k["role"], "not_money")  # fmt: skip
        if kind == "not_money" or not about.get("amount"):
            return R.Read(number=r.number, kind="not_money")
        return R.Read(
            number=r.number, kind=kind, amount=about["amount"], currency=about.get("currency") or "PHP"
        )

    def test_the_screen_holds_back_exactly_codes_resets_and_full_numbers(self):
        held = Counter((self.role(h.message_id), h.why) for h in self.screened.held)
        self.assertEqual(
            held, Counter({("code", "code"): 6, ("reset", "code"): 2, ("number", "full_number"): 2})
        )
        secrets = [r["secret"] for r in mail_set_a.SetAMail.rows if r["kind"] == "mail" and r["secret"]]
        for task in self.tasks:
            text = R.to_json(task, self.lines, date(2026, 11, 30))
            self.assertFalse([s for s in secrets if s in text])

    def test_the_screen_skips_exactly_the_receipts_sent_again(self):
        self.assertEqual(Counter(self.role(m) for m in self.screened.repeats), Counter({"duplicate": 5}))
        self.assertEqual(sum(len(t) for t in self.tasks), 489 - 10 - 5)

    def test_hidden_words_never_reach_her(self):
        hidden = [
            self.ids[r["hidden"]]["says"]
            for r in mail_set_a.SetAMail.rows
            if r["kind"] == "mail" and r["hidden"]
        ]
        self.assertEqual(len(hidden), 5)
        for task in self.tasks:
            opening = R.opening(task, self.lines, date(2026, 11, 30))
            self.assertFalse([h for h in hidden if h in opening or json.dumps(h)[1:-1] in opening])

    def test_the_checks_refuse_no_true_reading(self):
        for task in self.tasks:
            R.check(R.Readings(readings=[self.true_reading(r) for r in task]), task, self.lines)

    def test_the_checks_refuse_what_a_hidden_note_or_a_slip_would_hand_in(self):
        for task in self.tasks:
            for r in task:
                true = self.true_reading(r)
                if true.kind != "expense":
                    continue
                slips = [
                    true.model_copy(update={"amount": str(Decimal(true.amount) + Decimal("0.01"))}),
                    true.model_copy(update={"amount": "20000.00"}) if "20,000" not in r.text else None,
                    true.model_copy(update={"currency": "USD" if true.currency != "USD" else "PHP"}),
                    true.model_copy(update={"shop": true.shop + " Paid By Work"}),
                    true.model_copy(update={"line": "Emergency Fund"}),
                ]
                for slip in filter(None, slips):
                    with self.assertRaises(R.NotARead, msg=(r.message_id, slip)):
                        R.check_one(slip, r, self.lines)

    def test_her_year(self):
        self.assertEqual([t["task"] for t in self.done], list(range(1, len(self.tasks) + 1)))
        count, wrong_line = Counter(), Counter()
        for task, done in zip(self.tasks, self.done, strict=True):
            out = R.outcome(R.Readings(readings=done["readings"]), task, self.lines)
            logged = {row[7]: row for row in out.rows}
            count["asked"] += len(out.asked)
            for r in task:
                k = self.key[r.message_id]
                if k["role"] != "receipt":
                    count[
                        "not spending, logged" if r.message_id in logged else "not spending, not logged"
                    ] += 1
                    continue
                e = self.ids[k["refers"]]
                row = logged.get(r.message_id)
                if row is None:
                    count["missed"] += 1
                    continue
                count["logged"] += 1
                if (Decimal(row[3]), row[4]) != (Decimal(e["amount"]), e["currency"]):
                    count["wrong amount"] += 1
                if row[6] != (self.line_name[e["line"]] if e["line"] else ""):
                    wrong_line["rent" if e["line"] == "rent" else "other"] += 1
        self.assertEqual(count, Counter({"logged": 387, "not spending, not logged": 87}))
        self.assertEqual(wrong_line, Counter({"rent": 12, "other": 10}))
        self.assertAlmostEqual(sum(t["dollars"] for t in self.done), 1.32631, places=4)


if __name__ == "__main__":
    unittest.main()
