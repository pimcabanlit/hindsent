"""The sprites module: one task, one fork, deleted whatever happened, and the task's file whole on the fork. Against a
stand-in for the main Sprite's own API, shaped like the answers it gave on Dec 27. No network."""

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from hindsent.infrastructure import sprites
from hindsent.infrastructure.sprites import (
    PIECE,
    NotForked,
    Rehearsals,
    RehearsalSettings,
    SpriteError,
    Unsure,
    what_it_spent,
)

FORK = "hindsent-rehearsal-fork-7k0ubnyo4"


class FakeSprite:
    def __init__(self):
        self.posted, self.ran = [], []
        self.fork_answer = (200, json.dumps({"sprite_name": FORK, "type": "fork"}).encode())
        self.exec_answer = None  # (exit code of sprite-env, its JSON) when set
        self.printed, self.exit_status = '{"answer": {}}', 0

    def post(self, path, body, seconds):
        self.posted.append((path, body))
        return self.fork_answer

    def run(self, argv, seconds):
        self.ran.append(list(argv))
        if argv[:3] == ["sprite-env", "sprite", "destroy"]:
            return 0, json.dumps({"name": argv[3], "status": "deleting", "type": "sprite_deleted"}).encode()
        if argv[:3] == ["sprite-env", "sprite", "exec"]:
            if self.exec_answer:
                return self.exec_answer
            answer = {"type": "exec", "name": argv[3], "exit_status": self.exit_status, "stdout": self.printed,
                      "stderr": "", "truncated": False}  # fmt: skip
            # Streamed, as Fly answered on Dec 28: each piece of output on its own line, then the whole answer
            pieces = [{"data": self.printed, "type": "stdout"}, {"data": "", "type": "stderr"}, answer]
            return 0, "".join(json.dumps(p) + "\n" for p in pieces).encode()
        return 0, b""


class Case(unittest.TestCase):
    def setUp(self):
        self.sprite = FakeSprite()
        settings = RehearsalSettings(_env_file=None, checkpoint="fleur-read-2f80d28")
        self.slept = []
        self.rehearsals = Rehearsals(settings, self.sprite.run, self.sprite.post, sleep=self.slept.append)

    def deleted(self):
        return [argv[3] for argv in self.sprite.ran if argv[:3] == ["sprite-env", "sprite", "destroy"]]


