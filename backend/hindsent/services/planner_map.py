"""Her map of the owner's planner, on the main Sprite (build plan, Phase 4, task 8, part 1; docs/architecture.md, Her
map of the planner). The map itself, its check and the reading by it are in `domain/plannermap.py`.

- **How the run reads the planner** (`planner`). Every tab, as shown, and its layout (merges and crossed-out text), as
  `overnight.planner` reads it. With a map the owner confirmed, the planner is read by it, and a layout that changed
  since makes it unsure. With none yet, it is read by spike 3's reader, as before any map.
- **When she maps** (`step`, inside the daily run's lock). When there is no confirmed map, or the confirmed one is
  unsure, and no map waits for the layout as it is now. She maps it on a fresh fork of the rehearsal, one task within
  the run's spend, and plain code checks her map here again before it is kept. A map waits for the owner's yes, and
  replaces one still waiting. Nothing is read by it before.
- **The owner's yes** (`confirm`). The map waiting, by its ID and fingerprint, read again against the planner as it is
  now: the layout as it was when she mapped it, and every month still counting from its 1st. Until her pages take it,
  the owner answers here, on the main Sprite: `show`, then `confirm MAP_ID FINGERPRINT` or `decline MAP_ID`.

What it gives back for the diary is counts and IDs. The planner's text is never kept, logged or printed, apart from
`show`, which prints a few entries of each month for the owner to check.
"""

import argparse
import json
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from sqlalchemy import Engine

from hindsent.core.settings import LimitSettings, Settings
from hindsent.domain import fleur, plannermap
from hindsent.domain.planner import Merge, Planner, read_planner
from hindsent.domain.receipts import MANILA
from hindsent.infrastructure.db.engine import open_db
from hindsent.infrastructure.db.owner.migrate import owner_db, upgrade_owner
from hindsent.infrastructure.db.owner.repository import (
    Diary,
    DiaryLine,
    NotConfirmed,
    PlannerMaps,
    StoredPlannerMap,
)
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

RANGES_A_CALL = 20  # as SheetReader.values and .layout take


@dataclass(frozen=True)
class Read:
    """The planner as read this morning: each tab as shown, in its order, and its layout."""

    tabs: dict[str, list[list]]
    merges: dict[str, list[Merge]]
    struck: dict[str, list[tuple[int, int]]]

    def layout(self) -> str:
        return plannermap.layout(list(self.tabs.items()))


def read_whole(sheets: SheetReader) -> Read:
    """Every tab of the planner, as shown, and its layout: two calls for every 20 tabs, as `overnight.planner`."""
    names = sheets.tabs("planner")
    tabs, merges, struck = {}, {}, {}
    for start in range(0, len(names), RANGES_A_CALL):
        part = names[start : start + RANGES_A_CALL]
        for name, rows in zip(part, sheets.values("planner", [tab_range(n) for n in part]), strict=True):
            tabs[name] = rows
        for name, (merged, crossed) in sheets.layout("planner", part).items():
            merges[name] = [Merge.from_sheets(m) for m in merged]
            struck[name] = crossed
    return Read(tabs, merges, struck)


@dataclass
class ForRun:
    planner: Planner | None
    by: Literal["map", "reader", "none"]  # her confirmed map, spike 3's reader, or no planner in the settings
    read: Read | None = None


def planner(engine: Engine, sheets: SheetReader) -> ForRun:
    """The planner as the run reads it, or none when the settings name no planner. A planner that can't be read
    raises MailError."""
    if not sheets.has("planner"):
        return ForRun(None, "none")
    got = read_whole(sheets)
    confirmed = PlannerMaps(engine).confirmed()
    if confirmed is None:
        return ForRun(read_planner(got.tabs, got.merges, got.struck), "reader", got)
    m = plannermap.Map.from_json(confirmed.body)
    return ForRun(plannermap.read(m, got.tabs, got.merges, got.struck, confirmed.layout), "map", got)


def sure(run: ForRun) -> bool:
    """Whether the planner was read by a confirmed map that still fits: if not, she maps it (again)."""
    return run.by == "map" and not any(
        p.kind in ("layout_changed", "tab_gone") for p in (run.planner.problems if run.planner else [])
    )


# Mapping


@dataclass(frozen=True)
class MapReading:
    """Her hand-in, untrusted until `plannermap.check` passes it here, and what the task used."""

    given: plannermap.Given
    tokens_in: int = 0
    tokens_out: int = 0
    cost: int = 0  # millionths of a dollar


