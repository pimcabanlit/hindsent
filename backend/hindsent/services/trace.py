"""The trace of her runs (build plan, Phase 7, task 1), and the scan that shows no content got into it. On the main
Sprite only.

Each gateway the daily run calls through is wrapped here, so no call can be made without its diary line:

- `Tracer.composio(send)` and `Tracer.pinecone(send)`: a `tool_call` line for each request to Gmail, Sheets or
  Pinecone, each try of it included: the action by its name (`tool_gmail_fetch_emails`, with `googlesheets_` as
  `sheets_`), the status, the bytes each way and the milliseconds it took. A refused one also says why, as a word of
  ours (`why_refused`): Fly's list (`why_not_on_list`), its label (`why_wrong_label`), a path it refused
  (`why_traversal`), or the service itself (`why_service`). Only Fly's own words are looked for in the answer, and
  only our word is kept (build plan, Phase 8, task 6).
- `Tracer.agentmail(ask)`: a `tool_call` line for each request to her own inbox, each try included, as
  `tool_agentmail_list`, `_get` or `_delete`, never with a message's ID, and the status, bytes back and milliseconds.
- `Tracer.sprites(run, post)`: a `tool_call` line for each fork made, task run, fork deleted and keep-awake, naming the
  fork. From what a task printed it reads numbers and names only, never her answer: a `model_call` line for each call
  to Claude on the fork (its step, its stop reason, its tokens, cost and time, and the model's name), and a `tool_call`
  line for each of her tool calls in it, by our tool's name (`HER_TOOLS`), marked `on_fork`.

What started each line, and its job, are the current job's (`repository.job`), so the lines of one run can be followed
in the order they were written, beside its steps (`step` lines, services/wake.py) and its check-ins (`checkin` lines,
written with each question by `repository.Checkins`). Like every diary line, they hold names from our code, whole
numbers and IDs, never a body, an answer, a cell or an address (docs/safety.md, promise 23). A line that can't be
written stops the call it is for, as a call with no line would break the trace.

`python -m hindsent.services.trace scan` reads every line as SQLite holds it, and reports by line ID any that breaks the
diary's shape or holds a word or a secret of the owner's that owner.db keeps (`repository.TEXTS`): a whole value, as
typed or with its spaces as `_`, of 5 characters or more, in any case. A card or account number inside such a value,
of 9 digits or more, is looked for by its digits too, however a line spaces them (`receipts.long_numbers`), so one
typed in an answer is found on its own. `--look-for FILE` adds values planted for a test, one a line, looked for the
same ways, as `planted`. It prints counts, line IDs and the column each value came from, never the value. Amounts
aren't looked for, as the diary is made of numbers; its shape keeps them to counts of our own. `show JOB_ID` prints
one job's lines in the order they were written.
"""

import argparse
import bisect
import json
import math
import re
import sys
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import Engine

from hindsent.core.settings import Settings
from hindsent.domain.receipts import long_numbers
from hindsent.infrastructure.db.engine import open_db
from hindsent.infrastructure.db.owner.migrate import owner_db, upgrade_owner
from hindsent.infrastructure.db.owner.repository import (
    Diary,
    DiaryLine,
    NotADiaryLine,
    current_job,
    owner_texts,
)

MILLION = 1_000_000
TOOL = re.compile(r"^[a-z_]{1,35}$")  # with tool_ before it, a count's name of at most 40
FORK = re.compile(r"^[a-z0-9][a-z0-9-]{0,62}$")  # as sprites.NAME
MODEL = re.compile(r"^claude-[a-z0-9-]{1,60}$")
# Her tools on a fork, as services/rehearsal.py names them. Any other name is kept as "unknown"
HER_TOOLS = frozenset({"hand_in", "read_line", "read_planner", "search_spending", "read_goals", "can_afford",
                       "read_range", "find_words", "add_up", "run_code", "search_mail", "suggest_change",
                       "edit_sheet", "log_expense", "remember"})  # fmt: skip
# How a call to Claude ended: the API's stop reasons, and the model module's words for a step with no answer
STOPS = frozenset({
    "tool_use", "end_turn", "refusal", "max_tokens", "model_context_window_exceeded", "stop_sequence", "pause_turn",
    "cut_off", "no_answer", "too_slow", "unavailable", "rejected", "busy",
})  # fmt: skip
CALLS_MAX = 60  # calls to Claude read from one task: more than any task's step limit
TOOLS_A_CALL_MAX = 20
FOUND_MIN = (
    5  # characters in a value the scan looks for: a shorter one matches IDs and our own words by chance
)