class OneTaskOneFork(Case):
    def test_fork_run_delete(self):
        code, printed = self.rehearsals.task("read", '{"on": "2026-12-28"}', 2.0)
        self.assertEqual((code, printed), (0, '{"answer": {}}'))
        self.assertEqual(
            self.sprite.posted,
            [("/v1/sprites/hindsent-rehearsal/control/fork", {"id": "fleur-read-2f80d28"})],
        )
        run = self.sprite.ran[0]
        self.assertEqual(run[:4], ["sprite-env", "sprite", "exec", FORK])
        self.assertIn("TASK=read", run)
        self.assertEqual(self.deleted(), [FORK])

    def test_the_fork_is_deleted_when_the_task_fails(self):
        for answer in ((1, b"bridge request failed status=403"), (0, b"not json"),
                       (0, json.dumps({"type": "exec", "name": FORK, "stdout": "x", "truncated": True}).encode()),
                       (0, json.dumps({"type": "exec", "name": "hindsent-main", "stdout": "", "exit_status": 0}).encode())):  # fmt: skip
            with self.subTest(answer=answer):
                self.sprite.ran, self.sprite.exec_answer = [], answer
                with self.assertRaises(SpriteError):
                    self.rehearsals.task("read", "{}", 2.0)
                self.assertEqual(self.deleted(), [FORK])

    def test_a_chat_turn_has_its_own_shorter_time(self):
        self.rehearsals.task("chat", "{}", 0.5, 150)
        run = self.sprite.ran[0]
        self.assertEqual(run[run.index("--timeout-ms") + 1], "150000")
        self.assertIn("LIMIT_SECONDS=90", run)
        for seconds in (60, 900):
            with self.assertRaises(ValueError):
                self.rehearsals.task("chat", "{}", 0.5, seconds)

    def test_her_task_streams_so_fly_doesnt_cut_it_off(self):
        """Fly's bridge gives up on an answer that isn't streamed after 40 seconds (measured Dec 28)."""
        self.rehearsals.task("planner-map", "{}", 2.0)
        self.assertNotIn("--no-stream", self.sprite.ran[0])

    def test_the_answer_is_the_streams_last_line(self):
        whole = {
            "type": "exec",
            "name": FORK,
            "exit_status": 0,
            "stdout": "{}",
            "stderr": "",
            "truncated": False,
        }
        streamed = '{"data": "{}", "type": "stdout"}\n' + json.dumps(whole) + "\n"
        self.assertEqual(sprites.exec_answer(streamed.encode()), whole)
        self.assertEqual(
            sprites.exec_answer(json.dumps(whole).encode()), whole
        )  # not streamed: the one object
        for raw in (b"", b"\n\n", b'{"data": "x", "type": "stdout"}\n', b'{"type": "exec"', b"[1]\n[2]\n"):
            with self.subTest(raw=raw):
                self.assertEqual(sprites.exec_answer(raw), {})
        from hindsent.services import trace  # her trace reads the same answer the same way

        for raw in (streamed.encode(), json.dumps(whole).encode(), b"", b'{"data": "x", "type": "stdout"}\n'):
            self.assertEqual(trace._exec_answer(raw), sprites.exec_answer(raw))
        self.sprite.exec_answer = (0, b'{"data": "x", "type": "stdout"}\n{"data": "y", "type": "stderr"}\n')
        with self.assertRaises(SpriteError):  # a stream that never says how the task ended
            self.rehearsals.task("read", "{}", 2.0)
        self.assertEqual(self.deleted(), [FORK])

    def test_her_task_failing_is_hers_to_say(self):
        self.sprite.exit_status, self.sprite.printed = 1, '{"fault": "too_slow"}'
        self.assertEqual(self.rehearsals.task("read", "{}", 2.0), (1, '{"fault": "too_slow"}'))
        self.assertEqual(self.deleted(), [FORK])

    def test_no_fork_no_task(self):
        self.sprite.fork_answer = (403, b'{"error": {"code": "forbidden"}}')
        with self.assertRaises(SpriteError):
            self.rehearsals.task("read", "{}", 2.0)
        self.assertEqual(self.sprite.ran, [])

    def test_only_a_fork_is_ever_deleted(self):
        for name in (
            "hindsent-rehearsal",
            "hindsent-main",
            "other-fork-1",
            "hindsent-rehearsal-fork-X; rm -rf /",
        ):
            with self.subTest(name=name):
                self.sprite.ran = []
                self.sprite.fork_answer = (200, json.dumps({"sprite_name": name}).encode())
                with self.assertRaises(Unsure):
                    self.rehearsals.task("read", "{}", 2.0)
                self.assertEqual(self.sprite.ran, [])
        with self.assertRaises(Unsure):
            self.rehearsals._delete("hindsent-rehearsal")

    def test_a_delete_that_may_not_have_worked_is_said(self):
        run = self.sprite.run
        self.sprite.run = lambda argv, s: (1, b"") if argv[2] == "destroy" else run(argv, s)
        self.rehearsals = Rehearsals(self.rehearsals._settings, self.sprite.run, self.sprite.post)
        with self.assertRaises(Unsure):
            self.rehearsals.task("read", "{}", 2.0)

    def test_a_file_too_large_for_a_fork_is_refused_before_one_is_made(self):
        with self.assertRaises(SpriteError):
            self.rehearsals.task("read", os.urandom(400_000).hex(), 2.0)
        self.assertEqual(self.sprite.posted, [])

    def test_only_her_tasks(self):
        with self.assertRaises(ValueError):
            self.rehearsals.task("rm", "{}", 2.0)


class TheFileOnTheFork(Case):
    def test_each_piece_fits_and_the_script_puts_the_file_back_whole(self):
        """The command the fork runs, run here with a stand-in for her Python that prints the file it was given."""
        text = json.dumps(
            {"receipts": [["₱1,560.00 " * 30, "ÿ" * 500, os.urandom(12000).hex()]]}, ensure_ascii=False
        )
        self.rehearsals.task("read", text, 2.0)
        argv = self.sprite.ran[0]
        pieces = argv[argv.index("sh", argv.index("-c")) + 1 :]
        self.assertGreater(len(pieces), 1)
        self.assertTrue(all(len(p.encode()) <= PIECE <= 8_192 for p in pieces))
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "venv/bin").mkdir(parents=True)
            # model.env can't raise the task's limits: they are set after it
            (root / "model.env").write_text(
                "HINDSENT_MODEL_CONNECTOR=test\nHINDSENT_MODEL_SECONDS_MAX=5000\nHINDSENT_MODEL_DOLLARS_MAX=9\n"
            )
            python = root / "venv/bin/python"
            python.write_text(
                '#!/bin/sh\necho "$HINDSENT_MODEL_CONNECTOR $HINDSENT_MODEL_SECONDS_MAX $HINDSENT_MODEL_DOLLARS_MAX"'
                '\nshift 3\necho "$1"\ncat "$2"\n'
            )
            python.chmod(0o700)
            command = argv[argv.index("--") + 1 :]
            command = [c.replace("FOLDER=/home/sprite/fleur", f"FOLDER={root}") for c in command]
            command = [c.replace(f"FILE={sprites.TASK_FILE}", f"FILE={root}/task.json") for c in command]
            done = subprocess.run(command, capture_output=True, check=True)
            connector, task, given = done.stdout.decode().split("\n", 2)
            self.assertEqual((connector, task, given), ("test 540 2.00", "read", text))
            self.assertEqual((root / "task.json").stat().st_mode & 0o077, 0)


