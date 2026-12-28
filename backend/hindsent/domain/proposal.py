"""A proposed change to the plan: exact cells, what each holds now and what it would hold (docs/architecture.md, The
proposal).

What the owner approves is this, not an idea. It holds only monthly amounts of the plan's lines, each with the cell's
text as it was read, so a cell the owner changed since makes the proposal no longer fit. Nothing here writes: applying a
proposal after the owner's yes is the worker's job (`services/apply.py`), which works the fingerprint out again from
the sheet as it is right before it writes (`as_now`), so a yes covers exactly the cells, lines and amounts it was
given. Until then a proposal changes no count: plain code goes on counting the plan as the sheet holds it
(`standing.py`).
"""

import hashlib
import json
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation

from .budget import Plan, amount_cell, read_plan

CELLS_MAX = 50  # cells in one proposal (architecture.md, Limits)
AMOUNT_MAX = Decimal(10_000_000)  # a monthly amount above this is a slip, not a plan
KINDS = ("budget_change",)
APPROVAL_LASTS = timedelta(hours=24)  # a yes works once, within a day (architecture.md, The proposal)
TEXT_MAX = 80  # a line's name or a cell's text kept in a proposal, as a title (budget.MAX_TEXT)
_ID = re.compile(r"pr_[0-9a-f]{20}")
_CELL = re.compile(r"[A-Z]{1,2}[1-9][0-9]{0,4}")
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


def from_json(text: str) -> Proposal:
    """A proposal as stored, read back in its fixed fields, or NotAProposal. Its fingerprint is worked out from this
    text, so reading it back changes nothing in it: anything that isn't the shape `as_json` writes is refused."""
    try:
        body = json.loads(text)
    except (ValueError, TypeError):
        raise NotAProposal("a stored proposal isn't JSON") from None
    if not isinstance(body, dict) or set(body) != {"proposal_id", "made_at", "kind", "items"}:
        raise NotAProposal("a stored proposal has other fields")
    items = body["items"]
    if not isinstance(items, list) or not 1 <= len(items) <= CELLS_MAX:
        raise NotAProposal(f"a proposal holds 1 to {CELLS_MAX} cells")
    fields = {"sheet", "range", "line", "before", "after", "why"}
    if not all(
        isinstance(i, dict) and set(i) == fields and all(isinstance(v, str) for v in i.values())
        for i in items
    ):
        raise NotAProposal("a stored proposal's items have other fields")
    if not all(isinstance(body[k], str) for k in ("proposal_id", "made_at", "kind")):
        raise NotAProposal("a stored proposal's fields aren't text")
    p = Proposal(body["proposal_id"], body["made_at"], body["kind"], tuple(Item(**i) for i in items))
    if p.as_json() != text:
        raise NotAProposal("a stored proposal isn't written the way its fingerprint is worked out")
    return shaped(p)


def shaped(p: Proposal) -> Proposal:
    """Refuses a proposal whose fields are out of shape, whatever the sheet holds: its ID, its time, each cell named as
    one cell, each line's name and cell's text capped, and each amount a plain one."""
    if not _ID.fullmatch(p.proposal_id):
        raise NotAProposal("a proposal's ID is out of shape")
    try:
        made = datetime.fromisoformat(p.made_at)
    except ValueError:
        raise NotAProposal("a proposal's time is out of shape") from None
    if made.tzinfo is None:
        raise NotAProposal("a proposal's time has no zone")
    if p.kind not in KINDS:
        raise NotAProposal("that kind of proposal is not one plain code applies")
    for n, item in enumerate(p.items, 1):
        if not _CELL.fullmatch(item.range):
            raise NotAProposal(f"item {n}: a cell is named as one cell, such as B7")
        if not (
            1 <= len(item.sheet) <= TEXT_MAX
            and 1 <= len(item.line) <= TEXT_MAX
            and len(item.before) <= TEXT_MAX
        ):
            raise NotAProposal(f"item {n}: a tab, a line or a cell's text is too long to keep")
        if "\x00" in item.sheet + item.line + item.before:
            raise NotAProposal(f"item {n}: a text holds a NUL")
        amount(item.after)
        if _plain(Decimal(item.after)) != item.after:
            raise NotAProposal(f"item {n}: an amount is written one way only, such as 4500 for 4500.00")
        if not _WHY.fullmatch(item.why):
            raise NotAProposal(f"item {n}: why must be a reference, such as over:2026-11")
    return p


def as_now(proposal: Proposal, values: Sequence[Sequence[object]], plan_of: PlanOf = read_plan) -> Proposal:
    """The same proposal, with each cell's text and line as the plan tab holds them now. Its fingerprint is the
    approved one only if nothing it covers changed since: a cell's text, or which line the cell is the amount of."""
    plan = plan_of(values)
    if plan.problems:
        raise NotAProposal("the plan tab has problems, so no change to it can be checked")
    cells = {amount_cell(values, line): line.name for line in plan.lines}
    cells.pop(None, None)
    items = []
    for n, item in enumerate(proposal.items, 1):
        if item.range not in cells or item.sheet != plan.tab:
            raise NotAProposal(f"item {n}: that cell is no line's amount now")
        items.append(
            Item(item.sheet, item.range, cells[item.range], _text(values, item.range), item.after, item.why)
        )
    return Proposal(proposal.proposal_id, proposal.made_at, proposal.kind, tuple(items))


def number(text: str) -> int | float:
    """A plain amount as the number written to the cell: 4500 as a whole number, 4500.5 as one with a point, so the
    sheet holds a number its sums count, never a text."""
    value = amount(text)
    return int(value) if value == value.to_integral_value() else float(value)


def same(typed: object, text: str) -> bool:
    """Whether a cell as typed holds this plain amount, as a number: 4500 and 4500.0 both do, the text "4500" doesn't."""
    if isinstance(typed, bool) or not isinstance(typed, int | float):
        return False
    try:
        return Decimal(str(typed)) == amount(text)
    except (InvalidOperation, NotAProposal):
        return False


def worked_out(typed: object) -> bool:
    """A cell as typed that Sheets works out from others: a formula. An approved change never writes over one."""
    return isinstance(typed, str) and typed.startswith("=")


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


def place(cell: str) -> tuple[int, int]:
    """A cell such as B7 as (column, row), each from 0."""
    m = re.fullmatch(r"([A-Z]+)(\d+)", cell)
    col = 0
    for ch in m.group(1):
        col = col * 26 + ord(ch) - 64
    return col - 1, int(m.group(2)) - 1


def text(values: Sequence[Sequence[object]], cell: str) -> str:
    """A cell's text in a read, "" when Sheets left it out."""
    return _text(values, cell)


def _text(values: Sequence[Sequence[object]], cell: str) -> str:
    col, row = place(cell)
    col += 1
    try:
        v = values[row][col - 1]
    except IndexError:
        return ""
    return "" if v is None else str(v)


def _plain(value: Decimal) -> str:
    """4500 for 4500.00, 4500.5 for 4500.50: one text for one amount, so a fingerprint can't differ by a zero."""
    return format(value.normalize(), "f")
