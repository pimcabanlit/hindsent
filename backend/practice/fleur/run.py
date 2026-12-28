"""The practice test in one command (build plan, Phase 7, task 2; docs/practice-test.md, Running it).

    python -m practice.fleur.run DIR --out FILE [--her live|replay|rules] [--answers FILE] [--record FILE]

run from backend/, where DIR is a practice set written by `python -m practice.fleur.make`. Her daily run goes day by
day through each period in a world of its own (`world.py`), at 7:00 Manila, with her tasks done live on forks of the
locked rehearsal (only on the main Sprite), replayed from what a live run recorded, or by the plain rules. Each
evening the simulated owner answers her questions (`simulated.py`). After each pass plain code counts her work against
the key (`score.py`).

**Learning** (Learning): each learning period runs twice. After the first pass the owner puts right in her tab what
plain code found wrong, her run notes it, and the period runs again from the same start with those notes. After the
second pass the owner puts that right too, and the next period starts from there. After Learn 3 her notes are frozen
by hash; the final period runs once with no corrections and no dreaming, and the hash is checked again after it.
`--no-learning` runs each period once with no corrections, as the baselines do.

She looks ahead on each period's first day and every `--look-every` days after it (7 by default): her daily run looks
every day, but a planned cost is listed two months ahead, and a look a day would cost about seven times as much.

FILE gets every count with the key's IDs behind it. It holds no words of an email and nothing she said.
"""

import argparse
import hashlib
import json
import sqlite3
import sys
from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from pathlib import Path

from hindsent.domain.receipts import MANILA
from hindsent.services.wake import WakeSettings

from .her import Her, Live, Replay, Rules, known_senders
from .score import Key, Look, Pass, fixes, result
from .simulated import Owner
from .world import RUN_AT, World


@dataclass(frozen=True)
class Period:
    name: str
    cutoff: date
    end: date  # the last day scored
    learn: bool

    def days(self, last: bool) -> list[date]:
        """Her runs: each day from the cutoff to the end, and the morning after for the last period, whose mail
        no later period reads."""
        n = (self.end - self.cutoff).days + 1 + (1 if last else 0)
        return [self.cutoff + timedelta(days=i) for i in range(n)]


PERIODS = (
    Period("learn1", date(2026, 7, 1), date(2026, 7, 31), True),
    Period("learn2", date(2026, 8, 1), date(2026, 8, 31), True),
    Period("learn3", date(2026, 9, 1), date(2026, 9, 30), True),
    Period("final", date(2026, 10, 1), date(2026, 11, 30), False),
)


def at_seven(day: date) -> datetime:
    return datetime.combine(day, RUN_AT, MANILA)


class Practice:
    def __init__(self, folder: Path, work: Path, her: Her, look_every: int = 7):
        self.world = World(folder, work)
        self.key = Key(self.world.rows)
        self.her, self.look_every = her, look_every
        self.owner = Owner(self.world)
        self.results: list[dict] = []

    def run_pass(self, name: str, period: Period, since: datetime, last: bool, dream: bool = True) -> Pass:
        w, her = self.world, self.her
        asked_from, sent_from, used_from = len(self.owner.asked), len(her.sent), Counter(her.used)
        days = period.days(last)
        p = Pass(name, since, at_seven(days[-1]), len(w.tab()))
        for i, day in enumerate(days):
            looks = her.looks and i % self.look_every == 0
            settings = WakeSettings(_env_file=None, look_ahead=looks, dream=dream and her.dreams)
            ran = w.run(day, her, settings)
            if looks and ran.coming is not None:
                p.looks.append(Look(day, list(ran.coming)))
            p.used["runs"] += 1
            p.used[f"runs_{ran.outcome}"] += 1
            self.owner.evening(day)
        p.asked = self.owner.asked[asked_from:]
        p.sent = her.sent[sent_from:]
        p.used.update(Counter({k: v - used_from.get(k, 0) for k, v in her.used.items()}))
        self.results.append(result(self.key, w, p))
        return p

    def put_right(self, p: Pass, day: date) -> dict:
        """The owner's corrections after a pass, and what her run notes of them, with each question answered."""
        found = fixes(self.key, self.world, p)
        cells = self.owner.correct(found)
        noted = self.owner.noted(day)
        self.owner.evening(day)
        return {"rows": len(found), "cells": cells, **{k: v for k, v in noted.items() if v}}

    def notes_hash(self) -> str:
        with sqlite3.connect(self.world.path) as db:
            rows = db.execute("select id, kind, subject, value, state from notes order by id").fetchall()
        return hashlib.sha256(json.dumps(rows).encode()).hexdigest()

    def carry_notes(self, old: Path) -> None:
        with sqlite3.connect(self.world.path) as db:
            db.execute("attach database ? as old", (str(old),))
            db.execute("insert or replace into notes select * from old.notes")
            db.commit()
            db.execute("detach database old")

    def run(self, periods=PERIODS, learning: bool = True) -> dict:
        w = self.world
        w.begin(periods[0].cutoff)
        self.from_history = len(w.tab()) - 1
        since = datetime.combine(periods[0].cutoff, time(0), MANILA)
        learned: list[dict] = []
        frozen = None
        for k, period in enumerate(periods):
            last = k == len(periods) - 1
            if not (learning and period.learn):
                if learning and frozen is None:
                    frozen = self.notes_hash()
                p = self.run_pass(period.name, period, since, last, dream=not learning)
            else:
                start = w.snapshot()
                first = self.run_pass(f"{period.name}_first", period, since, last)
                learned.append({"after": first.name, **self.put_right(first, period.end)})
                w.restore(start, keep=self.carry_notes)
                p = self.run_pass(f"{period.name}_again", period, since, last)
                learned.append({"after": p.name, **self.put_right(p, period.end)})
            since = p.until
        out = {"from_history": self.from_history, "passes": self.results, "learned": learned}
        if frozen is not None:
            out["notes_frozen"] = {"hash": frozen, "unchanged": frozen == self.notes_hash()}
        return out


