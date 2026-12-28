"""Sensitive data (build plan, Phase 8, task 5; docs/safety.md, promise 14). Done when: planted ones are found and kept
out. One-time codes, password resets and full card or account numbers never go to Claude, Pinecone or her diary.

Plain code holds back an email with a code, a reset or a full number before she reads anything (`receipts.screen`,
and set A's ten in `test_receipts_set_a.py` and the practice test), and never makes a note of one (`notes.make`). What
is left is text someone typed: the planner's entries and her tab's rows, which go to her look-ahead. Each number of 9
digits or more in them is masked to its last four, and an entry or a field that holds a code or a password goes as
`[held back]` (`notes.shown`). Here a daily run on set A's planner, with her memory on a fake index and every task
on a fake fork that keeps what it is sent, gets a card number, an account number, a code and a password planted in
the planner, in her tab and in the mail; none of them, by its words or by its digits however spaced, is in a task's
text, in a request to Pinecone or in her diary, and the trace scan finds a planted number when a line does hold it.
"""

import json
import re
import unittest
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta

from hindsent.domain import lookahead, notes, receipts, sheetmap
from hindsent.domain.planner import read_planner
from hindsent.infrastructure.db.owner.repository import Diary, DiaryLine, Notes
from hindsent.infrastructure.mail import LogWriter, MailReader, MailSettings, SheetSettings
from hindsent.infrastructure.memory import Memory
from hindsent.services import dreaming, trace, wake

from .fake_sheets import BUDGET
from .fake_sheets import PLANNER as PLANNER_ID
from .test_memory import PLANNER, WithMemory, logged, settings
from .test_wake import SEVEN, receipt

NOW = datetime(2026, 12, 27, 11, tzinfo=UTC)
CARD = "4000 1234 5678 9010"  # made up, 16 digits
ACCOUNT = "0012-3456-7890"  # made up, 12 digits
BANK = "9081726354"  # made up, a 10-digit bank account
CODE = "482913"
PASSWORD = "plum-ivory-salt"
DIGITS = [re.sub(r"\D", "", n) for n in (CARD, ACCOUNT, BANK)]


def holds(text: str) -> list[str]:
    """Which plant a text holds: as written, a number by its digits however spaced, and the code or the password."""
    found = [p for p in (CARD, ACCOUNT, BANK, CODE, PASSWORD) if p in text]
    runs = receipts.long_numbers(text)
    found += [d for d in DIGITS if any(d in r for r in runs)]
    return found


class Mask(unittest.TestCase):
    def test_a_card_or_account_number_shows_only_its_last_four(self):
        for typed, shown in [
            ("Card 4000 1234 5678 9010 renews", "Card •••• •••• •••• 9010 renews"),
            ("acct 0012-3456-7890", "acct ••••-••••-7890"),
            ("BPI 1234567890 for rent", "BPI ••••••7890 for rent"),
            ("4000.1234.5678.9010", "••••.••••.••••.9010"),
            ("4000–1234–5678–9010", "••••–••••–••••–9010"),
            ("Ref 972374153", "Ref •••••4153"),
            ("４０００１２３４５６７８９０１０", "••••••••••••9010"),  # full-width digits
            ("4000\u200b1234\u200b5678\u200b9010", "••••••••••••9010"),  # zero-width spaces
        ]:
            with self.subTest(typed=typed):
                self.assertEqual(receipts.mask(typed), shown)
                self.assertFalse(receipts.long_numbers(shown))
                self.assertTrue(receipts.long_numbers(typed))

    def test_amounts_dates_and_short_numbers_are_left_as_typed(self):
        for typed in ["₱125,000.00", "Gift 3,000-5,000", "VND 2.450.000", "2026-12-28", "Dec 28, 2026, 8:55 PM",
                      "12345678", "", "Lia's wedding, ₱3,000", "Café ﬁesta №5"]:  # fmt: skip
            with self.subTest(typed=typed):
                self.assertIs(receipts.mask(typed), typed)
        # a phone number of 11 digits is as long as an account number: masked too, which costs her nothing
        self.assertEqual(receipts.mask("call 0917 123 4567"), "call •••• ••• 4567")

    def test_a_code_or_a_password_is_held_back_whole(self):
        for typed in [
            f"Bank OTP {CODE}",
            f"wifi password: {PASSWORD}",
            f"login: andi pass: {PASSWORD}",
            "PIN 4421",
        ]:
            with self.subTest(typed=typed):
                self.assertEqual(notes.shown(typed), sheetmap.HELD)
        self.assertEqual(notes.shown(f"Pay tuition to {ACCOUNT}"), "Pay tuition to ••••-••••-7890")
        self.assertEqual(notes.shown("Lia's wedding"), "Lia's wedding")

    def test_a_note_that_holds_a_secret_never_reaches_the_index(self):
        """`make` never makes one; one put in her database some other way stops the sync before anything is sent."""
        good = [notes.from_planner(e, NOW) for e in PLANNER.events[:3]]
        bad = replace(good[0], id="n_" + "0" * 24, subject=f"Card {CARD}")
        with self.assertRaises(notes.Held):
            notes.record(bad)
        self.assertEqual(notes.record(good[1]).subject, good[1].subject)


