"""The only code that forks or deletes a Sprite, or runs a command on another one (docs/architecture.md, Where the AI
thinks). It runs on the main Sprite, which holds no Fly token: Fly lets it through three service grants, from the label
ct-main to the label ct-rehearsal, for sprite.fork, sprite.exec and sprite.destroy (Pim, Dec 27).

One task, one fork: `Rehearsals.task` forks the starting rehearsal from its checkpoint, runs one of her tasks on the
fork with the task's file, and deletes the fork, also when the task failed. The starting rehearsal itself never gets a
file, and a fork is deleted only by a name Fly gave it, which holds `-fork-`. Her answer comes back as the fork printed
it, and it is untrusted: the caller checks it. The task's limits on time and spend are set on the fork after its
`model.env`, so that file can't raise them. Each fork's name is noted in a ledger beside `owner.db` until it is
deleted, so a fork that a killed run left, with its task's file, is deleted before the next one is made.

`keep_awake` and `release` take and end the main Sprite's own keep-awake lease (docs/fly-notes.md, Sleeping, waking
and memory), so a run longer than Fly's 30 idle seconds isn't put to sleep halfway.

Measured on Dec 27 from the main Sprite: a fork is made in about 1.3 s and deleted in 0.2 s. A command's arguments can
be at most 8,192 bytes each, and the fork's input doesn't reach the command, so a task's file goes in as gzip and
base64, in pieces of 8,000 characters. No error made here holds any part of a task's file or of her answer.
"""

import base64
import gzip
import http.client
import json
import re
import socket
import subprocess
import tempfile
import threading
import time
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

SOCKET = "/.sprite/api.sock"
PIECE = 8_000  # characters in one argument: Fly refuses one over 8,192 bytes (measured Dec 27)
PIECES_MAX = 60  # 480,000 characters: measured working at 64 arguments of 8,000
TASK_FILE = "/tmp/task.json"  # on the fork, which is deleted after the task
NAME = re.compile(r"^[a-z0-9][a-z0-9-]{0,62}$")
# her receipts' reading and look-ahead (wake.py), her maps of the budget sheet (sheet_map.py) and of the planner
# (planner_map.py), her dream (dreaming.py), and a turn of the chat (chat.py)
Task = Literal["read", "look-ahead", "map", "planner-map", "dream", "chat"]
TASKS = ("read", "look-ahead", "map", "planner-map", "dream", "chat")
# Fly counts a fork being deleted for a few seconds after its delete, so with three Sprites the next fork is refused
# for about 2 s (measured Dec 27). That follows a sweep, and any task that starts just after another one (her dream
# came 13 ms after her look-ahead on Dec 28), so a refused fork is always tried again, at most this often
FORK_TRIES, FORK_PAUSE = 5, 2.0
MILLION = 1_000_000


class RehearsalSettings(BaseSettings):
    """Where her tasks run. None is a secret."""

    model_config = SettingsConfigDict(env_prefix="HINDSENT_REHEARSAL_", extra="ignore")

    starting: str = Field("hindsent-rehearsal", pattern=NAME.pattern)  # the Sprite every fork is made from
    # its checkpoint, made with her rehearsal code in it, and where the code and its venv are there
    checkpoint: str = Field(pattern=r"^[A-Za-z0-9_.-]{1,64}$")
    folder: str = Field("/home/sprite/fleur", pattern=r"^/[A-Za-z0-9_./-]{1,100}$")
    # one task. Fly refuses a command given more than 10 minutes (Dec 27), so the model module on the fork is told to
    # stop a minute before
    task_seconds: int = Field(600, ge=120, le=600)
    answer_bytes_max: int = Field(1_000_000, ge=10_000)


class SpriteError(Exception):
    """A fork couldn't be made, run or deleted. The words are ours."""


class Unsure(SpriteError):
    """A fork may have been left behind. It holds one task's file and nothing else, and Fly lists it."""


class NotForked(SpriteError):
    """Fly refused every try at a fork, so no task started and nothing was spent."""


class TooBig(SpriteError):
    """The task's file is larger than a fork can be given, so no fork was made and nothing was spent."""


