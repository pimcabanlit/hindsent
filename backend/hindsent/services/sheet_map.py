"""Her map of the owner's budget sheet, on the main Sprite (build plan, Phase 4, task 7; docs/architecture.md, Her map
of the sheet). The map itself, its check and the reading by it are in `domain/sheetmap.py`.

- **Which plan the run reads** (`plan`). With a map the owner confirmed, the plan is read by it, from the mapped tab
  as shown and as typed (two calls), and a layout that changed since makes it unsure. With none yet, it is read the way
  it was before any map, from a tab named `Recurring Allocations` with Amount and Type columns, when the sheet has one;
  otherwise there is no plan, and the run waits.
- **When she maps** (`step`, inside the daily run's lock). When there is no confirmed map, or the confirmed one is
  unsure, and no map waits for a layout still as it was. Every tab but hers is read as shown and as typed, she maps
  it on a fresh fork of the rehearsal (one task, within the run's spend), and plain code checks her map here again
  before it is kept. A map waits for the owner's yes, and replaces one still waiting. Nothing is read by it before.
- **The owner's yes** (`confirm`). The map waiting, by its ID and fingerprint, read again against the sheet as it is
  now: the layout as it was when she mapped it and every cell still read. Until the owner's pages exist (Phase 6) the
  owner answers here, on the main Sprite: `show`, then `confirm MAP_ID FINGERPRINT` or `decline MAP_ID`.

What it gives back for the diary is counts and IDs. The sheet's text is never kept, logged or printed, apart from
`show`, which prints the plan for the owner to check.
"""

import argparse
import json
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Literal

from sqlalchemy import Engine

from hindsent.core.settings import LimitSettings, Settings
from hindsent.domain import fleur, sheetmap
from hindsent.domain.budget import MAX_ROWS, PLAN_TAB, Plan, read_plan
from hindsent.domain.planner import Problem
from hindsent.domain.receipts import MANILA
from hindsent.infrastructure.db.engine import open_db
from hindsent.infrastructure.db.owner.migrate import owner_db, upgrade_owner
from hindsent.infrastructure.db.owner.repository import Diary, DiaryLine, NotConfirmed, SheetMaps, StoredMap
from hindsent.infrastructure.mail import MailError, SheetReader, SheetSettings, sprite_gateway, tab_range
from hindsent.infrastructure.sprites import (
    NotForked,
    Rehearsals,
    RehearsalSettings,
    SpriteError,
    what_it_spent,
)
from hindsent.services.limits import room
from hindsent.services.logbook import held

RANGES_A_CALL = 20  # as SheetReader.values takes
MILLION = 1_000_000
Tabs = dict[
    str, tuple[list[list], list[list]]
]  # each tab's name to (as shown, as typed), in the sheet's order


@dataclass(frozen=True)
class MapReading:
    """Her hand-in, untrusted until `sheetmap.check` passes it here, and what the task used."""

    given: sheetmap.Given
    tokens_in: int = 0
    tokens_out: int = 0
    cost: int = 0  # millionths of a dollar


class MapFault(Exception):
    """Her task ended without a map. `reason` is a word of ours, never her words. `known` says whether the fork said
    what the task used; when it didn't, the day's spend counts the most it could have cost."""

    def __init__(
        self, reason: str, tokens_in: int = 0, tokens_out: int = 0, cost: int = 0, known: bool = False
    ):
        super().__init__(reason)
        self.reason, self.tokens_in, self.tokens_out, self.cost, self.known = (
            reason, tokens_in, tokens_out, cost, known,
        )  # fmt: skip


Mapper = Callable[[Sequence[sheetmap.SeenTab]], MapReading]


# Reading


def read_tabs(sheets: SheetReader, names: Sequence[str]) -> Tabs:
    """Each tab named, whole, as shown and as typed: two calls for every 20 tabs."""
    out: Tabs = {}
    for start in range(0, len(names), RANGES_A_CALL):
        part = list(names[start : start + RANGES_A_CALL])
        ranges = [tab_range(n) for n in part]
        shown = sheets.values("budget", ranges)
        typed = sheets.values("budget", ranges, formulas=True)
        out |= {n: (s, t) for n, s, t in zip(part, shown, typed, strict=True)}
    return out