class MapFault(Exception):
    """Her task ended without a map. `reason` is a word of ours, never her words; `known` says whether the fork said
    what the task used."""

    def __init__(
        self, reason: str, tokens_in: int = 0, tokens_out: int = 0, cost: int = 0, known: bool = False
    ):
        super().__init__(reason)
        self.reason, self.tokens_in, self.tokens_out, self.cost, self.known = (
            reason, tokens_in, tokens_out, cost, known,
        )  # fmt: skip


Mapper = Callable[[Sequence[plannermap.SeenTab]], MapReading]


@dataclass
class Mapped:
    counts: dict[str, int] = field(default_factory=dict)
    ids: list[str] = field(default_factory=list)
    outcome: Literal["done", "couldnt_finish"] = "done"


def step(engine: Engine, mapper: Mapper, run: ForRun, now: datetime, job_id: str, started_by: str, room: bool,
         task_dollars: float, cap: str = "spend_cap") -> Mapped:  # fmt: skip
    """Maps the planner when it needs it (above), from what the run read this morning. `room` says whether what her
    tasks spent today and in the last hour leaves room for one more; `cap` names the limit in the way."""
    if now.tzinfo is None:
        raise ValueError("a time without a time zone")
    if run.read is None or sure(run):
        return Mapped()
    maps = PlannerMaps(engine)
    layout = run.read.layout()
    waiting = maps.waiting()
    if waiting is not None and waiting.layout == layout:
        return Mapped({"planner_map_waiting": 1})
    if not room:
        return Mapped({f"planner_map_{cap}": 1})
    tabs = plannermap.seen(list(run.read.tabs.items()))
    if not any(t.cells for t in tabs):
        return Mapped({"planner_map_empty": 1})
    diary = Diary(engine)
    counts = {"planner_map_tabs": len(tabs), "planner_map_cells": sum(len(t.cells) for t in tabs)}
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
        return Mapped({"planner_map_failed": 1, why: 1}, outcome="couldnt_finish")
    used = (reading.tokens_in, reading.tokens_out, reading.cost)
    try:
        m = plannermap.check(reading.given, tabs)
    except plannermap.NotAMap:
        _task(diary, now, job_id, started_by, counts | {"planner_map_refused": 1}, used, "couldnt_finish")
        return Mapped({"planner_map_refused": 1}, outcome="couldnt_finish")
    _task(diary, now, job_id, started_by, counts, used, "done")
    if m is None:
        return Mapped({"planner_map_nothing": 1})
    stored = maps.propose(m.as_json(), layout, plannermap.fingerprint(m, layout), len(m.months), len(m.lists),
                          job_id, now)  # fmt: skip
    return Mapped(
        {"planner_map_made": 1, "planner_map_months": len(m.months), "planner_map_lists": len(m.lists)},
        [stored.id],
    )


def _task(diary, at, job_id, started_by, counts, used, outcome) -> None:
    tokens_in, tokens_out, cost = used
    diary.write(
        DiaryLine(at=at, event="task", started_by=started_by, job_id=job_id, counts=counts, ids=[],
                  tokens_in=tokens_in, tokens_out=tokens_out, cost=cost, outcome=outcome)
    )  # fmt: skip


# The owner's yes


@dataclass(frozen=True)
class Shown:
    """A map as the owner checks it: the planner read by it now, how many cells that look like entries it doesn't
    read, and whether it still fits."""

    stored: StoredPlannerMap
    map: plannermap.Map
    planner: Planner
    left_out: int
    fits: bool


def shown(
    engine: Engine, sheets: SheetReader, which: Literal["waiting", "confirmed"] = "waiting"
) -> Shown | None:
    maps = PlannerMaps(engine)
    stored = maps.waiting() if which == "waiting" else maps.confirmed()
    if stored is None:
        return None
    m = plannermap.Map.from_json(stored.body)
    got = read_whole(sheets)
    p = plannermap.read(m, got.tabs, got.merges, got.struck, stored.layout)
    fits = not any(x.kind in ("layout_changed", "tab_gone") for x in p.problems)
    left = plannermap.left_out(m, plannermap.seen(list(got.tabs.items()))) if fits else 0
    return Shown(stored, m, p, left, fits)