def what_it_spent(fault: Exception, dollars: float) -> tuple[tuple[int, int, int], bool]:
    """What a task that failed spent, as tokens in, tokens out and millionths of a dollar, and whether that is known.
    A fork never made spent nothing. A fault from her task that says what it spent (`known`) gives that. Anything else
    counts as the most the task may spend, so the day's cap stays safe."""
    if isinstance(fault, NotForked):
        return (0, 0, 0), True
    if getattr(fault, "known", False):
        return (fault.tokens_in, fault.tokens_out, fault.cost), True
    return (0, 0, round(dollars * MILLION)), False


# argv and seconds, to the exit code and what it printed; a path on the Sprite's own API, a JSON body and seconds
Run = Callable[[Sequence[str], float], tuple[int, bytes]]
Post = Callable[[str, dict, float], tuple[int, bytes]]
# a command whose output is handed over line by line as it comes, as well as whole at the end
Stream = Callable[[Sequence[str], float, Callable[[bytes], None]], tuple[int, bytes]]
STEP_LINE_MAX = 600  # characters of one step line her task writes on stderr
STEPS_MAX = 60  # step lines taken from one task
FLY_ERROR = re.compile(rb'"code":"([a-z_]{1,40})"')


def run_here(argv: Sequence[str], seconds: float) -> tuple[int, bytes]:
    """A command on the main Sprite, with no shell. What it printed on stderr is dropped, as it can echo arguments,
    apart from the word Fly names an error with, kept as `{"fly_error": ...}` when nothing else was printed."""
    try:
        done = subprocess.run(
            list(argv), capture_output=True, timeout=seconds, stdin=subprocess.DEVNULL, check=False
        )
    except subprocess.TimeoutExpired:
        return 124, b""
    except OSError:
        return 127, b""
    if done.returncode and not done.stdout and (m := FLY_ERROR.search(done.stderr)):
        return done.returncode, json.dumps({"fly_error": m[1].decode()}).encode()
    return done.returncode, done.stdout


def stream_here(argv: Sequence[str], seconds: float, each: Callable[[bytes], None]) -> tuple[int, bytes]:
    """As `run_here`, with each line of stdout handed to `each` as it comes. A line `each` can't take is skipped. Out
    of time, the command is stopped and gives 124 with nothing, as `run_here` does; past 4 MB it is stopped too."""
    lines: list[bytes] = []
    late = threading.Event()
    with tempfile.TemporaryFile() as errors:
        try:
            child = subprocess.Popen(
                list(argv), stdout=subprocess.PIPE, stderr=errors, stdin=subprocess.DEVNULL
            )
        except OSError:
            return 127, b""

        def stop() -> None:
            late.set()
            child.kill()

        timer = threading.Timer(seconds, stop)
        timer.start()
        try:
            size = 0
            for line in child.stdout or ():
                size += len(line)
                if size > 4_000_000:
                    child.kill()
                    break
                lines.append(line)
                try:
                    each(line)
                except Exception:  # noqa: BLE001, S112 - a step line is a help, never the answer
                    continue
            code = child.wait()
        finally:
            timer.cancel()
            if child.poll() is None:
                child.kill()
                child.wait()
            if child.stdout is not None:
                child.stdout.close()
        if late.is_set():
            return 124, b""
        errors.seek(0)
        said = errors.read(100_000)
    out = b"".join(lines)
    if code and not out and (m := FLY_ERROR.search(said)):
        return code, json.dumps({"fly_error": m[1].decode()}).encode()
    return code, out


class StepLines:
    """Her task's step lines, from the pieces of stderr a streamed exec hands over, each a JSON object of fixed
    fields, handed to `step` whole. The lines are hers, so untrusted: the caller checks each field."""

    def __init__(self, step: Callable[[dict], None]):
        self._step, self._held, self._taken = step, "", 0

    def __call__(self, line: bytes) -> None:
        piece = _json(line)
        if piece.get("type") != "stderr" or not isinstance(piece.get("data"), str):
            return
        self._held += piece["data"]
        *whole, self._held = self._held.split("\n")
        if len(self._held) > STEP_LINE_MAX:
            self._held = ""
        for text in whole:
            got = _json(text) if len(text) <= STEP_LINE_MAX else {}
            if "step" in got and self._taken < STEPS_MAX:
                self._taken += 1
                self._step(got)


class _Unix(http.client.HTTPConnection):
    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(self.timeout)
        self.sock.connect(SOCKET)