class ForksLeftBehind(Case):
    def setUp(self):
        super().setUp()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.ledger = Path(folder.name) / "forks"
        settings = RehearsalSettings(_env_file=None, checkpoint="fleur-read-2f80d28")
        self.rehearsals = Rehearsals(
            settings, self.sprite.run, self.sprite.post, self.ledger, self.slept.append
        )

    def test_each_fork_is_noted_until_it_is_deleted(self):
        noted = []
        run = self.sprite.run

        def watch(argv, seconds):
            if argv[:3] == ["sprite-env", "sprite", "exec"]:
                noted.append(self.ledger.read_text())
            return run(argv, seconds)

        self.sprite.run = watch
        self.rehearsals = Rehearsals(self.rehearsals._settings, watch, self.sprite.post, self.ledger)
        self.rehearsals.task("read", "{}", 2.0)
        self.assertEqual(noted, [f"{FORK}\n"])
        self.assertEqual(self.ledger.read_text(), "")

    def test_a_fork_a_killed_run_left_is_deleted_before_the_next_is_made(self):
        self.ledger.write_text("hindsent-rehearsal-fork-old1\n")
        self.rehearsals.task("read", "{}", 2.0)
        self.assertEqual(self.deleted(), ["hindsent-rehearsal-fork-old1", FORK])
        self.assertEqual(self.ledger.read_text(), "")

    def test_after_a_sweep_a_refused_fork_is_tried_again(self):
        """Fly still counts a fork being deleted for about 2 s, so the third Sprite is refused just after a sweep."""
        self.ledger.write_text("hindsent-rehearsal-fork-old1\n")
        answers = [(403, b'{"error":{"code":"dollar_trial_limit"}}')] * 2 + [self.sprite.fork_answer]
        post, slept = self.sprite.post, []
        self.rehearsals = Rehearsals(self.rehearsals._settings, self.sprite.run,
                                     lambda *a: (post(*a), answers.pop(0))[1], self.ledger, slept.append)  # fmt: skip
        self.assertEqual(self.rehearsals.task("read", "{}", 2.0), (0, '{"answer": {}}'))
        self.assertEqual((len(self.sprite.posted), slept), (3, [2.0, 2.0]))
        self.assertEqual(self.deleted(), ["hindsent-rehearsal-fork-old1", FORK])

    def test_with_nothing_swept_a_refused_fork_is_tried_again_too(self):
        """Dec 28: her dream asked for its fork 13 ms after her look-ahead's was deleted, with nothing to sweep."""
        answers = [(403, b'{"error":{"code":"dollar_trial_limit"}}')] + [self.sprite.fork_answer]
        post = self.sprite.post
        self.rehearsals = Rehearsals(self.rehearsals._settings, self.sprite.run,
                                     lambda *a: (post(*a), answers.pop(0))[1], self.ledger, self.slept.append)  # fmt: skip
        self.assertEqual(self.rehearsals.task("dream", "{}", 0.5), (0, '{"answer": {}}'))
        self.assertEqual((len(self.sprite.posted), self.slept), (2, [2.0]))
        self.assertEqual(self.deleted(), [FORK])

    def test_with_no_answer_the_fork_is_not_asked_for_again(self):
        """A fork may have been made all the same, and a second would be a fourth Sprite."""
        self.sprite.fork_answer = (0, b"")
        with self.assertRaises(SpriteError) as raised:
            self.rehearsals.task("read", "{}", 2.0)
        self.assertNotIsInstance(raised.exception, NotForked)
        self.assertEqual((len(self.sprite.posted), self.slept), (1, []))

    def test_a_refusal_every_time_is_not_forked_and_spent_nothing(self):
        self.sprite.fork_answer = (403, b"{}")
        with self.assertRaises(NotForked) as raised:
            self.rehearsals.task("read", "{}", 2.0)
        self.assertEqual(what_it_spent(raised.exception, 2.0), ((0, 0, 0), True))
        self.assertEqual(self.sprite.ran, [])

    def test_it_stops_trying_after_five(self):
        self.ledger.write_text("hindsent-rehearsal-fork-old1\n")
        slept = []
        self.sprite.fork_answer = (403, b"{}")
        self.rehearsals = Rehearsals(self.rehearsals._settings, self.sprite.run, self.sprite.post, self.ledger,
                                     slept.append)  # fmt: skip
        with self.assertRaises(SpriteError):
            self.rehearsals.task("read", "{}", 2.0)
        self.assertEqual((len(self.sprite.posted), len(slept)), (5, 4))

    def test_one_that_may_still_be_there_stops_the_next_fork_and_stays_noted(self):
        self.ledger.write_text("hindsent-rehearsal-fork-old1\n")
        run = self.sprite.run
        self.rehearsals = Rehearsals(
            self.rehearsals._settings,
            lambda argv, seconds: (
                (1, b"") if argv[:3] == ["sprite-env", "sprite", "destroy"] else run(argv, seconds)
            ),
            self.sprite.post,
            self.ledger,
        )
        with self.assertRaises(Unsure):
            self.rehearsals.task("read", "{}", 2.0)
        self.assertEqual(self.sprite.posted, [])
        self.assertEqual(self.ledger.read_text(), "hindsent-rehearsal-fork-old1\n")

    def test_a_name_that_isnt_one_of_our_forks_is_never_deleted(self):
        for name in ("hindsent-rehearsal", "hindsent-main", "other-fork-1"):
            with self.subTest(name=name):
                self.ledger.write_text(f"{name}\n")
                with self.assertRaises(Unsure):
                    self.rehearsals.sweep()
                self.assertEqual(self.deleted(), [])

    def test_a_task_spends_at_most_ten_dollars(self):
        for dollars in (0, -1, 10.5):
            with self.subTest(dollars=dollars), self.assertRaises(ValueError):
                self.rehearsals.task("read", "{}", dollars)