def confirm(
    engine: Engine, sheets: SheetReader, map_id: str, fingerprint: str, now: datetime
) -> StoredPlannerMap:
    """The owner's yes: refused unless the map waits with that fingerprint and still fits the planner as it is now."""
    s = shown(engine, sheets)
    if s is None or s.stored.id != map_id or s.stored.fingerprint != fingerprint:
        raise NotConfirmed("no map waits with that ID and fingerprint")
    if not s.fits:
        raise NotConfirmed("the planner's layout changed since she mapped it, so this map can't be confirmed")
    return PlannerMaps(engine).confirm(map_id, fingerprint, now)


def said(engine: Engine, now: datetime) -> list[fleur.Said]:
    """Fleur's words about a map of the planner she made this morning (Manila); none on another day."""
    maps = PlannerMaps(engine)
    waiting = maps.waiting()
    if waiting is None or waiting.made_at.astimezone(MANILA).date() != now.astimezone(MANILA).date():
        return []
    return fleur.planner_mapped(waiting.months, waiting.lists, again=maps.confirmed() is not None)


# On the main Sprite

SHOWN_A_MONTH = 3  # entries of each month printed for the owner to check


def _owner_view(s: Shown) -> list[str]:
    """For the owner to check, in the terminal: never logged."""
    out = [f"planner map {s.stored.id}  fingerprint {s.stored.fingerprint}"]
    events = s.planner.events
    for x in s.map.months:
        mine = [e for e in events if e.tab == x.tab and (e.day.year, e.day.month) == (x.year, x.month)]
        out.append(f"{x.year}-{x.month:02d} in {json.dumps(x.tab, ensure_ascii=False)}: heading {x.heading}, "
                   f"1st at {x.first}, {len(x.week)} columns, {len(mine)} entries")  # fmt: skip
        out += [f"    {e.day:%b %d}: {json.dumps(e.title, ensure_ascii=False)}" for e in mine[:SHOWN_A_MONTH]]
    for x in s.map.lists:
        mine = [e for e in events if e.tab == x.tab and plannermap.place(e.cell)[0] >= x.first_row - 1]
        out.append(f"list in {json.dumps(x.tab, ensure_ascii=False)}: dates in column {x.dates + 1}, {x.order}, "
                   f"from row {x.first_row}, {len(mine)} entries")  # fmt: skip
        out += [
            f"    {e.day:%Y-%m-%d}: {json.dumps(e.title, ensure_ascii=False)}" for e in mine[:SHOWN_A_MONTH]
        ]
    out += [f"  problem: {p.kind} at {p.cell}" for p in s.planner.problems]
    out.append(f"{len(events)} entries read; {s.left_out} cells that look like entries aren't read")
    out.append("fits the planner now" if s.fits else "doesn't fit the planner now: it can't be confirmed")
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m hindsent.services.planner_map", description=__doc__.split("\n")[0]
    )
    parser.add_argument("--settings", type=Path, help='a JSON file: {"sheets": {...}, "rehearsal": {...}}')
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("map", help="she maps the planner now, on a fork; the map waits for the owner's yes")
    see = commands.add_parser(
        "show", help="the map waiting, or the confirmed one, read against the planner now"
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
        PlannerMaps(engine).decline(args.map_id, now)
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
    from hindsent.services.wake import WakeSettings, fork_planner_mapper  # the run's own limits and fork

    wake_settings = from_file(WakeSettings, "wake")
    rehearsals = Rehearsals(from_file(RehearsalSettings, "rehearsal"), ledger=path.parent / "forks")
    blocked = room(engine, now, wake_settings.task_dollars, LimitSettings())
    with held(path):
        run = planner(engine, sheets)
        if run.by == "map":  # the owner asks: she maps it again, unless a map waits for the planner as it is
            run = ForRun(run.planner, "reader", run.read)
        done = step(engine, fork_planner_mapper(rehearsals, wake_settings.task_dollars), run, now,
                    f"pm_{now:%Y%m%d%H%M%S}", "owner", blocked is None, wake_settings.task_dollars,
                    cap=blocked or "spend_cap")  # fmt: skip
    print(done.outcome, json.dumps(done.counts, sort_keys=True), " ".join(done.ids), f"{sheets.calls} calls")
    return 0 if done.outcome == "done" else 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except NotConfirmed as refused:
        print(f"refused: {refused}", file=sys.stderr)
        sys.exit(1)
    except MailError as fault:
        print(f"stopped: {type(fault).__name__}", file=sys.stderr)
        sys.exit(1)
    except Exception as fault:  # noqa: BLE001 - only its kind is printed: a traceback can hold what a call carried
        print(f"stopped: {type(fault).__name__}", file=sys.stderr)
        sys.exit(1)
