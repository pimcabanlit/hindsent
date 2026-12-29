"""Her limits, and the owner's pause (build plan, Phase 8, task 4; docs/architecture.md, Limits). On the main Sprite.

Each limit is counted from her diary, so it holds across runs, commands and restarts, and nothing is counted twice:

- **Claude, by the day and by the hour.** What her tasks spent, from the diary's `task` lines: since midnight in
  Manila, and in the last 60 minutes. A task starts only while both leave room for the most it may cost (`room`). A
  task whose spend didn't come back is counted at that most, as before.
- **Composio and Pinecone, by the day.** Her daily run's calls go through `Allowance`, which counts the day's
  `tool_call` lines that her trace wrote for each call to Gmail and Sheets, or to Pinecone, each try included, and
  refuses the next call at the cap without sending it. A refused Composio call stops the run where it is
  (`ComposioDayCap`); with Pinecone refused she works on without her memory, as when it can't be reached
  (`PineconeDayCap`). The worker's calls count in the day too, as her trace has them, but the worker isn't stopped by
  the cap: it does only what the owner asked on her site, an undo included, within each job's own 500 calls.
- **The pause.** Her site can't reach Fly to pause the 7:00 automation, so the owner's switch is a row in owner.db
  (`repository.Pauses`). Her daily run reads it before it does anything, and again before each step and each of her
  tasks: paused, it reads no mail, logs nothing, calls no service and spends nothing more, and the 8 AM note says she
  is paused. What the owner asks on her site still happens, so a yes is applied and an undo still undoes.

The numbers themselves are read again on each check, from one file only root can write (`LiveLimits`, at
`/etc/fleur/limits.json`), so a change counts from her next call, in her daily run, her chat, her worker and her site
alike, with no restart. Each number the file leaves out comes from `LimitSettings`: the environment, then the code. The
file is trusted only while root owns it and its folder and neither is open to others' writes, and only while it
passes the same check as `LimitSettings` (its ceilings included); otherwise every number comes from `LimitSettings`,
and `status` and her limits page say so. Her site runs as `sprite` with no new privileges, so nothing it does, and
nothing a fork hands in, can raise a limit.

Her site shows each of these (services/owner.py, /limits) from owner.db alone, and so this module loads nothing that
reaches a service. `python -m hindsent.services.limits status` prints the day's use; `pause` and `resume` turn the
switch from the main Sprite; `set NAME VALUE` and `unset NAME`, run as root, change the file.
"""

import argparse
import json
import math
import os
import stat
import sys
import tempfile
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta
from pathlib import Path

from pydantic import ValidationError
from sqlalchemy import Engine

from hindsent.core.settings import LimitSettings, Settings
from hindsent.domain.receipts import MANILA
from hindsent.infrastructure.db.engine import open_db
from hindsent.infrastructure.db.owner.migrate import owner_db, upgrade_owner
from hindsent.infrastructure.db.owner.repository import Diary, Pauses, refusal
from hindsent.services.trace import agentmail_name, pinecone_name, tool_name

MILLION = 1_000_000
HOUR = timedelta(hours=1)
# Her trace's names for each call (services/trace.py, tool_name and Tracer.pinecone). Every Composio action we use is
# GMAIL_ or GOOGLESHEETS_, and "other" is Composio's only (tests/test_limits.py checks both)
COMPOSIO = ("tool_gmail_*", "tool_sheets_*", "tool_other")
PINECONE = ("tool_pinecone_*",)
AGENTMAIL = ("tool_agentmail_*",)
# The limit that stopped her, as a count of the run's diary line, to the word of her 8 AM note (brief.Trouble)
TROUBLES = {"spend_cap": "spend", "hour_cap": "spend_hour", "composio_day_cap": "calls",
            "agentmail_day_cap": "calls", "paused": "paused"}  # fmt: skip


# The one file that sets her limits while she runs, and the most of it that is read
LIMITS_FILE = Path("/etc/fleur/limits.json")
FILE_BYTES = 4096
NAMES = tuple(LimitSettings.model_fields)


