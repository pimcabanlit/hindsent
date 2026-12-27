"""A proposed change to the plan: exact cells, what each holds now and what it would hold (docs/architecture.md, The
proposal).

What the owner approves is this, not an idea. It holds only monthly amounts of the plan's lines, each with the cell's
text as it was read, so a cell the owner changed since makes the proposal no longer fit. Nothing here writes: applying a
proposal after the owner's yes is the worker's job (Phase 8), which works the fingerprint out again first. Until then a
proposal changes no count: plain code goes on counting the plan as the sheet holds it (`standing.py`).
"""

import hashlib
import json
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from decimal import Decimal

from .budget import Plan, amount_cell, read_plan

CELLS_MAX = 50  # cells in one proposal (architecture.md, Limits)
AMOUNT_MAX = Decimal(10_000_000)  # a monthly amount above this is a slip, not a plan
KINDS = ("budget_change",)
_AMOUNT = re.compile(r"\d{1,8}(\.\d{1,2})?")
_WHY = re.compile(r"[a-z_]{1,20}:[a-z0-9_-]{1,40}")  # a reference, such as over:2026-11, never words to show
# How the plan is read from the plan tab's values: by the fixed layout (budget.read_plan), or by the owner's confirmed
# map (sheetmap.read). Either way each line says where its amount sits
PlanOf = Callable[[Sequence[Sequence[object]]], Plan]


class NotAProposal(ValueError):
    """Why a proposal is refused, in field names and numbers only."""


@dataclass(frozen=True)
class Item:
    sheet: str
    range: str
    line: str  # the line's name as plain code read it, so a yes covers the line as well as the cell
    before: str  # the cell's text as it was read
    after: str  # a plain amount, such as 4500 or 4500.50
    why: str


@dataclass(frozen=True)
class Proposal:
    proposal_id: str
    made_at: str
    kind: str
    items: tuple[Item, ...]

    def as_json(self) -> str:
        """Sorted keys, items sorted by range, no spaces: the text the fingerprint is worked out from."""
        body = {"proposal_id": self.proposal_id, "made_at": self.made_at, "kind": self.kind,
                "items": [vars(i) for i in sorted(self.items, key=lambda i: (i.sheet, i.range))]}  # fmt: skip
        return json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False)

    def fingerprint(self) -> str:
        return hashlib.sha256(self.as_json().encode()).hexdigest()


def amount(text: str) -> Decimal:
    """A plain amount of pesos, such as "4500" or "4500.50": digits and at most two after a point, nothing else."""
    if not isinstance(text, str) or not _AMOUNT.fullmatch(text):
        raise NotAProposal("an amount must be digits, with at most two after a point")
    value = Decimal(text)
    if value > AMOUNT_MAX:
        raise NotAProposal(f"an amount must be at most {AMOUNT_MAX}")
    return value


def budget_change(
    values: Sequence[Sequence[object]],
    changes: Sequence[tuple[str, str]],
    why: str,
    proposal_id: str,
    made_at: str,
    plan_of: PlanOf = read_plan,
) -> Proposal:
    """A proposal that sets each named line's monthly amount, from the plan tab as it was read. Each line by its exact
    name, once; an amount that is already the line's is no change and is refused, and so is a line whose month adds
    up several cells, as one cell can't say what each would hold."""
    plan = plan_of(values)
    if plan.problems:
        raise NotAProposal("the plan tab has problems, so no change to it can be proposed")
    if not changes:
        raise NotAProposal("a proposal needs at least one change")
    if len(changes) > CELLS_MAX:
        raise NotAProposal(f"a proposal holds at most {CELLS_MAX} cells")
    by_name = {line.name: line for line in plan.lines}
    items, seen = [], set()
    for n, (name, after) in enumerate(changes, 1):
        line = by_name.get(name)
        if line is None:
            raise NotAProposal(f"change {n}: no line has that exact name")
        if name in seen:
            raise NotAProposal(f"change {n}: that line is changed twice")
        seen.add(name)
        new = amount(after)
        if new == line.monthly:
            raise NotAProposal(f"change {n}: the line already gets that amount")
        cell = amount_cell(values, line)
        if cell is None:
            raise NotAProposal(f"change {n}: that line's month adds up more than one cell")
        items.append(Item(plan.tab, cell, line.name, _text(values, cell), _plain(new), why))
    proposal = Proposal(proposal_id, made_at, "budget_change", tuple(items))
    check(proposal, values, plan_of)
    return proposal


def check(proposal: Proposal, values: Sequence[Sequence[object]], plan_of: PlanOf = read_plan) -> None:
    """Refuses a proposal that isn't a change to monthly amounts of this plan's lines. A proposal read back from
    storage goes through this again, so an item for any other cell, such as a row of her log, can't come in."""
    if proposal.kind not in KINDS:
        raise NotAProposal("that kind of proposal is not one plain code applies")
    if not 1 <= len(proposal.items) <= CELLS_MAX:
        raise NotAProposal(f"a proposal holds 1 to {CELLS_MAX} cells")
    plan = plan_of(values)
    if plan.problems:
        raise NotAProposal("the plan tab has problems, so no change to it can be checked")
    cells = {amount_cell(values, line): line.name for line in plan.lines}
    cells.pop(None, None)
    if len({i.range for i in proposal.items}) != len(proposal.items):
        raise NotAProposal("a cell is changed twice")
    for n, item in enumerate(proposal.items, 1):
        if item.sheet != plan.tab or item.range not in cells:
            raise NotAProposal(f"item {n}: only a line's monthly amount in the plan tab can be changed")
        if cells[item.range] != item.line:
            raise NotAProposal(f"item {n}: that cell is not that line's amount now")
        amount(item.after)
        if not _WHY.fullmatch(item.why):
            raise NotAProposal(f"item {n}: why must be a reference, such as over:2026-11")


def fits(proposal: Proposal, values: Sequence[Sequence[object]]) -> bool:
    """Whether every cell still holds what it held when the proposal was made."""
    return all(_text(values, item.range) == item.before for item in proposal.items)


def _text(values: Sequence[Sequence[object]], cell: str) -> str:
    m = re.fullmatch(r"([A-Z]+)(\d+)", cell)
    col = 0
    for ch in m.group(1):
        col = col * 26 + ord(ch) - 64
    row = int(m.group(2)) - 1
    try:
        v = values[row][col - 1]
    except IndexError:
        return ""
    return "" if v is None else str(v)


def _plain(value: Decimal) -> str:
    """4500 for 4500.00, 4500.5 for 4500.50: one text for one amount, so a fingerprint can't differ by a zero."""
    return format(value.normalize(), "f")
