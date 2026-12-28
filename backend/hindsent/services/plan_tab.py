"""The plan tab as it is now, read the way the daily run reads its plan: by the owner's confirmed map, or by the fixed
layout before any map (docs/architecture.md, The proposal). Only reads: the worker checks a yes against it before it
writes (`services/apply.py`), and the chat makes a card from it (`services/chat.py`), which never loads the code that
writes a change."""

from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy import Engine

from hindsent.domain import sheetmap
from hindsent.domain.budget import MAX_ROWS, PLAN_TAB, Plan, read_plan
from hindsent.domain.proposal import PlanOf
from hindsent.infrastructure.db.owner.repository import SheetMaps
from hindsent.infrastructure.mail import SheetReader, tab_range


@dataclass(frozen=True)
class PlanTab:
    """The plan tab as it is now: as shown, as typed, and how plain code reads its plan from it."""

    tab: str
    shown: list[list]
    typed: list[list]
    plan_of: PlanOf


class NoPlanTab(Exception):
    """The budget sheet has no plan tab to read: the confirmed map's tab is gone, or there is no map and no tab of the
    fixed layout."""


def read(engine: Engine, sheets: SheetReader) -> PlanTab:
    """The plan tab, by the owner's confirmed map, or the layout before any map: two calls, after one for the tabs."""
    names = sheets.tabs("budget")
    confirmed = SheetMaps(engine).confirmed()
    if confirmed is not None:
        m = sheetmap.Map.from_json(confirmed.body)
        if m.tab not in names:
            raise NoPlanTab("plan")
        shown, typed = (sheets.values("budget", [tab_range(m.tab)], formulas=f)[0] for f in (False, True))

        def by_map(values: Sequence[Sequence[object]]) -> Plan:
            return sheetmap.read(m, values, typed, confirmed.layout)

        return PlanTab(m.tab, shown, typed, by_map)
    if PLAN_TAB not in names:
        raise NoPlanTab("plan")
    place = f"'{PLAN_TAB}'!A1:Z{MAX_ROWS + 1}"
    shown, typed = (sheets.values("budget", [place], formulas=f)[0] for f in (False, True))
    return PlanTab(PLAN_TAB, shown, typed, read_plan)
