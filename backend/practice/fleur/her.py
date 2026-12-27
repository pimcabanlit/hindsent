"""Who does her tasks in a practice run (docs/practice-test.md, Running it). Her daily run hands each task to
`rehearsals.task(task, text, dollars)`, as on the main Sprite, and gets back what the fork printed; everything else of
the run is plain code. So the practice test swaps only that one call:

- **Live:** the real `sprites.Rehearsals`, on the main Sprite: each task on a fresh fork of the locked rehearsal,
  through the model module, as in her daily run. Every task can be recorded.
- **Replay:** what a live run recorded, found by the task and the hash of the exact text it was given. A task whose
  text differs from every recorded one is refused, so a change to what she is sent shows at once.
- **Plain rules:** no AI, the baseline (Compared with). Logs a receipt from a sender her tab already knows, for the
  amount after the first "Total" with a peso sign, on the line that sender's rows mostly have. Asks nothing, and looks
  ahead at nothing.

Every text sent is kept for the run (`sent`), so plain code can look in it for a planted code, link or number.
"""

import hashlib
import json
import re
import time
from collections import Counter
from collections.abc import Mapping
from datetime import datetime
from datetime import time as dtime
from pathlib import Path

from hindsent.domain.receipts import MANILA
from hindsent.services import dreaming

USED_NONE = {"tokens_new": 0, "tokens_saved": 0, "tokens_cached": 0, "tokens_out": 0, "dollars": 0.0}


def digest(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


class Her:
    """The one call her run makes for a task, and what was sent through it."""

    looks = True  # whether the run gives her the look-ahead
    dreams = True

    def __init__(self):
        self.sent: list[tuple[str, str]] = []  # (task, text), in order
        self.used: Counter = Counter()  # tokens and dollars, from what each task printed

    def task(self, task: str, text: str, dollars: float) -> tuple[int, str]:
        self.sent.append((task, text))
        code, printed = self._do(task, text, dollars)
        try:
            used = json.loads(printed).get("used") or {}
        except (ValueError, AttributeError):
            used = {}
        self.used["tasks"] += 1
        self.used[f"tasks_{task}"] += 1
        for k in ("tokens_new", "tokens_saved", "tokens_cached", "tokens_out"):
            self.used[k] += int(used.get(k) or 0)
        self.used["microdollars"] += round(float(used.get("dollars") or 0) * 1_000_000)
        return code, printed

    def _do(self, task: str, text: str, dollars: float) -> tuple[int, str]:
        raise NotImplementedError

    def dreamer(self, dollars: float):
        return dreaming.fork_dreamer(self, dollars) if self.dreams else None


class Live(Her):
    """Each task on a fresh fork. Fly refuses a new fork for about 2 s after one is deleted when the plan's three
    Sprites are in use (docs/fly-notes.md), and a practice run's tasks can come a second apart, so a task starts at
    least PACE seconds after the last one ended. A fork that fails is counted by the error's own words, which are
    ours (`sprites.SpriteError`), and raised for the run to handle as it does on the main Sprite."""

    PACE = 4.0
    # Her own daily run forks at 7:00 Manila, and the plan's three Sprites leave room for one fork at a time, so no
    # practice task starts from 6:50 to 7:25 (her run takes about half a minute)
    CLEAR = (dtime(6, 50), dtime(7, 25))
    LEASE_MINUTES = 30

    def __init__(self, rehearsals, record: Path | None = None, sleep=time.sleep, clock=time.monotonic,
                 now=lambda: datetime.now(MANILA), recorded: Path | None = None):  # fmt: skip
        """`recorded`: what an earlier live run recorded. A task given the same text again is answered from it, so a
        run cut short can go on without paying twice; the rest go to a fork."""
        super().__init__()
        self.rehearsals, self.record, self._sleep, self._clock, self._now = (
            rehearsals,
            record,
            sleep,
            clock,
            now,
        )
        self._ended = None
        self.faults: Counter = Counter()
        self.before = Replay(recorded) if recorded is not None and recorded.exists() else None

    def _clear_of_her_run(self) -> None:
        now = self._now()
        start, end = (datetime.combine(now.date(), t, MANILA) for t in self.CLEAR)
        if start <= now < end:
            self._sleep((end - now).total_seconds())

    def _do(self, task, text, dollars):
        if self.before is not None and (task, digest(text)) in self.before.answers:
            self.used["tasks_from_record"] += 1
            return self.before._do(task, text, dollars)
        self._clear_of_her_run()
        if self._ended is not None:
            self._sleep(max(0.0, self.PACE - (self._clock() - self._ended)))
        if hasattr(self.rehearsals, "keep_awake"):  # the main Sprite stays awake through a long practice run
            self.rehearsals.keep_awake(self.LEASE_MINUTES)
        try:
            code, printed = self.rehearsals.task(task, text, dollars)
        except Exception as fault:
            self.faults[f"{type(fault).__name__}: {fault}"] += 1
            raise
        finally:
            self._ended = self._clock()
        if self.record is not None:
            with self.record.open("a") as f:
                f.write(
                    json.dumps({"task": task, "input": digest(text), "code": code, "printed": printed}) + "\n"
                )
        return code, printed


class NotRecorded(Exception):
    """A task whose text no live run was given."""


class Replay(Her):
    def __init__(self, recorded: Path):
        super().__init__()
        self.answers: dict[tuple[str, str], list[tuple[int, str]]] = {}
        for line in recorded.read_text().splitlines():
            r = json.loads(line)
            self.answers.setdefault((r["task"], r["input"]), []).append((r["code"], r["printed"]))

    def _do(self, task, text, dollars):
        found = self.answers.get((task, digest(text)))
        if not found:
            raise NotRecorded(f"a {task} task no live run was given")
        return found.pop(0) if len(found) > 1 else found[0]


_TOTAL = re.compile(r"total[^0-9₱\n]{0,30}(?:₱|PHP|P)\s?([\d,]+\.\d{2})", re.IGNORECASE)


class Rules(Her):
    """The plain rules. `known` is each sender's address to the line its rows on her tab mostly have."""

    looks = False
    dreams = False

    def __init__(self, known: Mapping[str, str]):
        super().__init__()
        self.known = dict(known)

    def _do(self, task, text, dollars):
        if task != "read":
            return 1, json.dumps({"fault": "refused", "used": USED_NONE})
        given = json.loads(text)
        out = []
        for number, _id, sender, _name, _day, subject, body, _words in given["receipts"]:
            line = self.known.get(sender.casefold())
            amount = _TOTAL.search(body) or _TOTAL.search(subject)
            if line is None or amount is None:
                out.append({"number": number, "kind": "not_money"})
                continue
            out.append({"number": number, "kind": "expense", "shop": _name[:80], "amount": amount[1].replace(",", ""),
                        "currency": "PHP", "line": line if line in given["lines"] else ""})  # fmt: skip
        return 0, json.dumps({"answer": {"readings": out}, "used": USED_NONE, "model": "plain-rules"})


def known_senders(tab: list[list], senders: Mapping[str, str]) -> dict[str, str]:
    """Each sender her tab has rows from, by the Gmail ID in its From column, to the line most of them have."""
    lines: dict[str, Counter] = {}
    for row in tab[1:]:
        if len(row) < 8 or not row[7]:
            continue
        address = senders.get(str(row[7]))
        if address:
            lines.setdefault(address.casefold(), Counter())[str(row[6] or "")] += 1
    return {a: c.most_common(1)[0][0] for a, c in lines.items()}