@dataclass(frozen=True)
class Read:
    """Her limits as one look at the file found them. `source` is `file` when the file set at least one number,
    `code` when there is no file (or it sets none), and `refused` when a file is there but isn't trusted or doesn't
    pass the check, `why` saying which, in our own words. `at` is when the file was last written."""

    limits: LimitSettings
    source: str
    why: str | None = None
    at: datetime | None = None


class LiveLimits:
    """Her limits, read again from `path` each time they are asked for. `owner` is the user who must own the file and
    its folder: root on her Sprite, the test's own user in a test."""

    def __init__(self, path: Path = LIMITS_FILE, owner: int = 0):
        self.path, self.owner = path, owner

    def read(self) -> Read:
        try:
            folder = os.stat(self.path.parent)
            fd = os.open(self.path, os.O_RDONLY | os.O_NOFOLLOW)
        except FileNotFoundError:
            return Read(LimitSettings(), "code")
        except OSError as fault:
            return Read(LimitSettings(), "refused", f"unreadable ({type(fault).__name__})")
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode):
                return Read(LimitSettings(), "refused", "not a plain file")
            for what, held in (("the folder", folder), ("the file", info)):
                if held.st_uid != self.owner or held.st_mode & (stat.S_IWGRP | stat.S_IWOTH):
                    return Read(LimitSettings(), "refused", f"{what} isn't root's alone")
            raw = os.read(fd, FILE_BYTES + 1)
        finally:
            os.close(fd)
        at = datetime.fromtimestamp(info.st_mtime, UTC)
        if len(raw) > FILE_BYTES:
            return Read(LimitSettings(), "refused", "too long", at)
        try:
            given = parse(raw)
            limits = LimitSettings(**given)
        except ValueError as fault:  # a ValidationError is one, and so is bad JSON
            return Read(LimitSettings(), "refused", _why(fault), at)
        return Read(limits, "file" if given else "code", None, at)

    def now(self) -> LimitSettings:
        return self.read().limits


class BadFile(ValueError):
    """The file isn't one of her limits as `parse` reads them. The words are ours."""


def parse(raw: bytes) -> dict:
    """The file's numbers: a JSON object of `LimitSettings`' own names, each a plain number. Anything else is refused,
    so a slip of a name never leaves a limit as it was without a word."""
    given = json.loads(raw.decode("utf-8"))
    if not isinstance(given, dict):
        raise BadFile("not an object")
    for name, value in given.items():
        if name not in NAMES:
            raise BadFile(f"unknown name {name[:40]!r}")
        if isinstance(value, bool) or not isinstance(value, int | float) or not math.isfinite(value):
            raise BadFile(f"{name} isn't a number")
    return given


def _why(fault: Exception) -> str:
    if isinstance(fault, ValidationError):
        return "outside its bounds: " + ", ".join(str(e["loc"][0]) for e in fault.errors())
    if isinstance(fault, UnicodeDecodeError | json.JSONDecodeError):
        return "not JSON"
    return str(fault)[:80]


Limits = LimitSettings | LiveLimits


def current(limits: Limits) -> LimitSettings:
    """The numbers to check against now: fixed ones as given, live ones read again."""
    return limits.now() if isinstance(limits, LiveLimits) else limits


def write(path: Path, given: dict) -> None:
    """Writes the file whole, after the same check as a read, so her limits are never read half-written. Root only,
    as only root can write its folder; the folder is made, root's alone, when it isn't there."""
    LimitSettings(**parse(json.dumps(given).encode()))  # refuses before anything is written
    path.parent.mkdir(mode=0o755, parents=True, exist_ok=True)
    fd, temp = tempfile.mkstemp(dir=path.parent, prefix=".limits-")
    try:
        with os.fdopen(fd, "w") as out:
            json.dump(given, out, indent=1, sort_keys=True)
            out.write("\n")
            out.flush()
            os.fsync(out.fileno())
        os.chmod(temp, 0o644)
        os.replace(temp, path)
    except BaseException:
        Path(temp).unlink(missing_ok=True)
        raise


class Paused(Exception):
    """The owner paused her: the run stops before its next step or task."""