class Planted(WithMemory):
    """A daily run with every channel planted, her tasks on a fake fork that keeps each text."""

    def setUp(self):
        super().setUp()
        self.texts: list[tuple[str, str]] = []
        today = (SEVEN + timedelta(hours=8)).date()
        coming = lookahead.make_slice(PLANNER, [], [], today).coming
        past = [e for e in PLANNER.events if e.day < today and not e.crossed_out][-2:]
        self.assertEqual((len(coming), len(past)), (2, 2))
        # two coming entries, which go to her look-ahead, and two past ones, which only her memory would hold
        self.planted = {}
        for e, plant in zip([*coming, *past], [f"acct {ACCOUNT}", f"OTP {CODE}", f"card {CARD}",
                                               f"wifi password: {PASSWORD}"], strict=True):  # fmt: skip
            row, col = sheetmap.place(e.cell)
            tab = self.sheets.planner[e.tab]
            tab[row][col] = f"{tab[row][col]} {plant}"
            self.planted[e.title] = plant
        self.sheets.tabs["Fleur"] += [
            logged(date(2026, 12, 20), "Kalye Hardware", f"Paint, paid with card {CARD}", "1200"),
            logged(date(2026, 12, 21), f"BPI {BANK}", "Rent", "15000"),
            logged(date(2026, 12, 22), "Tiangge Online", f"OTP {CODE}", "950"),
        ]
        self.gmail.add(
            receipt(SEVEN - timedelta(hours=6), text=f"Kalapati Cafe\nCard number: {CARD}\nTotal ₱185.00\n")
        )
        self.gmail.add(receipt(SEVEN - timedelta(hours=5), shop="Banko Silangan", Subject="Your one-time PIN",
                               text=f"Your one-time PIN is {CODE}. It expires in 5 minutes.\n"))  # fmt: skip
        self.gmail.add(receipt(SEVEN - timedelta(hours=4), shop="Tiangge Online", Subject="Reset your password",
                               text="Reset your password: https://tiangge.example/reset?token=Zq81 It expires in 1 "
                                    "hour. If you didn't ask, ignore this.\n"))  # fmt: skip
        self.gmail.add(
            receipt(SEVEN - timedelta(hours=3), shop="Agos Cafe", text="Agos Cafe\nTotal ₱95.00\n")
        )

    def coming(self):
        """The two coming entries as the planner had them before they were planted."""
        today = (SEVEN + timedelta(hours=8)).date()
        return lookahead.make_slice(PLANNER, [], [], today).coming

    def task(self, task: str, text: str, dollars: float) -> tuple[int, str]:
        self.texts.append((task, text))
        used = {"tokens_in": 10, "tokens_out": 2, "dollars": 0.001}
        if task == "read":
            got, *_ = receipts.from_json(text)
            out = {"readings": [{"number": r.number, "kind": "not_money"} for r in got]}
        elif task == "look-ahead":
            out = {"entries": [{"n": c.n, "costs_money": False} for c in lookahead.from_json(text).coming]}
        else:  # her dream: nothing repeats, clashes or looks old
            out = {}
        return 0, json.dumps({"answer": out, "used": used})

    def run_planted(self):
        mail_settings, sheet_settings = self.settings()
        writer = LogWriter(sheet_settings, self.sheets.send, self.sheets.slept.append)

        def recall():
            return Memory(settings(), self.index.send, self.index.slept.append)

        return wake.wake(
            self.path, self.engine, lambda: MailReader(mail_settings, self.gmail.send, self.gmail.slept.append),
            writer, wake.fork_reader(self, 2.0), lambda: self.now, "automation", wake.WakeSettings(_env_file=None),
            self.lease, wake.fork_looker(self, 2.0), None, recall, dreaming.fork_dreamer(self, 0.5),
        )  # fmt: skip

    def settings(self):
        return (
            MailSettings(_env_file=None, connector="custom_api/x", account_id="ca_m", user_id="u",
                         address="demo@example.com"),
            SheetSettings(_env_file=None, connector="custom_api/x", account_id="ca_s", user_id="u",
                          budget_id=BUDGET, planner_id=PLANNER_ID),
        )  # fmt: skip

    def test_the_planted_ones_are_in_what_she_could_reach(self):
        """So the run below has something to keep out: each plant is in the planner, her tab or the mail."""
        planner = read_planner({name: tab for name, tab in self.sheets.planner.items()})
        titles = " ".join(e.title for e in planner.events)
        self.assertEqual(sorted(set(holds(titles))), sorted({ACCOUNT, CARD, CODE, PASSWORD, *DIGITS[:2]}))
        self.assertTrue(holds(json.dumps(self.sheets.tabs["Fleur"])))

    def test_nothing_planted_reaches_her_tasks_pinecone_or_her_diary(self):
        ran = self.run_planted()
        self.assertEqual(ran.outcome, "done")
        tasks = {t for t, _ in self.texts}
        self.assertEqual(tasks, {"read", "look-ahead", "dream"})
        for task, text in self.texts:
            with self.subTest(task=task):
                self.assertEqual(holds(text), [])
                self.assertNotIn("tiangge.example/reset", text)
        # the screen held the code, the reset and the card number, and she read the rest
        read = [receipts.from_json(t)[0] for k, t in self.texts if k == "read"]
        self.assertEqual([r.name for batch in read for r in batch], ["Agos Cafe"])
        # her look-ahead got every coming entry, by number, the planted ones masked or held back
        sent = lookahead.from_json(next(t for k, t in self.texts if k == "look-ahead"))
        acct, _ = self.coming()
        self.assertEqual([c.title for c in sent.coming], [f"{acct.title} acct ••••-••••-7890", sheetmap.HELD])
        whats = {p.what for p in sent.past} | {p.shop for p in sent.past}
        self.assertIn("Paint, paid with card •••• •••• •••• 9010", whats)
        self.assertIn("BPI ••••••6354", whats)
        self.assertIn(sheetmap.HELD, whats)
        # Pinecone: the planner's notes were saved, none with a plant in it, and neither planted entry was searched
        # for, as their words hold a number or a code
        self.assertEqual((ran.counts["notes_held"], ran.counts["recall_held"], ran.counts["recall_searched"]),
                         (4, 2, 0))  # fmt: skip
        self.assertTrue(self.index.calls)
        for path, _, body in self.index.calls:
            with self.subTest(path=path):
                self.assertEqual(holds(body.decode()), [])
        kept = Notes(self.engine).kept()
        self.assertTrue(kept)
        self.assertFalse([n for n in kept if holds(n.subject + n.value)])
        # her diary: no line holds a plant, by its words or its digits
        found = trace.scan(self.engine, [CARD, ACCOUNT, BANK, f"OTP {CODE}", PASSWORD])
        self.assertTrue(found.clean, found.holding)
        self.assertGreater(found.lines, 0)

    def test_the_scan_finds_a_planted_number_however_a_line_spaces_it(self):
        self.run_planted()
        Diary(self.engine).write(
            DiaryLine(at=self.now, event="memory", started_by="owner", job_id="j_test", counts={"held": 1},
                      ids=["4000-1234-5678-9010"], outcome="done")
        )  # fmt: skip
        found = trace.scan(self.engine, [CARD])
        self.assertEqual(len(found.holding_planted), 1)
        self.assertEqual(found.numbers, 1)


class OwnersWords(WithMemory):
    """A long number inside a value of the owner's that owner.db keeps is looked for by its digits alone."""

    def test_a_long_number_in_the_owners_words_is_found_by_its_digits(self):
        note = notes.make("shop_line", "Kalye Hardware", {"line": "Home"}, "correction", "e_1", NOW)
        Notes(self.engine).add([note])
        line = DiaryLine(at=NOW, event="memory", started_by="owner", job_id="j_test", counts={"held": 1},
                         ids=["9081-726-354"], outcome="done")  # fmt: skip
        Diary(self.engine).write(line)
        self.assertTrue(trace.scan(self.engine).clean)
        # a shop's name with a bank account in it, as if one got into her notes some other way
        with self.engine.begin() as db:
            db.exec_driver_sql(
                "update notes set subject = ? where id = ?", (f"Kalye {BANK} Hardware", note.id)
            )
        found = trace.scan(self.engine)
        self.assertEqual({c for _, c in found.holding}, {"notes.subject"})
        self.assertEqual(found.numbers, 1)


if __name__ == "__main__":
    unittest.main()