class TheLease(Case):
    def test_keep_awake_and_release(self):
        self.assertTrue(self.rehearsals.keep_awake(30))
        self.assertTrue(self.rehearsals.release())
        self.assertEqual(
            self.sprite.ran,
            [["sprite-env", "keep-awake", "--for", "30m"], ["sprite-env", "keep-awake", "--release"]],
        )
        with self.assertRaises(ValueError):
            self.rehearsals.keep_awake(61)

    def test_a_command_that_cant_start_is_a_failure_not_a_crash(self):
        with mock.patch.object(sprites.subprocess, "run", side_effect=FileNotFoundError):
            self.assertEqual(sprites.run_here(["sprite-env", "keep-awake", "--release"], 5), (127, b""))


class WhatFlySays(unittest.TestCase):
    def test_only_the_word_fly_names_an_error_with_is_kept(self):
        refused = 'sprite-env: bridge request failed status=400 body={"error":{"code":"timeout_ms_too_large"}} ₱185 Andi'
        done = subprocess.CompletedProcess([], 1, b"", refused.encode())
        with mock.patch.object(sprites.subprocess, "run", return_value=done):
            self.assertEqual(sprites.run_here(["x"], 5), (1, b'{"fly_error": "timeout_ms_too_large"}'))
        done = subprocess.CompletedProcess([], 1, b"", "the receipt said ₱185".encode())
        with mock.patch.object(sprites.subprocess, "run", return_value=done):
            self.assertEqual(sprites.run_here(["x"], 5), (1, b""))

    def test_a_task_gets_no_more_than_fly_gives_a_command(self):
        with self.assertRaises(ValueError):
            RehearsalSettings(_env_file=None, checkpoint="c", task_seconds=601)


class WhatItSpent(unittest.TestCase):
    def test_a_fork_never_made_spent_nothing(self):
        self.assertEqual(what_it_spent(NotForked("403"), 0.5), ((0, 0, 0), True))

    def test_a_fault_that_says_what_it_spent(self):
        class Said(Exception):
            known, tokens_in, tokens_out, cost = True, 10, 2, 30_000

        self.assertEqual(what_it_spent(Said(), 0.5), ((10, 2, 30_000), True))

    def test_anything_else_counts_as_the_most(self):
        self.assertEqual(what_it_spent(SpriteError("ran"), 0.5), ((0, 0, 500_000), False))
        self.assertEqual(what_it_spent(Unsure("left"), 2.0), ((0, 0, 2_000_000), False))