def read_sheet(sheets: SheetReader) -> Tabs:
    """Every tab she may be shown: all but hers, up to TABS_SHOWN, in the sheet's order."""
    names = [n for n in sheets.tabs("budget") if n != sheetmap.LOG_TAB][: sheetmap.TABS_SHOWN]
    return read_tabs(sheets, names)


@dataclass
class ForRun:
    plan: Plan
    by: Literal["map", "layout", "none"]  # her confirmed map, the layout before any map, or no plan read
    names: list[str] = field(default_factory=list)  # the sheet's tabs, as listed
    read: Tabs = field(default_factory=dict)  # what was read on the way, so the step needn't read it again


def plan(engine: Engine, sheets: SheetReader) -> ForRun:
    """The plan as the run reads it. A sheet that can't be read raises MailError; one that holds no plan to read gives
    a plan with no lines and a problem."""
    names = sheets.tabs("budget")
    confirmed = SheetMaps(engine).confirmed()
    if confirmed is not None:
        m = sheetmap.Map.from_json(confirmed.body)
        if m.tab not in names:
            return ForRun(Plan(problems=[Problem(m.tab, "A1", "tab_gone")], tab=m.tab), "map", names)
        read = read_tabs(sheets, [m.tab])
        shown, typed = read[m.tab]
        return ForRun(sheetmap.read(m, shown, typed, confirmed.layout), "map", names, read)
    if PLAN_TAB not in names:
        return ForRun(Plan(problems=[Problem(PLAN_TAB, "A1", "no_map")]), "none", names)
    (values,) = sheets.values("budget", [f"'{PLAN_TAB}'!A1:Z{MAX_ROWS + 1}"])
    return ForRun(read_plan(values), "layout", names)


def sure(run: ForRun) -> bool:
    """Whether the plan was read by a confirmed map that still fits: if not, she maps the sheet (again)."""
    return run.by == "map" and not any(p.kind in ("layout_changed", "tab_gone") for p in run.plan.problems)


# Mapping


@dataclass
class Mapped:
    counts: dict[str, int] = field(default_factory=dict)
    ids: list[str] = field(default_factory=list)  # the map she made, by its ID
    outcome: Literal["done", "couldnt_finish"] = "done"


def still_waits(stored: StoredMap | None, read: Tabs) -> bool:
    """Whether a map waiting for the owner's yes was made on the tab as it is now."""
    if stored is None or stored.tab not in read:
        return False
    return sheetmap.layout(sheetmap.Map.from_json(stored.body), read[stored.tab][1]) == stored.layout


def step(engine: Engine, sheets: SheetReader, mapper: Mapper, run: ForRun, now: datetime, job_id: str,
         started_by: str, room: bool, task_dollars: float, cap: str = "spend_cap") -> Mapped:  # fmt: skip
    """Maps the sheet when it needs it (above). `room` says whether what her tasks spent today and in the last hour
    leaves room for one more; `cap` names the limit in the way, as services/limits.room does."""
    if now.tzinfo is None:
        raise ValueError("a time without a time zone")
    if sure(run):
        return Mapped()
    maps = SheetMaps(engine)
    try:
        names = [n for n in (run.names or sheets.tabs("budget")) if n != sheetmap.LOG_TAB][
            : sheetmap.TABS_SHOWN
        ]
        missing = [n for n in names if n not in run.read]
        got = read_tabs(sheets, missing) if missing else {}
        read = {n: run.read[n] if n in run.read else got[n] for n in names}  # in the sheet's order
    except MailError:
        return Mapped({"map_unread": 1}, outcome="couldnt_finish")
    if still_waits(maps.waiting(), read):
        return Mapped({"map_waiting": 1})
    if not room:
        return Mapped({f"map_{cap}": 1})
    tabs = sheetmap.seen([(n, shown, typed) for n, (shown, typed) in read.items()])
    if not any(t.cells for t in tabs):
        return Mapped({"map_empty": 1})
    diary = Diary(engine)
    counts = {"map_tabs": len(tabs), "map_cells": sum(len(t.cells) for t in tabs)}
    try:
        reading = mapper(tabs)
    except (MapFault, SpriteError) as fault:
        used, known = what_it_spent(fault, task_dollars)
        why = (
            f"fault_{fault.reason}" if isinstance(fault, MapFault)
            else "not_forked" if isinstance(fault, NotForked)
            else "sprite_error"
        )  # fmt: skip
        _task(diary, now, job_id, started_by, counts | {why: 1, **({} if known else {"cost_unknown": 1})}, used,
              "couldnt_finish")  # fmt: skip
        return Mapped({"map_failed": 1, why: 1}, outcome="couldnt_finish")
    used = (reading.tokens_in, reading.tokens_out, reading.cost)
    try:
        m = sheetmap.check(reading.given, tabs)
    except sheetmap.NotAMap:
        _task(diary, now, job_id, started_by, counts | {"map_refused": 1}, used, "couldnt_finish")
        return Mapped({"map_refused": 1}, outcome="couldnt_finish")
    _task(diary, now, job_id, started_by, counts, used, "done")
    if m is None:
        return Mapped({"map_no_plan": 1})
    layout = sheetmap.layout(m, read[m.tab][1])
    stored = maps.propose(
        m.tab, m.as_json(), layout, sheetmap.fingerprint(m, layout), len(m.lines), job_id, now
    )
    return Mapped({"map_made": 1, "map_lines": len(m.lines)}, [stored.id])


