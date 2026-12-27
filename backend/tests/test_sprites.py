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
from hindsent.infrastructure.sprites import PIECE, Rehearsals, RehearsalSettings, SpriteError, Unsure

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
            return 0, json.dumps(answer).encode()
        return 0, b""


class Case(unittest.TestCase):
    def setUp(self):
        self.sprite = FakeSprite()
        settings = RehearsalSettings(_env_file=None, checkpoint="fleur-read-2f80d28")
        self.rehearsals = Rehearsals(settings, self.sprite.run, self.sprite.post)

    def deleted(self):
        return [argv[3] for argv in self.sprite.ran if argv[:3] == ["sprite-env", "sprite", "destroy"]]


class OneTaskOneFork(Case):
    def test_fork_run_delete(self):
        code, printed = self.rehearsals.task("read", '{"on": "2026-12-28"}')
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
                    self.rehearsals.task("read", "{}")
                self.assertEqual(self.deleted(), [FORK])

    def test_her_task_failing_is_hers_to_say(self):
        self.sprite.exit_status, self.sprite.printed = 1, '{"fault": "too_slow"}'
        self.assertEqual(self.rehearsals.task("read", "{}"), (1, '{"fault": "too_slow"}'))
        self.assertEqual(self.deleted(), [FORK])

    def test_no_fork_no_task(self):
        self.sprite.fork_answer = (403, b'{"error": {"code": "forbidden"}}')
        with self.assertRaises(SpriteError):
            self.rehearsals.task("read", "{}")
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
                    self.rehearsals.task("read", "{}")
                self.assertEqual(self.sprite.ran, [])
        with self.assertRaises(Unsure):
            self.rehearsals._delete("hindsent-rehearsal")

    def test_a_delete_that_may_not_have_worked_is_said(self):
        run = self.sprite.run
        self.sprite.run = lambda argv, s: (1, b"") if argv[2] == "destroy" else run(argv, s)
        self.rehearsals = Rehearsals(self.rehearsals._settings, self.sprite.run, self.sprite.post)
        with self.assertRaises(Unsure):
            self.rehearsals.task("read", "{}")

    def test_a_file_too_large_for_a_fork_is_refused_before_one_is_made(self):
        with self.assertRaises(SpriteError):
            self.rehearsals.task("read", os.urandom(400_000).hex())
        self.assertEqual(self.sprite.posted, [])

    def test_only_her_tasks(self):
        with self.assertRaises(ValueError):
            self.rehearsals.task("rm", "{}")


class TheFileOnTheFork(Case):
    def test_each_piece_fits_and_the_script_puts_the_file_back_whole(self):
        """The command the fork runs, run here with a stand-in for her Python that prints the file it was given."""
        text = json.dumps(
            {"receipts": [["₱1,560.00 " * 30, "ÿ" * 500, os.urandom(12000).hex()]]}, ensure_ascii=False
        )
        self.rehearsals.task("read", text)
        argv = self.sprite.ran[0]
        pieces = argv[argv.index("sh", argv.index("-c")) + 1 :]
        self.assertGreater(len(pieces), 1)
        self.assertTrue(all(len(p.encode()) <= PIECE <= 8_192 for p in pieces))
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "venv/bin").mkdir(parents=True)
            (root / "model.env").write_text("HINDSENT_MODEL_CONNECTOR=test\n")
            python = root / "venv/bin/python"
            python.write_text('#!/bin/sh\necho "$HINDSENT_MODEL_CONNECTOR"\nshift 3\necho "$1"\ncat "$2"\n')
            python.chmod(0o700)
            command = argv[argv.index("--") + 1 :]
            command = [c.replace("FOLDER=/home/sprite/fleur", f"FOLDER={root}") for c in command]
            command = [c.replace(f"FILE={sprites.TASK_FILE}", f"FILE={root}/task.json") for c in command]
            done = subprocess.run(command, capture_output=True, check=True)
            connector, task, given = done.stdout.decode().split("\n", 2)
            self.assertEqual((connector, task, given), ("test", "read", text))
            self.assertEqual((root / "task.json").stat().st_mode & 0o077, 0)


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
