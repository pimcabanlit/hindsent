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

Her site shows each of these (services/owner.py, /limits) from owner.db alone, and so this module loads nothing that
reaches a service. `python -m hindsent.services.limits status` prints the day's use; `pause` and `resume` turn the
switch from the main Sprite.
"""

import argparse
import sys
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta

from sqlalchemy import Engine

from hindsent.core.settings import LimitSettings, Settings
from hindsent.domain.receipts import MANILA
from hindsent.infrastructure.db.engine import open_db
from hindsent.infrastructure.db.owner.migrate import owner_db, upgrade_owner
from hindsent.infrastructure.db.owner.repository import Diary, Pauses, refusal
from hindsent.services.trace import pinecone_name, tool_name

MILLION = 1_000_000
HOUR = timedelta(hours=1)
# Her trace's names for each call (services/trace.py, tool_name and Tracer.pinecone). Every Composio action we use is
# GMAIL_ or GOOGLESHEETS_, and "other" is Composio's only (tests/test_limits.py checks both)
COMPOSIO = ("tool_gmail_*", "tool_sheets_*", "tool_other")
PINECONE = ("tool_pinecone_*",)
# The limit that stopped her, as a count of the run's diary line, to the word of her 8 AM note (brief.Trouble)
TROUBLES = {"spend_cap": "spend", "hour_cap": "spend_hour", "composio_day_cap": "calls", "paused": "paused"}


class Paused(Exception):
    """The owner paused her: the run stops before its next step or task."""


class DayCap(Exception):
    """A day's calls to a service are used up: nothing more goes to it until midnight in Manila. The words are ours."""


class ComposioDayCap(DayCap):
    pass


class PineconeDayCap(DayCap):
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


def use(engine: Engine, now: datetime) -> Use:
    diary, start = Diary(engine), day_start(now)
    return Use(
        now,
        diary.cost_since("task", start),
        diary.cost_since("task", now - HOUR),
        diary.tool_calls_since(COMPOSIO, start),
        diary.tool_calls_since(PINECONE, start),
    )


def room(engine: Engine, now: datetime, task_dollars: float, limits: LimitSettings) -> str | None:
    """None when what her tasks spent today and in the last hour leaves room for one more that may cost
    `task_dollars`; otherwise the limit in the way, as a count's name: `spend_cap` for the day's, `hour_cap` for the
    hour's. The day's is named first when both are in the way."""
    diary, need = Diary(engine), round(task_dollars * MILLION)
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
    `refused` counts them, by service."""

    def __init__(
        self, engine: Engine, limits: LimitSettings, clock: Callable[[], datetime] = lambda: datetime.now(UTC)
    ):
        self.engine, self.diary, self.limits, self.clock = engine, Diary(engine), limits, clock
        self.refused: Counter = Counter()

    def left(self, service: str) -> int:
        tools, cap = {
            "composio": (COMPOSIO, self.limits.composio_a_day),
            "pinecone": (PINECONE, self.limits.pinecone_a_day),
        }[service]
        return max(0, cap - self.diary.tool_calls_since(tools, day_start(self.clock())))

    def composio(self, send: Send) -> Send:
        def capped(action: str, body: bytes):
            if self.left("composio") <= 0:
                self.refused["composio"] += 1
                refusal(self.engine, self.clock(), f"tool_{tool_name(action)}", "composio_day_cap")
                raise ComposioDayCap(
                    f"today's {self.limits.composio_a_day} calls to Gmail and Sheets are used"
                )
            return send(action, body)

        return capped

    def pinecone(self, send: Send) -> Send:
        def capped(path: str, content_type: str, body: bytes):
            if self.left("pinecone") <= 0:
                self.refused["pinecone"] += 1
                refusal(self.engine, self.clock(), f"tool_{pinecone_name(path)}", "pinecone_day_cap")
                raise PineconeDayCap(f"today's {self.limits.pinecone_a_day} calls to her memory are used")
            return send(path, content_type, body)

        return capped


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m hindsent.services.limits", description="Her limits and the pause."
    )
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("status", help="the day's use against each limit, and the switch")
    commands.add_parser("pause", help="pauses her daily run until `resume`")
    commands.add_parser("resume", help="sets her daily run working again")
    args = parser.parse_args(argv)
    path = owner_db(Settings().data_dir)
    upgrade_owner(path)
    engine = open_db(path)
    now, limits = datetime.now(UTC), LimitSettings()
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
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as fault:  # noqa: BLE001 - only its kind is printed
        print(f"stopped: {type(fault).__name__}", file=sys.stderr)
        sys.exit(1)