def _task(diary, at, job_id, started_by, counts, used, outcome) -> None:
    tokens_in, tokens_out, cost = used
    diary.write(
        DiaryLine(at=at, event="task", started_by=started_by, job_id=job_id, counts=counts, ids=[],
                  tokens_in=tokens_in, tokens_out=tokens_out, cost=cost, outcome=outcome)
    )  # fmt: skip


# The owner's yes


@dataclass(frozen=True)
class Shown:
    """A map as the owner checks it: the plan read by it now, the cells she left out between its lines, and whether
    it still fits the sheet."""

    stored: StoredMap
    map: sheetmap.Map
    plan: Plan
    left_out: list[tuple[str, str]]  # (cell, what it holds)
    fits: bool
    values: list[list] = field(default_factory=list)  # the mapped tab as shown now


def shown(
    engine: Engine, sheets: SheetReader, which: Literal["waiting", "confirmed"] = "waiting"
) -> Shown | None:
    maps = SheetMaps(engine)
    stored = maps.waiting() if which == "waiting" else maps.confirmed()
    if stored is None:
        return None
    m = sheetmap.Map.from_json(stored.body)
    if m.tab not in sheets.tabs("budget"):
        return Shown(stored, m, Plan(problems=[Problem(m.tab, "A1", "tab_gone")], tab=m.tab), [], False)
    values, typed = read_tabs(sheets, [m.tab])[m.tab]
    p = sheetmap.read(m, values, typed, stored.layout)
    out = [(c, sheetmap.at(values, c)[: sheetmap.CELL_TEXT]) for c in sheetmap.left_out(m, values)]
    return Shown(stored, m, p, out, not p.problems, values)


def confirm(engine: Engine, sheets: SheetReader, map_id: str, fingerprint: str, now: datetime) -> StoredMap:
    """The owner's yes: refused unless the map waits with that fingerprint and reads the sheet as it is now with no
    problem, the layout as it was when she mapped it."""
    s = shown(engine, sheets)
    if s is None or s.stored.id != map_id or s.stored.fingerprint != fingerprint:
        raise NotConfirmed("no map waits with that ID and fingerprint")
    if not s.fits:
        raise NotConfirmed("the sheet changed since she mapped it, so this map can't be confirmed")
    return SheetMaps(engine).confirm(map_id, fingerprint, now)


def said(engine: Engine, now: datetime) -> list[fleur.Said]:
    """Fleur's words for the 8 AM note about a map she made this morning (Manila), counted from the table; none on
    another day."""
    maps = SheetMaps(engine)
    waiting = maps.waiting()
    if waiting is None or _manila_day(waiting.made_at) != _manila_day(now):
        return []
    has_pay = bool(sheetmap.Map.from_json(waiting.body).pay)
    return fleur.sheet_mapped(waiting.lines, has_pay, again=maps.confirmed() is not None)


def _manila_day(at: datetime):
    return at.astimezone(MANILA).date()


# On the main Sprite