def post_here(path: str, body: dict, seconds: float) -> tuple[int, bytes]:
    """The Sprite's own API, over its socket. sprite-env has no command for a fork, so it is posted here."""
    connection = _Unix("sprite-env", timeout=seconds)
    try:
        connection.request("POST", path, json.dumps(body), {"Content-Type": "application/json"})
        answer = connection.getresponse()
        return answer.status, answer.read(1_000_000)
    except (OSError, http.client.HTTPException):
        return 0, b""
    finally:
        connection.close()


class Rehearsals:
    """`ledger`, a file only the owner's user can open, holds the name of each fork until it is deleted, so a fork a
    killed run left behind, with its task's file, is deleted before the next fork is made."""

    def __init__(
        self,
        settings: RehearsalSettings,
        run: Run = run_here,
        post: Post = post_here,
        ledger: Path | None = None,
        sleep: Callable[[float], None] = time.sleep,
        stream: Stream | None = None,
    ):
        self._settings, self._run, self._post, self._ledger = settings, run, post, ledger
        self._sleep, self._stream = sleep, stream

    def task(
        self,
        task: Task,
        text: str,
        dollars: float,
        seconds: int | None = None,
        step: Callable[[dict], None] | None = None,
    ) -> tuple[int, str]:
        """Runs one of her tasks on a fresh fork: the exit code of `rehearsal TASK FILE` and what it printed. The fork
        is deleted whatever happened. `dollars` is the most the task may spend on Claude, and `seconds`, when given,
        how long it may take instead of the settings' `task_seconds`: a turn of the chat is kept short. `step`, with a
        `stream` given, is handed each step line her task writes as it works (`StepLines`)."""
        if task not in TASKS:
            raise ValueError("an unknown task")
        if not 0 < dollars <= 10:
            raise ValueError("a task's spend is more than 0 and at most $10")
        seconds = self._settings.task_seconds if seconds is None else seconds
        if not 120 <= seconds <= 600:
            raise ValueError("a task takes 120 to 600 seconds")
        packed = base64.b64encode(gzip.compress(text.encode(), mtime=0)).decode()
        pieces = [packed[i : i + PIECE] for i in range(0, len(packed), PIECE)]
        if not 1 <= len(pieces) <= PIECES_MAX:
            raise TooBig("the task's file is larger than a fork can be given")
        self.sweep()
        fork = self._fork(FORK_TRIES)
        self._note(fork, True)
        try:
            return self._task(fork, task, pieces, dollars, seconds, step)
        finally:
            self._delete(fork)
            self._note(fork, False)

    def sweep(self) -> int:
        """Deletes every fork the ledger still names. Raises Unsure, and keeps the name, if one may not be gone."""
        names = self._noted()
        for name in names:
            if not name.startswith(f"{self._settings.starting}-fork-"):
                raise Unsure("the ledger names a Sprite that isn't one of our forks")
            self._delete(name)
            self._note(name, False)
        return len(names)

    def _noted(self) -> list[str]:
        if self._ledger is None or not self._ledger.exists():
            return []
        return [n for n in self._ledger.read_text().split() if n]

    def _note(self, name: str, kept: bool) -> None:
        if self._ledger is None:
            return
        names = [n for n in self._noted() if n != name] + ([name] if kept else [])
        self._ledger.write_text("".join(f"{n}\n" for n in names))

    def _fork(self, tries: int = 1) -> str:
        s = self._settings
        for left in range(tries - 1, -1, -1):
            status, raw = self._post(f"/v1/sprites/{s.starting}/control/fork", {"id": s.checkpoint}, 60)
            # Only Fly's refusal is tried again: with no answer, a fork may have been made all the same
            if status == 200 or not status or not left:
                break
            self._sleep(FORK_PAUSE)
        if status and status != 200:
            raise NotForked(f"the rehearsal couldn't be forked ({status})")
        name = _json(raw).get("sprite_name")
        if not isinstance(name, str):
            raise SpriteError(f"the rehearsal couldn't be forked ({status or 'no answer'})")
        if not NAME.fullmatch(name) or not name.startswith(f"{s.starting}-fork-"):
            raise Unsure("the fork came back with a name that isn't a fork's")
        return name

    def _task(
        self, fork: str, task: str, pieces: list[str], dollars: float, seconds: int, step=None
    ) -> tuple[int, str]:
        s = self._settings
        # On the fork: the pieces put back into the file, then her task on it, with only the model's settings. The
        # limits on time and spend are set after model.env, so it can't raise them. A fresh fork reads its disk slowly
        # one file at a time, so her code's packages are read ahead, many at once, before Python imports them one by
        # one: 0.8 s and then 2.6 s to import, against 6.3 s cold (measured Dec 28). It reads, and changes nothing
        script = (
            'umask 077 && printf %s "$@" | base64 -d | gunzip > "$FILE" && cd "$FOLDER"'
            " && { find venv/lib -type f \\( -name '*.pyc' -o -name '*.so' \\) -print0 2>/dev/null"
            " | xargs -0 -P 64 -n 50 cat > /dev/null 2>&1; true; }"
            " && set -a && . ./model.env && set +a"
            ' && export HINDSENT_MODEL_SECONDS_MAX="$LIMIT_SECONDS" HINDSENT_MODEL_DOLLARS_MAX="$LIMIT_DOLLARS"'
            " && exec ./venv/bin/python -I -c \"import sys; sys.path.insert(0, '.');"
            ' from hindsent.services.rehearsal import main; sys.exit(main(sys.argv[1:]))" "$TASK" "$FILE"'
        )
        argv = [
            "sprite-env", "sprite", "exec", fork, "--timeout-ms", str(seconds * 1000),
            "--max-output-bytes", str(s.answer_bytes_max), "--",
            "/usr/bin/env", f"FOLDER={s.folder}", f"TASK={task}", f"FILE={TASK_FILE}",
            f"LIMIT_SECONDS={seconds - 60}", f"LIMIT_DOLLARS={dollars:.2f}",
            "/bin/sh", "-c", script, "sh", *pieces,
        ]  # fmt: skip
        if step is not None and self._stream is not None:
            code, raw = self._stream(argv, seconds + 30, StepLines(step))
        else:
            code, raw = self._run(argv, seconds + 30)
        answer = exec_answer(raw)
        if code != 0 or answer.get("type") != "exec" or answer.get("name") != fork:
            why = answer.get("fly_error") if isinstance(answer.get("fly_error"), str) else code
            raise SpriteError(f"her task couldn't be run on the fork ({why})")
        if answer.get("truncated") or not isinstance(answer.get("stdout"), str):
            raise SpriteError("her answer came back cut off")
        status = answer.get("exit_status")
        if not isinstance(status, int):
            raise SpriteError("her task's exit code didn't come back")
        return status, answer["stdout"]

    def _delete(self, fork: str) -> None:
        if "-fork-" not in fork or not NAME.fullmatch(fork):  # the starting rehearsal is never deleted
            raise Unsure("refused to delete a Sprite that isn't a fork")
        code, raw = self._run(["sprite-env", "sprite", "destroy", fork], 60)
        if code != 0 or _json(raw).get("type") != "sprite_deleted":
            raise Unsure("a fork may not have been deleted")

    # The main Sprite's own lease

    def keep_awake(self, minutes: int) -> bool:
        if not 1 <= minutes <= 60:
            raise ValueError("a lease is 1 to 60 minutes")
        return self._run(["sprite-env", "keep-awake", "--for", f"{minutes}m"], 30)[0] == 0

    def release(self) -> bool:
        return self._run(["sprite-env", "keep-awake", "--release"], 30)[0] == 0


def exec_answer(raw: bytes | str) -> dict:
    """What `sprite-env sprite exec` answered: its last line, the one object with `exit_status`, `stdout`, `stderr` and
    `truncated`. Streamed, as a task's is, each piece of output comes first on a line of its own; without streaming
    (`--no-stream`) the answer is that one object, but Fly's bridge gives up on it after 40 seconds (502, "bridge
    round trip timed out", measured Dec 28), so a task that thinks longer streams. Anything else is `{}`, or, when
    nothing was printed, the `fly_error` word `run_here` kept."""
    whole = _json(raw)
    if whole.get("type") == "exec" or "fly_error" in whole:
        return whole
    text = raw.decode(errors="replace") if isinstance(raw, bytes) else raw
    lines = [line for line in text.splitlines() if line.strip()]
    last = _json(lines[-1]) if lines else {}
    return last if last.get("type") == "exec" else {}


def _json(raw: bytes | str) -> dict:
    try:
        answer = json.loads(raw)
    except ValueError:
        return {}
    return answer if isinstance(answer, dict) else {}