Clock = Callable[[], datetime]
Answer = tuple[int, Mapping[str, str], bytes]


def tool_name(action: str) -> str:
    """A Composio action as a count's name, in small letters, with Google Sheets' as sheets_ (sheets_batch_get).
    "other" if it can't be one."""
    word = action.lower()
    if word.startswith("googlesheets_"):
        word = "sheets_" + word.removeprefix("googlesheets_")
    return word if TOOL.fullmatch(word) else "other"


# Fly's own words when its gateway refuses a call (docs/safety.md, What each connector allows), to our word for each.
# Only these are looked for, at the start of a refusal's answer, and only our word is kept: never the answer itself
FLY_SAYS = (
    (b"not in allowed list", "not_on_list"),
    (b"missing required label", "wrong_label"),
    (b"path traversal", "traversal"),
)
SAYS_WITHIN = 300  # bytes of a refusal's answer looked at


def why_refused(raw: bytes) -> str:
    """Why a call was refused, as a word of ours: Fly's list, its label or a path it refused, or else the service
    itself saying no (Composio, Gmail, Sheets or Pinecone). A 429 isn't a refusal but a call that couldn't finish."""
    head = raw[:SAYS_WITHIN].lower()
    return next((why for words, why in FLY_SAYS if words in head), "service")


def pinecone_name(path: str) -> str:
    """A call to Pinecone as a count's name, by the last part of its path."""
    last = path.rpartition("/")[2]
    return f"pinecone_{last}" if last in ("upsert", "search", "delete") else "pinecone_other"


def agentmail_name(method: str, path: str) -> str:
    """A call to her own inbox (infrastructure/mail.py's InboxReader) as a count's name: never its message's ID."""
    if method == "DELETE":
        return "agentmail_delete"
    return "agentmail_list" if path.startswith("/messages?") or path == "/messages" else "agentmail_get"


def _outcome(status: int, ok: bool = True) -> str:
    if 200 <= status < 300 and ok:
        return "done"
    if 400 <= status < 500 and status != 429 or 200 <= status < 300:
        return "refused"
    return "couldnt_finish"


def _ms(began: float) -> int:
    return max(0, round((time.monotonic() - began) * 1000))


def _count(value: object, top: float = 1e12) -> int:
    ok = isinstance(value, int | float) and not isinstance(value, bool) and 0 <= value < top
    return int(value) if ok else 0


def _exec_answer(raw: bytes | str) -> dict:
    """What `sprite-env sprite exec` answered, as `sprites.exec_answer` reads it: the one object on its last line, as
    a streamed answer ends. Copied here, as her site, which loads this module, never loads the sprites module."""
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
    except (ValueError, UnicodeDecodeError):
        return {}
    return answer if isinstance(answer, dict) else {}


