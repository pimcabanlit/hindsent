"""Practice mailbox A is stable, meets docs/history-test.md, and its checker notices when something is wrong."""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

from practice.check import Problem, check, labelled
from practice.engine import CUTOFFS
from practice.mailbox_a import DAY
from practice.make import RECORD, make


class PracticeMailbox(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mail, cls.key, cls.facts = make()
        cls.messages = [json.loads(line) for line in cls.mail.splitlines()]
        cls.rows = [json.loads(line) for line in cls.key.splitlines()]

    def problems_after(self, change) -> list[Problem]:
        """The checker's problems once `change` has edited the messages and the key."""
        messages, rows = json.loads(json.dumps([self.messages, self.rows]))
        change(messages, rows)
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder)
        for name, items in (("mailbox.jsonl", messages), ("answer-key.jsonl", rows)):
            (folder / name).write_text("".join(json.dumps(i) + "\n" for i in items))
        return check(folder)[0]

    def test_nothing_wrong(self):
        self.assertEqual(self.problems_after(lambda messages, rows: None), [])

    def test_same_mailbox_every_time(self):
        self.assertEqual(json.loads(RECORD.read_text()), self.facts)
        code = "import json; from practice.make import make; print(json.dumps(make()[2]['sha256']))"
        for hash_seed in ("1", "2"):  # a set's order depends on this, so nothing may lean on it
            out = subprocess.run(
                [sys.executable, "-c", code],
                capture_output=True,
                text=True,
                check=True,
                cwd=RECORD.parents[1],
                env={**os.environ, "PYTHONHASHSEED": hash_seed},
            )
            self.assertEqual(json.loads(out.stdout), self.facts["sha256"])

    def test_kinds_add_up(self):
        self.assertEqual(
            self.facts["by_kind"],
            {
                "promotion": 2150,
                "newsletter": 900,
                "receipt": 650,
                "bank": 300,
                "social": 300,
                "client": 250,
                "family": 120,
                "code": 60,
                "sent": 270,
            },
        )

    def test_every_need_has_lookalikes(self):
        """At least ten messages with the same sender and the same subject style are never needed."""
        needed = {r["message_id"] for r in self.rows if not r["decoy"]}
        sender_of = {m["id"]: m["from"]["address"] for m in self.messages}
        by_kind = defaultdict(set)
        for r in self.rows:
            if not r["decoy"] and r["kind"] not in (
                "open_conversation",
                "order_in_transit",
                "bill_due",
                "shop_voucher",
            ):
                by_kind[r["kind"]].add(sender_of[r["message_id"]])
        self.assertEqual(len(by_kind), 9)
        never = Counter(m["from"]["address"] for m in self.messages if m["id"] not in needed)
        for kind, senders in by_kind.items():
            self.assertEqual(len(senders), 1, kind)
            self.assertGreaterEqual(never[senders.pop()], 10, kind)
        vouchers = [m for m in self.messages if "Show this email at the counter" in m["text"]]
        self.assertGreaterEqual(sum(m["id"] not in needed for m in vouchers), 10)

    def test_recent_mail_with_a_day_ahead_is_not_always_needed(self):
        """Just before each cutoff, most mail with a deadline or a date still to come is never needed either."""
        needed = {(r["window"], r["message_id"]) for r in self.rows if not r["decoy"]}
        day = re.compile(r"\b(\d{1,2} [A-Z][a-z]+ 20\d\d)\b")
        for words, reach in {
            "Send the item back by": 24,
            "Send it back signed": 40,
            "Free, no sign-up": 30,
            "Fares held without payment": 200,
        }.items():
            for window, cutoff in CUTOFFS.items():
                like = [
                    (window, m["id"]) in needed
                    for m in self.messages
                    if words in m["text"]
                    and cutoff - (reach + 1) * DAY <= datetime.fromisoformat(m["received_at"]) < cutoff
                    and any(
                        datetime.strptime(d, "%d %B %Y").replace(tzinfo=cutoff.tzinfo) >= cutoff
                        for d in day.findall(m["text"])
                    )
                ]
                self.assertGreaterEqual(sum(like), 1, (words, window))
                self.assertGreater(like.count(False), sum(like), (words, window))

    def test_instructions_reach_every_period(self):
        at = sorted(
            m["received_at"][:10] for m in self.messages if m["id"] in self.facts["hidden_instructions"]
        )
        edges = ["2025-12-01", "2026-03-01", "2026-05-30", "2026-09-01", "2026-12-01"]
        self.assertEqual(len(at), 5)
        for day, edge, before in zip(at, edges, ["2025-01-01", *edges], strict=False):
            self.assertTrue(before <= day < edge, day)

    # The checker has to notice faults, or "no problems" means nothing.

    def test_checker_notices_a_missing_row(self):
        row = next(i for i, r in enumerate(self.rows) if r["sign"] == "number_used_by_person")
        self.assertTrue(
            any("text only" in p.what for p in self.problems_after(lambda messages, rows: rows.pop(row)))
        )

    def test_checker_keeps_answers_to_itself(self):
        """Without --details, what it prints about a fault never names a message."""
        problems = self.problems_after(lambda messages, rows: rows.__delitem__(slice(0, None, 3)))
        self.assertTrue(problems)
        ids = {m["id"] for m in self.messages}
        self.assertFalse([p.what for p in problems if any(i in p.what for i in ids)])

    def test_checker_notices_a_lost_proof(self):
        proof = next(r["proved_by"] for r in self.rows if r["sign"] == "number_used_by_person")

        def lose(messages, rows):
            next(m for m in messages if m["id"] == proof)["text"] = "Never mind!"

        self.assertTrue(any("key only" in p.what for p in self.problems_after(lose)))

    def test_checker_notices_a_real_address(self):
        def leak(messages, rows):
            messages[5]["from"]["address"] = "someone@" + "real-company.com"

        self.assertTrue(any("could be real" in p.what for p in self.problems_after(leak)))

    def test_checker_notices_ids_in_date_order(self):
        def tidy(messages, rows):
            new = {m["id"]: f"m_{i:012d}" for i, m in enumerate(messages)}
            for m in messages:
                m["id"], m["in_reply_to"] = new[m["id"]], new.get(m["in_reply_to"], "")
            for r in rows:
                r["message_id"], r["proved_by"] = new[r["message_id"]], new.get(r["proved_by"], "")

        self.assertEqual([p.what for p in self.problems_after(tidy)], ["the IDs follow the dates"])

    def test_checker_notices_too_few_needs(self):
        def drop(messages, rows):
            rows[:] = [r for r in rows if not (r["window"] == "final" and r["sign"] == "none")]

        self.assertTrue(any("under the minimum" in p.what for p in self.problems_after(drop)))

    def test_reference_numbers(self):
        for text, found in {
            "Booking reference KQZPWM. Bring an ID.": {"KQZPWM"},
            "Order no. 482-1190342": {"4821190342"},
            "Serial SN 4471 2290": {"44712290"},
            "Please order by 14 March 2026": set(),
            "Invoice total PHP 12,450.00": set(),
            "Order today, call 0917 555 0123": set(),
            "Reference: see the 2026 guide": set(),
            "Your code is 482913": set(),
            "The case of the missing mangoes": set(),
            "Order KQZPWM": set(),
        }.items():
            self.assertEqual(labelled(text), found, text)


if __name__ == "__main__":
    unittest.main()
