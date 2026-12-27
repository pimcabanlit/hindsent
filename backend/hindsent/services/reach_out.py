"""Reaching out first (build plan, Phase 4, task 3; docs/architecture.md, The daily run, step 5, and Check-ins). Run on
the main Sprite, by the daily run, inside the lock on her log.

- **Did the owner touch their sheets?** Each run reads every tab of the budget sheet but hers, and every tab of the
  planner when there is one, as typed: a formula as its formula, not what it works out to. So a total that moves
  because she logged an expense isn't the owner's change, and a cell the owner typed is. Only a hash of it all is
  kept (`sheet_copies`), never a cell. A hash that differs from the run before is a change, dated by this run.
- **Quiet days** are counted from the owner's last change or answer (`domain/checkins.py`). After three, she books one
  nudge, a check-in of kind `nudge`, to ask now; the 8 AM note carries it (Phase 4, task 5). One quiet stretch gets one
  nudge. When the owner is active again, a nudge still waiting is dropped.
- **When a sheet can't be read, nothing changes** (safety rule 21): no copy is kept, no nudge is booked or dropped,
  and the counts say so.

What it gives back is counts and IDs, for the daily run's one diary line.
"""

import argparse
import hashlib
import json
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from hindsent.core.settings import Settings
from hindsent.domain import checkins, fleur
from hindsent.domain.logbook import LOG_TAB
from hindsent.infrastructure.db.engine import open_db
from hindsent.infrastructure.db.owner.migrate import owner_db, upgrade_owner
from hindsent.infrastructure.db.owner.repository import Checkins, SheetCopies
from hindsent.infrastructure.mail import MailError, SheetReader, SheetSettings, sprite_gateway, tab_range
from hindsent.services.logbook import held

RANGES_A_CALL = 20  # as SheetReader.values takes


@dataclass(frozen=True)
class Reached:
    counts: dict[str, int]
    ids: list[str] = field(default_factory=list)  # the nudge booked or dropped, by its check-in ID
    outcome: str = "done"  # done, or couldnt_finish when a sheet couldn't be read


def step(engine, sheets: SheetReader, now: datetime) -> Reached:
    if now.tzinfo is None:
        raise ValueError("a time without a time zone")
    try:
        read = {name: typed(sheets, name) for name in ("budget", "planner") if sheets.has(name)}
    except MailError:
        return Reached({"sheets_unread": 1}, outcome="couldnt_finish")
    copies = SheetCopies(engine)
    changed = copies.keep(read, now)
    quiet = Checkins(engine)
    decision = checkins.decide(
        checkins.Activity(
            watching_since=copies.first_read(),
            sheets_changed_at=copies.last_change(),
            answered_at=quiet.last_answer(),
            nudged_at=quiet.last_nudge(),
        ),
        now,
    )
    dropped = quiet.drop_nudges(before=decision.last_active, now=now) if decision.drop_waiting else []
    nudge = quiet.add_nudge(now) if decision.nudge else None  # None too when one already waits
    booked = [nudge] if nudge else []
    return Reached(
        {
            "sheets_read": len(read),
            "sheets_changed": changed,
            "quiet_days": decision.quiet_days,
            "nudges": len(booked),
            "nudges_dropped": len(dropped),
        },
        booked + dropped,
    )


def typed(sheets: SheetReader, sheet: str) -> tuple[str, int]:
    """A hash of every tab of one spreadsheet as typed, in its order and by name, and how many tabs. Her own tab is
    left out: she writes it, so its changes aren't the owner's."""
    names = [n for n in sheets.tabs(sheet) if not (sheet == "budget" and n == LOG_TAB)]
    digest = hashlib.sha256()
    for start in range(0, len(names), RANGES_A_CALL):
        part = names[start : start + RANGES_A_CALL]
        for name, rows in zip(part, sheets.values(sheet, [tab_range(n) for n in part], formulas=True)):
            # one tab at a time, so a big sheet is never held as one string; ASCII escapes, so any character hashes
            digest.update(json.dumps([name, rows], separators=(",", ":")).encode() + b"\n")
    return digest.hexdigest(), len(names)


def nudge_today(engine, now: datetime) -> tuple[int, int] | None:
    """The quiet days and her other questions waiting, on the Manila day her nudge was booked, counted again now from
    the tables; None any other day. It is said on that day and never again, so a quiet owner hears it once; a nudge
    the owner has made moot since, by a change or an answer, says nothing."""
    quiet, copies = Checkins(engine), SheetCopies(engine)
    first, nudged = copies.first_read(), quiet.last_nudge()
    if first is None or nudged is None or not quiet.waiting_nudge():
        return None
    if checkins.manila_day(nudged) != checkins.manila_day(now):
        return None
    decision = checkins.decide(
        checkins.Activity(first, copies.last_change(), quiet.last_answer(), quiet.last_nudge()), now
    )
    if decision.drop_waiting:
        return None
    return decision.quiet_days, quiet.waiting_others(now)


def said(engine, now: datetime) -> list[fleur.Said]:
    """Fleur's words for the nudge booked this morning, or none (`nudge_today`)."""
    today = nudge_today(engine, now)
    return [] if today is None else fleur.nudge(*today)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="The quiet-days count and her nudge. On the main Sprite only."
    )
    parser.add_argument("--settings", type=Path, help="a JSON file of the sheet settings")
    args = parser.parse_args()
    path = owner_db(Settings().data_dir)
    upgrade_owner(path)
    settings = (
        SheetSettings(_env_file=None, **json.loads(args.settings.read_text()))
        if args.settings
        else SheetSettings()
    )
    sheets = SheetReader(settings, sprite_gateway(settings))
    engine = open_db(path)
    with held(path):
        result = step(engine, sheets, datetime.now(UTC))
    print(
        result.outcome,
        json.dumps(result.counts, sort_keys=True),
        " ".join(result.ids),
        f"{sheets.calls} calls",
    )


if __name__ == "__main__":
    main()