class DayCap(Exception):
    """A day's calls to a service are used up: nothing more goes to it until midnight in Manila. The words are ours."""


class ComposioDayCap(DayCap):
    pass


class PineconeDayCap(DayCap):
    pass


class AgentMailDayCap(DayCap):
    pass


def day_start(now: datetime) -> datetime:
    """Midnight in Manila, on the day `now` falls in."""
    if now.tzinfo is None:
        raise ValueError("a time without a time zone")
    return datetime.combine(now.astimezone(MANILA).date(), time(0), MANILA)


@dataclass(frozen=True)
class Use:
    """What her work used, counted from the diary at `at`: dollars in millionths."""

    at: datetime
    spent_today: int
    spent_this_hour: int
    composio_today: int
    pinecone_today: int
    agentmail_today: int = 0


def use(engine: Engine, now: datetime) -> Use:
    diary, start = Diary(engine), day_start(now)
    return Use(
        now,
        diary.cost_since("task", start),
        diary.cost_since("task", now - HOUR),
        diary.tool_calls_since(COMPOSIO, start),
        diary.tool_calls_since(PINECONE, start),
        diary.tool_calls_since(AGENTMAIL, start),
    )


def room(engine: Engine, now: datetime, task_dollars: float, limits: Limits) -> str | None:
    """None when what her tasks spent today and in the last hour leaves room for one more that may cost
    `task_dollars`; otherwise the limit in the way, as a count's name: `spend_cap` for the day's, `hour_cap` for the
    hour's. The day's is named first when both are in the way. Live limits are read again for each check."""
    diary, need, limits = Diary(engine), round(task_dollars * MILLION), current(limits)
    if diary.cost_since("task", day_start(now)) + need > round(limits.dollars_a_day * MILLION):
        return "spend_cap"
    if diary.cost_since("task", now - HOUR) + need > round(limits.dollars_an_hour * MILLION):
        return "hour_cap"
    return None


def paused(engine: Engine) -> bool:
    return Pauses(engine).now().paused


Send = Callable[..., tuple]


class Allowance:
    """Her day's calls to Composio and to Pinecone, each checked against its cap before it is sent. Wrap the traced
    gateway (`allowance.composio(trace.composio(gateway))`), so each call that goes has its line, and the count is the
    trace's. Each call held back has a `refusal` line, with the call's name and the cap as why, under the run's job;
    `refused` counts them, by service. Live limits are read again before each call."""

    def __init__(
        self, engine: Engine, limits: Limits, clock: Callable[[], datetime] = lambda: datetime.now(UTC)
    ):
        self.engine, self.diary, self.limits, self.clock = engine, Diary(engine), limits, clock
        self.refused: Counter = Counter()

    def cap(self, service: str) -> int:
        limits = current(self.limits)
        return {
            "composio": limits.composio_a_day,
            "pinecone": limits.pinecone_a_day,
            "agentmail": limits.agentmail_a_day,
        }[service]

    def left(self, service: str) -> int:
        tools = {"composio": COMPOSIO, "pinecone": PINECONE, "agentmail": AGENTMAIL}[service]
        return max(0, self.cap(service) - self.diary.tool_calls_since(tools, day_start(self.clock())))

    def composio(self, send: Send) -> Send:
        def capped(action: str, body: bytes):
            if self.left("composio") <= 0:
                self.refused["composio"] += 1
                refusal(self.engine, self.clock(), f"tool_{tool_name(action)}", "composio_day_cap")
                raise ComposioDayCap(f"today's {self.cap('composio')} calls to Gmail and Sheets are used")
            return send(action, body)

        return capped

    def pinecone(self, send: Send) -> Send:
        def capped(path: str, content_type: str, body: bytes):
            if self.left("pinecone") <= 0:
                self.refused["pinecone"] += 1
                refusal(self.engine, self.clock(), f"tool_{pinecone_name(path)}", "pinecone_day_cap")
                raise PineconeDayCap(f"today's {self.cap('pinecone')} calls to her memory are used")
            return send(path, content_type, body)

        return capped

    def agentmail(self, ask: Callable[[str, str], tuple]) -> Callable[[str, str], tuple]:
        def capped(method: str, path: str):
            if self.left("agentmail") <= 0:
                self.refused["agentmail"] += 1
                refusal(
                    self.engine, self.clock(), f"tool_{agentmail_name(method, path)}", "agentmail_day_cap"
                )
                raise AgentMailDayCap(f"today's {self.cap('agentmail')} calls to her inbox are used")
            return ask(method, path)

        return capped