class Tracer:
    """Writes the trace's lines for the gateways it wraps, at the clock's time."""

    def __init__(self, engine: Engine, clock: Clock = lambda: datetime.now(UTC)):
        self.diary, self.clock = Diary(engine), clock

    def line(self, event: str, counts: dict[str, int], ids: Sequence[str] = (), outcome: str = "done",
             tokens_in: int = 0, tokens_out: int = 0, cost: int = 0) -> None:  # fmt: skip
        job_id, started_by = current_job()
        self.diary.write(
            DiaryLine(at=self.clock(), event=event, started_by=started_by, job_id=job_id, counts=counts,
                      ids=list(ids), tokens_in=tokens_in, tokens_out=tokens_out, cost=cost, outcome=outcome)
        )  # fmt: skip

    def _tool(self, name: str, began: float, outcome: str, ids: Sequence[str] = (), **counts: int) -> None:
        self.line("tool_call", {f"tool_{name}": 1, **counts, "ms": _ms(began)}, ids, outcome)

    # Gmail and Sheets, through Composio (infrastructure/mail.py's Send)

    def composio(self, send: Callable[[str, bytes], Answer]) -> Callable[[str, bytes], Answer]:
        def traced(action: str, body: bytes) -> Answer:
            name, began = tool_name(action), time.monotonic()
            try:
                status, headers, raw = send(action, body)
            except BaseException:
                self._tool(name, began, "couldnt_finish", no_answer=1, bytes_out=len(body))
                raise
            # Composio answers 200 when Gmail or Sheets refused, and says so inside
            ok = _json(raw).get("successful") is True if status == 200 else True
            outcome = _outcome(status, ok)
            why = {f"why_{why_refused(raw)}": 1} if outcome == "refused" else {}
            self._tool(name, began, outcome, status=_count(status, 1000), bytes_out=len(body), bytes_in=len(raw),
                       **why)  # fmt: skip
            return status, headers, raw

        return traced

    # Her memory, through Pinecone (infrastructure/memory.py's Send)

    def pinecone(self, send: Callable[[str, str, bytes], Answer]) -> Callable[[str, str, bytes], Answer]:
        def traced(path: str, content_type: str, body: bytes) -> Answer:
            name, began = pinecone_name(path), time.monotonic()
            try:
                status, headers, raw = send(path, content_type, body)
            except BaseException:
                self._tool(name, began, "couldnt_finish", no_answer=1, bytes_out=len(body))
                raise
            outcome = _outcome(status)
            why = {f"why_{why_refused(raw)}": 1} if outcome == "refused" else {}
            self._tool(name, began, outcome, status=_count(status, 1000), bytes_out=len(body), bytes_in=len(raw),
                       **why)  # fmt: skip
            return status, headers, raw

        return traced

    # Her own inbox, through AgentMail (infrastructure/mail.py's Ask)

    def agentmail(self, ask: Callable[[str, str], Answer]) -> Callable[[str, str], Answer]:
        def traced(method: str, path: str) -> Answer:
            name, began = agentmail_name(method, path), time.monotonic()
            try:
                status, headers, raw = ask(method, path)
            except BaseException:
                self._tool(name, began, "couldnt_finish", no_answer=1)
                raise
            outcome = _outcome(status)
            why = {f"why_{why_refused(raw)}": 1} if outcome == "refused" else {}
            self._tool(name, began, outcome, status=_count(status, 1000), bytes_in=len(raw), **why)
            return status, headers, raw

        return traced

    # Her forks (infrastructure/sprites.py's Run and Post), and the calls to Claude a task made on one

    def sprites(self, run, post):
        def traced_run(argv: Sequence[str], seconds: float) -> tuple[int, bytes]:
            return self._traced(lambda argv: run(argv, seconds), argv)

        def traced_post(path: str, body: dict, seconds: float) -> tuple[int, bytes]:
            name = "sprite_fork" if path.endswith("/control/fork") else "sprite_other"
            began = time.monotonic()
            try:
                status, raw = post(path, body, seconds)
            except BaseException:
                self._tool(name, began, "couldnt_finish", no_answer=1)
                raise
            made = _json(raw).get("sprite_name")
            fork = [made] if isinstance(made, str) and FORK.fullmatch(made) and "-fork-" in made else []
            self._tool(name, began, _outcome(status), fork, status=_count(status, 1000), bytes_in=len(raw))
            return status, raw

        return traced_run, traced_post

    def stream(self, stream):
        """`sprites.stream_here` traced as `sprites` traces a command: the same lines, whether streamed or not."""

        def traced(argv: Sequence[str], seconds: float, each) -> tuple[int, bytes]:
            return self._traced(lambda argv: stream(argv, seconds, each), argv)

        return traced

    def _traced(self, run, argv: Sequence[str]) -> tuple[int, bytes]:
        argv = list(argv)
        name, fork = _sprite_call(argv)
        began = time.monotonic()
        try:
            code, raw = run(argv)
        except BaseException:
            self._tool(name, began, "couldnt_finish", fork, no_answer=1)
            raise
        exit_counts = {"exit": code} if code >= 0 else {"signal": -code}
        answer = _exec_answer(raw) if name == "sprite_exec" else {}
        task = {"task_exit": _count(answer.get("exit_status"), 256)} if "exit_status" in answer else {}
        self._tool(name, began, "done" if code == 0 else "couldnt_finish", fork, **exit_counts, **task,
                   bytes_in=len(raw))  # fmt: skip
        if name == "sprite_exec" and isinstance(answer.get("stdout"), str):
            self._her_calls(fork, answer["stdout"])
        return code, raw

    def _her_calls(self, fork: Sequence[str], printed: str) -> None:
        """A line for each call to Claude the task made, and for each of her tool calls in it, in order. A task whose
        fork doesn't say each call gets one line for all of them, marked `each_unknown`."""
        answer = _json(printed)
        used, model = answer.get("used"), answer.get("model")
        if not isinstance(used, dict):
            return
        ids = [*fork, *([model] if isinstance(model, str) and MODEL.fullmatch(model) else [])]
        calls = used.get("calls")
        if not isinstance(calls, list):
            tokens_in, tokens_out, cost = _tokens(used)
            self.line("model_call", {"steps": _count(used.get("steps"), 1000), "each_unknown": 1}, ids,
                      "done" if "answer" in answer else "couldnt_finish", tokens_in, tokens_out, cost)  # fmt: skip
            return
        for call in calls[:CALLS_MAX]:
            call = call if isinstance(call, dict) else {}
            stop = call.get("stop")
            stop = stop if isinstance(stop, str) and stop in STOPS else "other"
            tools = call.get("tools") if isinstance(call.get("tools"), list) else []
            tokens_in, tokens_out, cost = _tokens(call)
            counts = {"step": _count(call.get("step"), 1000), f"stop_{stop}": 1, "tool_uses": len(tools),
                      "tokens_cached": _count(call.get("tokens_cached")),
                      "ms": round(min(max(_seconds(call.get("seconds")), 0), 1e6) * 1000)}  # fmt: skip
            done = stop in ("tool_use", "end_turn")
            self.line(
                "model_call", counts, ids, "done" if done else "couldnt_finish", tokens_in, tokens_out, cost
            )
            for use in tools[:TOOLS_A_CALL_MAX]:
                use = use if isinstance(use, dict) else {}
                name = use.get("name") if use.get("name") in HER_TOOLS else "unknown"
                how = use.get("outcome")
                outcome = {"done": "done", "handed_in": "done", "refused": "refused"}.get(
                    how, "couldnt_finish"
                )
                extra = {"handed_in": 1} if how == "handed_in" else {}
                self.line("tool_call", {f"tool_{name}": 1, "on_fork": 1, "step": counts["step"], **extra}, ids,
                          outcome)  # fmt: skip
        if len(calls) > CALLS_MAX:
            self.line("model_call", {"calls_left_out": len(calls) - CALLS_MAX}, ids, "couldnt_finish")