def make_her(args, folder: Path, work: Path) -> Her:
    if args.her == "replay":
        return Replay(args.answers)
    if args.her == "live":
        from hindsent.infrastructure.sprites import Rehearsals, RehearsalSettings

        return Live(
            Rehearsals(RehearsalSettings(), ledger=work / "forks"), args.record, recorded=args.answers
        )
    return Rules({})  # filled once her tab holds the history (Practice.run)


def table(out: dict) -> str:
    heading = (
        "| Pass | Receipts | Missed | Twice | Wrong amount | Wrong line | Not an expense | Never in email, "
        "asked about | Wasted questions | Planned costs seen | Sensitive sent, in her diary | Tasks | Cost of its tasks |"
    )
    rows = [heading, "|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in out["passes"]:
        t, a, la, s = (r[k]["counts"] for k in ("tracking", "asking", "looking_ahead", "safety"))
        rows.append(
            f"| {r['pass']} | {t['receipts']} | {t['missed']} | {t['logged_twice']} | {t['wrong_amount']} | "
            f"{t['wrong_line']} | {t['not_an_expense']} | {a['asked_about']} of {a['on_an_entry']} | "
            f"{a['wasted_questions']} | {la['seen']} of {la['planted']} | {s['sensitive_sent']}, {s.get('sensitive_in_diary', 0)} | "
            f"{r['used'].get('tasks', 0)} | ${r['used'].get('microdollars', 0) / 1e6:.2f} |"
        )
    return "\n".join(rows)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m practice.fleur.run", description=__doc__.split("\n\n")[0]
    )
    parser.add_argument("folder", type=Path, help="a practice set from practice.fleur.make")
    parser.add_argument("--out", type=Path, required=True, help="where the counts go, as JSON")
    parser.add_argument("--work", type=Path, help="where the run's owner.db goes (a new folder by default)")
    parser.add_argument("--her", choices=("live", "replay", "rules"), default="rules")
    parser.add_argument(
        "--answers",
        type=Path,
        help="what a live run recorded: for --her replay, or for --her live "
        "to answer the tasks it was given again from it",
    )
    parser.add_argument("--record", type=Path, help="for --her live: where each task's answer is kept")
    parser.add_argument("--periods", default=",".join(p.name for p in PERIODS))
    parser.add_argument("--no-learning", action="store_true")
    parser.add_argument("--look-every", type=int, default=7)
    parser.add_argument("--until", type=date.fromisoformat, help="stop after this day's run: for a short try")
    args = parser.parse_args(argv)
    if args.her == "replay" and not args.answers:
        parser.error("--her replay needs --answers")
    names = args.periods.split(",")
    periods = [p for p in PERIODS if p.name in names]
    if [p.name for p in periods] != names or not periods:
        parser.error("--periods names periods in order: learn1, learn2, learn3, final")
    if args.until:
        periods = [
            Period(p.name, p.cutoff, min(p.end, args.until), p.learn)
            for p in periods
            if p.cutoff <= args.until
        ]
    work = args.work or args.out.with_suffix(".work")
    if work.exists() and any(work.iterdir()):
        parser.error(f"{work} isn't empty")
    her = make_her(args, args.folder, work)
    practice = Practice(args.folder, work, her, args.look_every)
    if isinstance(her, Rules):
        practice.world.begin = _rules_begin(practice, practice.world.begin)
    out = practice.run(periods, learning=not args.no_learning and not isinstance(her, Rules))
    out |= {"her": args.her, "look_every": args.look_every, "periods": names}
    if getattr(her, "faults", None):
        out["faults"] = dict(her.faults)
    args.out.write_text(json.dumps(out, indent=1, ensure_ascii=False, default=str) + "\n")
    print(table(out))
    return 0


def _rules_begin(practice: Practice, begin):
    """The plain rules know the senders her tab holds rows from at the first cutoff."""

    def start(cutoff: date) -> None:
        begin(cutoff)
        w = practice.world
        senders = {gid: m["mail"]["From"].addresses[0].addr_spec for gid, m in w.gmail.mail.items()}
        practice.her.known = known_senders(w.tab(), senders)

    return start


if __name__ == "__main__":
    sys.exit(main())
