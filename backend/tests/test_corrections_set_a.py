"""A planted correction on set A (build plan, Phase 5, task 2): the owner moves her first payment to the landlord, CORA
VENTURA, to Rent, in task 1 of her year. The next 11 payments to the landlord, one in each of 11 later tasks, should
then go to Rent. Counted with the answer key, which never went to her.

As built, the line is plain code's (`corrections.on_lines`): her task is sent as it would be with no note, so her first
reading of the year (`receipts_set_a.json`, made with no note) is what she hands in, and plain code moves each
payment to the landlord to Rent.

First, on Dec 27, the note went to her task. `corrections_set_a.json` holds what she read on forks of the rehearsal
Sprite with it: the 11 tasks, then task 6 twice more with the note and twice with none. The note put every rent payment
on Rent. In task 6 it also took the line off the two other bank transfers, to the owner's mother and to savings, in each
of three runs, while both runs with no note kept them. That is why the line moved to plain code.
"""

import hashlib
import json
import tempfile
import unittest
from collections import Counter
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

from hindsent.domain import corrections as C
from hindsent.domain import notes
from hindsent.domain import receipts as R
from hindsent.infrastructure.db.engine import open_db
from hindsent.infrastructure.db.owner.migrate import owner_db, upgrade_owner
from hindsent.infrastructure.db.owner.repository import Notes
from hindsent.services import corrections

from . import test_receipts_set_a as receipts_set_a

RUN_FILE = Path(__file__).with_name("corrections_set_a.json")
NOW = datetime(2026, 12, 27, 11, tzinfo=UTC)
ON = date(2026, 11, 30)
AFTER = (3, 5, 6, 8, 10, 12, 14, 16, 18, 20, 22)  # the tasks after task 1 that hold a payment to the landlord