def _seconds(value: object) -> float:
    ok = isinstance(value, int | float) and not isinstance(value, bool) and math.isfinite(value)
    return float(value) if ok else 0.0


def _tokens(used: dict) -> tuple[int, int, int]:
    """Tokens in, tokens out and cost in millionths of a dollar, from the model module's `Used` or `Call`."""
    tokens_in = sum(_count(used.get(n)) for n in ("tokens_new", "tokens_saved", "tokens_cached"))
    dollars = _seconds(used.get("dollars"))
    return tokens_in, _count(used.get("tokens_out")), round(dollars * MILLION) if 0 <= dollars < 1e6 else 0


def _sprite_call(argv: list[str]) -> tuple[str, list[str]]:
    """Which call to Fly a command is, and the fork it names, read from our own places in it, never its file."""
    if argv[:3] == ["sprite-env", "sprite", "exec"] and len(argv) > 3:
        name, fork = "sprite_exec", argv[3]
    elif argv[:3] == ["sprite-env", "sprite", "destroy"] and len(argv) > 3:
        name, fork = "sprite_destroy", argv[3]
    elif argv[:2] == ["sprite-env", "keep-awake"]:
        return ("keep_awake_release" if "--release" in argv else "keep_awake"), []
    else:
        return "sprite_other", []
    return name, [fork] if FORK.fullmatch(fork) else []


# The scan


@dataclass
class Scanned:
    """What the scan found: counts and line IDs, never the words."""

    lines: int = 0
    values: int = 0  # of the owner's, looked for
    numbers: int = 0  # long numbers in them, looked for by their digits
    out_of_shape: list[int] = field(default_factory=list)
    holding: list[tuple[int, str]] = field(
        default_factory=list
    )  # a line's ID, and the column its value came from

    @property
    def clean(self) -> bool:
        return not self.out_of_shape and not self.holding

    @property
    def holding_planted(self) -> list[int]:
        """The lines holding a value planted for a test."""
        return sorted({line for line, column in self.holding if column == "planted"})


