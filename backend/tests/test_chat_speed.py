"""Her chat's turn, quicker (Pim, Dec 28: "the latency is also too long"): both files are read at once, each with a
reader of its own, and her records and her memory's search are gathered while they are read, all under the turn's job
so each call keeps its diary line. Her memory gets a short wait in a turn. No network: the readers are stand-ins."""

import threading
import unittest
from datetime import timedelta

from hindsent.infrastructure.db.owner import repository
from hindsent.infrastructure.memory import MemorySettings
from hindsent.services import chat as chatting

from .test_chat import FILES
from .test_chat_turns import LIMITS, NOON, SETTINGS, Case, thought

TABS = {"budget": ["Plan", "Spent"], "planner": ["Calendar"]}


class Reader:
    """A stand-in for the Sheets reader: each call notes its file, its thread and the job it was made under. `meet`
    makes the first call of each file wait for the other's, so the two must be read at once."""

    def __init__(self, seen: list, meet: threading.Barrier | None = None):
        self.seen, self.meet = seen, meet

    def has(self, file):
        return file in TABS

    def tabs(self, file):
        self.seen.append((file, "tabs", threading.get_ident(), repository._JOB.get()[0], id(self)))
        if self.meet is not None:
            self.meet.wait()  # breaks after 5 s if the other file is not being read at the same time
        return TABS[file]

    def values(self, file, ranges, formulas=False):
        kind = "typed" if formulas else "shown"
        self.seen.append((file, kind, threading.get_ident(), repository._JOB.get()[0], id(self)))
        return [[[f"{file} {r} {formulas}"]] for r in ranges]


class BothFilesAtOnce(unittest.TestCase):
    def test_both_are_read_at_the_same_time_each_with_its_own_reader_under_the_job(self):
        seen: list = []
        meet = threading.Barrier(2, timeout=5)
        with repository.job("ct_1", "owner"):
            files = chatting.read_files(lambda: Reader(seen, meet))
        self.assertEqual(list(files), ["budget", "planner"])  # in the order chat.FILES names them
        self.assertEqual([t[0] for t in files["budget"]], ["Plan", "Spent"])
        self.assertEqual(files["planner"][0][1:], ([["planner 'Calendar'!A1:ZZZ False"]],
                                                   [["planner 'Calendar'!A1:ZZZ True"]]))  # fmt: skip
        self.assertEqual({s[3] for s in seen}, {"ct_1"})  # every call under the turn's job
        self.assertEqual(len({(s[0], s[4]) for s in seen}), 2)  # one reader a file
        self.assertEqual(len({s[2] for s in seen}), 2)  # in two threads

    def test_a_file_that_fails_fails_the_reading(self):
        class Failing(Reader):
            def tabs(self, file):
                if file == "planner":
                    raise chatting.MailError("no")
                return super().tabs(file)

        with self.assertRaises(chatting.MailError):
            chatting.read_files(lambda: Failing([]))

    def test_no_file_named_no_call(self):
        class Nothing(Reader):
            def has(self, file):
                return False

        seen: list = []
        self.assertEqual(chatting.read_files(lambda: Nothing(seen)), {})
        self.assertEqual(seen, [])


class RecordsWhileReading(Case):
    def test_her_records_are_gathered_while_the_files_are_read_under_the_turn_job(self):
        meet = threading.Barrier(2, timeout=5)
        jobs = []

        def files():
            meet.wait()  # waits for her records to be gathered at the same time
            return FILES

        def desk(text, now):
            jobs.append((text, repository._JOB.get()))
            meet.wait()
            return (), chatting.chat_mail.NO_MAIL, {"chat_notes": 3}

        self.chats.ask("How much is the Baguio trip?", NOON)
        ended = chatting.once(self.path, self.engine, files, self.thinker(thought()), LIMITS, SETTINGS,
                              clock=lambda: NOON + timedelta(seconds=2), desk=desk)  # fmt: skip
        self.assertEqual(ended, "answered")
        turn = self.chats.latest(1)[0]
        self.assertEqual(jobs, [("How much is the Baguio trip?", (turn.id, "owner"))])
        (line,) = self.lines()
        self.assertEqual(line.counts["chat_notes"], 3)

    def test_a_file_that_fails_still_waits_for_her_records_and_keeps_no_reply(self):
        gathered = threading.Event()

        def files():
            raise chatting.MailError("no")

        def desk(text, now):
            gathered.wait(0.2)
            gathered.set()
            return (), chatting.chat_mail.NO_MAIL, {}

        self.chats.ask("How much is the Baguio trip?", NOON)
        ended = chatting.once(self.path, self.engine, files, self.thinker(), LIMITS, SETTINGS,
                              clock=lambda: NOON + timedelta(seconds=2), desk=desk)  # fmt: skip
        self.assertEqual(ended, "sheets_unreadable")
        self.assertTrue(gathered.is_set())  # the turn ended after her records, never leaving them running
        self.assertEqual(self.chats.latest(1)[0].state, "failed")


class HerMemoryWaitsBriefly(unittest.TestCase):
    def test_a_turn_tries_her_memory_twice_for_five_seconds_each(self):
        given = MemorySettings(_env_file=None, connector="pinecone/abc")
        self.assertEqual((given.timeout_seconds, given.tries), (30, 3))  # her daily run's, unchanged
        in_a_turn = given.model_copy(update=chatting.MEMORY_IN_A_TURN)
        self.assertEqual((in_a_turn.timeout_seconds, in_a_turn.tries), (5.0, 2))
        self.assertEqual(
            MemorySettings.model_validate(in_a_turn.model_dump()), in_a_turn
        )  # still within its rules


if __name__ == "__main__":
    unittest.main()