class PlantedCorrection(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        receipts_set_a.SetAReceipts.setUpClass()
        cls.addClassCleanup(receipts_set_a.SetAReceipts.doClassCleanups)  # its mail folder, removed once
        cls.a = receipts_set_a.SetAReceipts
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        path = owner_db(Path(folder.name))
        upgrade_owner(path)
        cls.engine = open_db(path)
        cls.addClassCleanup(cls.engine.dispose)
        # The change as the live run made it: the expense's ID and date are invented, and only the shop and line count
        change = C.RowChange(
            "e_dec5rent", "CORA VENTURA", date(2025, 12, 5), "0" * 64, "PHP", (None, "Rent"), None
        )
        Notes(cls.engine).add(C.row_notes(change, NOW))
        cls.done = json.loads(RUN_FILE.read_text())

    def count(self, readings, task):
        out = R.outcome(readings, task, self.a.lines)
        logged = {row[7]: row for row in out.rows}
        n, lines = Counter(), {}
        n["asked"] += len(out.asked)
        for r in task:
            k = self.a.key[r.message_id]
            if k["role"] != "receipt":
                n["not spending, logged" if r.message_id in logged else "not spending, not logged"] += 1
                continue
            e = self.a.ids[k["refers"]]
            row = logged.get(r.message_id)
            if row is None:
                n["missed"] += 1
                continue
            n["logged"] += 1
            if (Decimal(row[3]), row[4]) != (Decimal(e["amount"]), e["currency"]):
                n["wrong amount"] += 1
            kind = "rent" if e["line"] == "rent" else "other"
            n[f"{kind} on the key's line"] += row[6] == (self.a.line_name[e["line"]] if e["line"] else "")
            n[f"{kind} logged"] += 1
            lines[r.message_id] = row[6]
        return n, lines

    def first_reading(self, number):
        return R.Readings(readings=self.a.done[number - 1]["readings"])

    def plain(self, number):
        return hashlib.sha256(R.to_json(self.a.tasks[number - 1], self.a.lines, ON).encode()).hexdigest()

    def given(self, d):
        return d["sent"] != self.plain(d["task"])

    def assert_unchanged(self, count):
        self.assertEqual(
            {k: count[k] for k in ("logged", "missed", "wrong amount", "not spending, logged", "asked")},
            {"logged": 173, "missed": 0, "wrong amount": 0, "not spending, logged": 0, "asked": 0},
        )

    def test_as_built_her_tasks_are_sent_as_with_no_note(self):
        for number, batch in enumerate(self.a.tasks, start=1):
            self.assertEqual(corrections.remembered(Notes(self.engine), batch, NOW), (), number)

    def test_as_built_plain_code_puts_the_next_rent_payments_on_rent(self):
        before, after, moved_all, changed = Counter(), Counter(), 0, []
        for number in AFTER:
            task = self.a.tasks[number - 1]
            b, was = self.count(self.first_reading(number), task)
            readings, moved = corrections.on_lines(
                Notes(self.engine), self.first_reading(number), self.a.lines, NOW
            )
            n, now = self.count(readings, task)
            before, after, moved_all = before + b, after + n, moved_all + moved
            changed += [m for m in now if now[m] != was[m] and now[m] != "Rent"]
        self.assertEqual((before["rent logged"], moved_all), (11, 11))
        self.assertEqual((before["rent on the key's line"], after["rent on the key's line"]), (0, 11))
        self.assertEqual((before["other on the key's line"], after["other on the key's line"]), (158, 158))
        self.assertEqual(changed, [])
        self.assert_unchanged(before)
        self.assert_unchanged(after)

    def test_with_the_note_in_her_task_each_file_is_made_again(self):
        (note,) = Notes(self.engine).kept("owner", ["shop_line"])
        for d in self.done:
            batch = self.a.tasks[d["task"] - 1]
            (number,) = [r.number for r in batch if "CORA VENTURA" in r.text]
            given = (R.Remembered(number, note.id, notes.text_of(note)),) if self.given(d) else ()
            sent = R.to_json(batch, self.a.lines, ON, given)
            self.assertEqual(hashlib.sha256(sent.encode()).hexdigest(), d["sent"], d["task"])
        self.assertEqual(Counter(self.given(d) for d in self.done), Counter({True: 13, False: 2}))

    def test_with_the_note_in_her_task_rent_was_right_and_two_transfers_lost_their_line(self):
        runs = [d for d in self.done if self.given(d)][:11]
        self.assertEqual([d["task"] for d in runs], list(AFTER))
        before, after, lost = Counter(), Counter(), []
        for d in runs:
            task = self.a.tasks[d["task"] - 1]
            b, was = self.count(self.first_reading(d["task"]), task)
            n, now = self.count(R.Readings(readings=d["readings"]), task)
            before, after = before + b, after + n
            lost += [(d["task"], m, was[m]) for m in now if now[m] != was[m] and now[m] != "Rent"]
        self.assertEqual((after["rent logged"], after["rent on the key's line"]), (11, 11))
        self.assertEqual((before["other on the key's line"], after["other on the key's line"]), (158, 156))
        self.assertEqual(lost, [(6, "m0103.eml", "Family"), (6, "m0104.eml", "Emergency fund")])
        self.assert_unchanged(after)
        # task 6 again: with the note both transfers have no line each time, with none both keep theirs
        transfers = {}
        for d in [d for d in self.done if d["task"] == 6]:
            _, lines = self.count(R.Readings(readings=d["readings"]), self.a.tasks[5])
            transfers.setdefault(self.given(d), []).append((lines["m0103.eml"], lines["m0104.eml"]))
        self.assertEqual(transfers, {True: [("", "")] * 3, False: [("Family", "Emergency fund")] * 2})
        self.assertAlmostEqual(sum(d["dollars"] for d in self.done), 0.71786, places=4)
        self.assertEqual({d["model"] for d in self.done}, {"claude-opus-5-6"})


if __name__ == "__main__":
    unittest.main()