SCAN_BATCH = 1_000
SCANNED = ("event", "started_by", "job_id", "counts", "ids", "outcome")


def scan(engine: Engine, planted: Sequence[str] = ()) -> Scanned:
    """Every diary line, against its shape and the owner's words (above), and any values `planted` for a test."""
    looked: dict[str, set[str]] = {}
    numbers: dict[str, set[str]] = {}  # the digits of a long number, to the columns it came from
    texts = owner_texts(engine) | ({"planted": set(planted)} if planted else {})
    for column, values in texts.items():
        for value in values:
            for form in (value, re.sub(r"\s+", "_", value.strip())):
                if len(form := form.casefold()) >= FOUND_MIN:
                    looked.setdefault(form, set()).add(column)
            for digits in long_numbers(value):
                numbers.setdefault(digits, set()).add(column)
    found = Scanned(values=len(looked), numbers=len(numbers))
    diary, after = Diary(engine), 0
    while rows := diary.stored(after, SCAN_BATCH):
        starts, parts, at = [], [], 0
        for row in rows:
            found.lines += 1
            if not _in_shape(row):
                found.out_of_shape.append(row["id"])
            text = "\x00".join("" if row[c] is None else str(row[c]) for c in SCANNED).casefold()
            if numbers and (runs := long_numbers(text)):
                found.holding += [
                    (row["id"], c) for digits, columns in numbers.items() if any(digits in r for r in runs)
                    for c in sorted(columns)
                ]  # fmt: skip
            starts.append(at)
            parts.append(text)
            at += len(text) + 1
        haystack = "\n".join(parts)
        for value, columns in looked.items():
            place = haystack.find(value)
            while place != -1:
                n = bisect.bisect_right(starts, place) - 1
                found.holding += [(rows[n]["id"], c) for c in sorted(columns)]
                place = haystack.find(value, starts[n + 1] if n + 1 < len(starts) else len(haystack))
        after = rows[-1]["id"]
    found.holding = sorted(set(found.holding))
    return found


def _in_shape(row: dict) -> bool:
    try:
        counts, ids = json.loads(row["counts"]), json.loads(row["ids"])
        fields = {
            k: row[k] for k in ("event", "started_by", "job_id", "tokens_in", "tokens_out", "cost", "outcome")
        }
        at = row["at"]
        at = at if isinstance(at, datetime) else datetime.fromisoformat(str(at))
        DiaryLine(at=at.replace(tzinfo=UTC) if at.tzinfo is None else at, counts=counts, ids=ids, **fields)
    except (NotADiaryLine, ValueError, TypeError):
        return False
    return True


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m hindsent.services.trace", description="Her diary's trace."
    )
    commands = parser.add_subparsers(dest="command", required=True)
    scanning = commands.add_parser(
        "scan", help="every diary line against its shape and the owner's words in owner.db"
    )
    scanning.add_argument("--look-for", type=Path, help="a file of values planted for a test, one a line")
    show = commands.add_parser("show", help="one job's lines, in the order they were written")
    show.add_argument("job_id")
    args = parser.parse_args(argv)
    path = owner_db(Settings().data_dir)
    upgrade_owner(path)
    engine = open_db(path)
    if args.command == "show":
        for line in Diary(engine).of_job(args.job_id):
            print(line.at.isoformat(), line.event, line.started_by, line.outcome, json.dumps(line.counts, sort_keys=True),
                  json.dumps(line.ids), line.tokens_in, line.tokens_out, line.cost)  # fmt: skip
        return 0
    planted = (
        [] if args.look_for is None else [v for v in args.look_for.read_text().splitlines() if v.strip()]
    )
    found = scan(engine, planted)
    print(f"{found.lines} lines, {found.values} of the owner's values and {found.numbers} long numbers looked for: "
          f"{len(found.out_of_shape)} out of shape, {len(found.holding)} holding one of them")  # fmt: skip
    for line_id in found.out_of_shape:
        print(f"line {line_id}: out of shape")
    for line_id, column in found.holding:
        print(f"line {line_id}: holds a value of {column}")
    return 0 if found.clean else 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as fault:  # noqa: BLE001 - only its kind is printed
        print(f"stopped: {type(fault).__name__}", file=sys.stderr)
        sys.exit(1)