def _owner_view(s: Shown) -> list[str]:
    """For the owner to check, in the terminal: never logged."""
    m, p = s.map, s.plan

    def text(cell: str) -> str:
        return json.dumps(sheetmap.at(s.values, cell)[: sheetmap.CELL_TEXT], ensure_ascii=False)

    out = [
        f"map {s.stored.id}  fingerprint {s.stored.fingerprint}",
        f"tab {json.dumps(m.tab, ensure_ascii=False)}",
    ]
    out.append(f"pay {_pesos(p.pay)}  ({' + '.join(f'{c} {text(c)}' for c in m.pay) or 'no cell'})")
    for x in m.lines:
        parts = " + ".join(f"{c} {text(c)}" for c in x.monthly)
        kind = f"{x.tag} ({x.tag_from} {text(x.tag_from)})" if x.tag and x.tag_from else "no tag"
        out.append(f"  {x.name} {text(x.name)}: {parts}, {kind}")
    out += [f"  left out: {cell} {json.dumps(t, ensure_ascii=False)}" for cell, t in s.left_out]
    out += [f"  problem: {problem.kind} at {problem.cell}" for problem in p.problems]
    out.append(f"{len(p.lines)} lines read, {_pesos(sum((x.monthly for x in p.lines), Decimal(0)))} a month")
    out.append("fits the sheet now" if s.fits else "doesn't fit the sheet now: it can't be confirmed")
    return out


def _pesos(x: Decimal | None) -> str:
    return "none" if x is None else fleur.pesos(x)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m hindsent.services.sheet_map", description=__doc__.split("\n")[0]
    )
    parser.add_argument("--settings", type=Path, help='a JSON file: {"sheets": {...}, "rehearsal": {...}}')
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser(
        "map", help="she maps the budget sheet now, on a fork; the map waits for the owner's yes"
    )
    see = commands.add_parser(
        "show", help="the map waiting, or the confirmed one, read against the sheet now"
    )
    see.add_argument("--confirmed", action="store_true")
    yes = commands.add_parser("confirm", help="the owner's yes to the map waiting")
    yes.add_argument("map_id")
    yes.add_argument("fingerprint")
    no = commands.add_parser("decline", help="the owner's no to the map waiting")
    no.add_argument("map_id")
    args = parser.parse_args(argv)

    given = json.loads(args.settings.read_text()) if args.settings else {}

    def from_file(kind, name):
        return kind(_env_file=None, **given[name]) if name in given else kind()

    path = owner_db(Settings().data_dir)
    upgrade_owner(path)
    engine = open_db(path)
    sheet_settings = from_file(SheetSettings, "sheets")
    sheets = SheetReader(sheet_settings, sprite_gateway(sheet_settings))
    now = datetime.now(UTC)
    if args.command == "decline":
        SheetMaps(engine).decline(args.map_id, now)
        print("declined")
        return 0
    if args.command == "show":
        s = shown(engine, sheets, "confirmed" if args.confirmed else "waiting")
        print("\n".join(_owner_view(s)) if s else "no map")
        return 0
    if args.command == "confirm":
        with held(path):
            stored = confirm(engine, sheets, args.map_id, args.fingerprint, now)
        print(f"confirmed {stored.id}")
        return 0
    from hindsent.services.wake import WakeSettings, fork_mapper  # the run's own limits and fork

    wake_settings = from_file(WakeSettings, "wake")
    rehearsals = Rehearsals(from_file(RehearsalSettings, "rehearsal"), ledger=path.parent / "forks")
    blocked = room(engine, now, wake_settings.task_dollars, LimitSettings())
    with held(path):
        run = ForRun(Plan(), "none")  # the owner asks: she maps it, unless a map waits for the sheet as it is
        done = step(engine, sheets, fork_mapper(rehearsals, wake_settings.task_dollars), run, now,
                    f"m_{now:%Y%m%d%H%M%S}", "owner", blocked is None, wake_settings.task_dollars,
                    cap=blocked or "spend_cap")  # fmt: skip
    print(done.outcome, json.dumps(done.counts, sort_keys=True), " ".join(done.ids), f"{sheets.calls} calls")
    return 0 if done.outcome == "done" else 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except NotConfirmed as refused:
        print(f"refused: {refused}", file=sys.stderr)
        sys.exit(1)
    except Exception as fault:  # noqa: BLE001 - only its kind is printed: a traceback can hold what a call carried
        print(f"stopped: {type(fault).__name__}", file=sys.stderr)
        sys.exit(1)