def main(argv: list[str] | None = None, live: LiveLimits | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m hindsent.services.limits", description="Her limits and the pause."
    )
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser(
        "status", help="the day's use against each limit, where each limit comes from, and the switch"
    )
    commands.add_parser("pause", help="pauses her daily run until `resume`")
    commands.add_parser("resume", help="sets her daily run working again")
    setting = commands.add_parser("set", help=f"as root: sets one limit in {LIMITS_FILE}, from her next call")
    setting.add_argument("name", choices=NAMES)
    setting.add_argument("value")
    unsetting = commands.add_parser(
        "unset", help="as root: takes one limit out of the file, back to the code's"
    )
    unsetting.add_argument("name", choices=NAMES)
    args = parser.parse_args(argv)
    live = live or LiveLimits()
    if args.command in ("set", "unset"):
        return _change(live, args)
    path = owner_db(Settings().data_dir)
    upgrade_owner(path)
    engine = open_db(path)
    now, found = datetime.now(UTC), live.read()
    limits = found.limits
    if args.command in ("pause", "resume"):
        turned = Pauses(engine).turn(args.command == "pause", "command", now)
        print(("paused" if args.command == "pause" else "working") + ("" if turned else ", as it was"))
        return 0
    used, switch = use(engine, now), Pauses(engine).now()
    print("paused" if switch.paused else "working", "" if switch.at is None else switch.at.isoformat())
    print(f"claude today {used.spent_today / MILLION:.2f} of {limits.dollars_a_day:.2f} dollars")
    print(f"claude last hour {used.spent_this_hour / MILLION:.2f} of {limits.dollars_an_hour:.2f} dollars")
    print(f"composio today {used.composio_today} of {limits.composio_a_day} calls")
    print(f"pinecone today {used.pinecone_today} of {limits.pinecone_a_day} calls")
    print(f"agentmail today {used.agentmail_today} of {limits.agentmail_a_day} calls")
    print(_source(live, found))
    return 0


def _source(live: LiveLimits, found: Read) -> str:
    at = "" if found.at is None else f", written {found.at.isoformat(timespec='seconds')}"
    if found.source == "refused":
        return f"limits from the environment and code: {live.path} refused, {found.why}{at}"
    if found.source == "file":
        return f"limits from {live.path}{at}, the rest from the environment and code"
    return f"limits from the environment and code; {live.path} sets none"


def _change(live: LiveLimits, args) -> int:
    found = live.read()
    if found.source == "refused":
        print(f"stopped: {live.path} is refused ({found.why}); put it right by hand first", file=sys.stderr)
        return 1
    given = {}
    if found.source == "file":
        given = parse(live.path.read_bytes())
    before = getattr(found.limits, args.name)
    try:
        if args.command == "set":
            kind = LimitSettings.model_fields[args.name].annotation
            given[args.name] = int(args.value) if kind is int else float(args.value)
        else:
            given.pop(args.name, None)
        write(live.path, given)
    except ValueError as fault:  # a pydantic ValidationError is one too
        print(f"stopped: {_why(fault)}; nothing changed", file=sys.stderr)
        return 1
    except PermissionError:
        print(f"stopped: only root can write {live.path}; nothing changed", file=sys.stderr)
        return 1
    after = live.read()
    if after.source == "refused":
        print(f"stopped: written, but now refused ({after.why})", file=sys.stderr)
        return 1
    print(f"{args.name} {before} to {getattr(after.limits, args.name)}, from her next call")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as fault:  # noqa: BLE001 - only its kind is printed
        print(f"stopped: {type(fault).__name__}", file=sys.stderr)
        sys.exit(1)
