"""Writing an edit card the owner approved in the chat, and undoing it (Pim, Dec 29; `domain/sheet_edit.py`). On the
main Sprite only, run by the worker (services/worker.py), never by the chat, her site or the daily run: a test fails
if any of them can load this file.

- **Write.** The card as stored must be the one the owner said yes to: its fingerprint, worked out again from its
  stored text, is the yes's, and the yes is taken once, within a day. Then each tab it touches is read again, as
  typed: only if every one hashes as it did when the card was made, so nothing the card showed changed, is anything
  written. Each edit then saves what it changes as typed (`Edits.sent`) before it is written, is written, and is read
  back: only when the tab holds what it should is the edit done, with what it left saved for its undo, and the next
  one written. One that doesn't come back as written stops the card there, for the owner to undo.
- **Undo.** Walks the edits backwards and puts back what each changed, only where the sheet still holds what that edit
  left: a cell the owner changed since stays as they made it, and is counted; rows or a tab are taken out only while
  they hold exactly what was written, and rows taken out are put back where they were only while the rows around them
  are as the edit left them. Once an edit of a tab is left, the edits before it on that tab are left too, as their
  rows may have moved. Running it twice changes nothing more.

What it can't finish stops where it is and says so. What it returns is counts and our words.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import Engine

from hindsent.domain import sheet_edit
from hindsent.domain.sheet_edit import Edit, NotAnEdit, Value
from hindsent.infrastructure.db.owner.repository import Edits, EditStep
from hindsent.infrastructure.mail import SheetEditor


@dataclass(frozen=True)
class Result:
    state: str  # done, refused or stopped: how the job ends
    outcome: str  # a word of ours: applied, undone, changed, expired, used, not_written, a fault's kind
    total: int = 0  # edits
    done: int = 0  # written, or put back
    kept: int = 0  # left as the owner made them


def _kind(fault: Exception) -> str:
    """A fault's kind as a word of ours, such as unavailable or wrong_sheet."""
    out = "".join("_" + c.lower() if c.isupper() else c for c in type(fault).__name__).lstrip("_")
    return out if out.replace("_", "").isalpha() and len(out) <= 40 else "fault"


Tabs = dict[tuple[str, str], list | None]  # (file, tab) -> its cells as typed, or None for a tab not there


class Stop(Exception):
    """The card stops here, for a reason that is one of our words."""


def _read(editor: SheetEditor, tabs: Tabs, file: str, tab: str) -> list | None:
    names = set(editor.tabs(file))
    tabs[(file, tab)] = editor.typed(file, tab) if tab in names else None
    return tabs[(file, tab)]


def _block(rows: Sequence[Sequence[Value]]) -> list[list[str]]:
    """Rows as typed, each as wide as the widest, empty cells filled in."""
    width = max(len(r) for r in rows)
    return [[v.entered() for v in r] + [""] * (width - len(r)) for r in rows]


def _cells(grid: list | None, row: int, col: int, rows: int, cols: int) -> list[list]:
    return [[sheet_edit.at(grid or [], row + dr, col + dc) for dc in range(cols)] for dr in range(rows)]


def _write(editor: SheetEditor, e: Edit) -> None:
    if e.do == "set":
        editor.put(e.file, e.tab, e.row, e.col, _block(e.values))
    elif e.do == "insert_rows":
        editor.insert_rows(e.file, e.tab, e.row, len(e.values))
        if any(v.kind != "empty" for r in e.values for v in r):
            editor.put(e.file, e.tab, e.row, 1, _block(e.values))
    elif e.do == "delete_rows":
        editor.delete_rows(e.file, e.tab, e.row, e.count)
    else:
        editor.add_tab(e.file, e.tab)
        if any(v.kind != "empty" for r in e.values for v in r):
            editor.put(e.file, e.tab, 1, 1, _block(e.values))


def _saved(e: Edit, before: list | None) -> dict:
    """What `e` changes, as typed, saved before it is written."""
    if e.do == "set":
        return {"was": _cells(before, e.row, e.col, len(e.values), e.width)}
    if e.do == "delete_rows":
        return {"rows": [sheet_edit.row_of(before or [], r) for r in range(e.row, e.row + e.count)]}
    if e.do == "insert_rows":
        return {"below": sheet_edit.row_of(before or [], e.row)}  # the row the new ones push down
    return {}


def _left(e: Edit, before: list | None, after: list | None) -> tuple[bool, dict]:
    """Whether the tab holds what `e` should have left, from the tab as typed before and after it; and what it left,
    for its undo."""
    if after is None:
        return False, {}
    if e.do == "set":
        got = _cells(after, e.row, e.col, len(e.values), e.width)
        ok = all(v.holds(got[dr][dc]) for dr, r in enumerate(e.values) for dc, v in enumerate(r))
        return ok, {"got": got}
    if e.do == "insert_rows":
        n = len(e.values)
        got = [sheet_edit.row_of(after, r) for r in range(e.row, e.row + n)]
        ok = all(sheet_edit.holds_row(after, e.row + i, r) for i, r in enumerate(e.values))
        ok &= sheet_edit.same_row(sheet_edit.row_of(after, e.row + n), sheet_edit.row_of(before or [], e.row))
        return ok, {"got": got}
    if e.do == "delete_rows":
        below = sheet_edit.row_of(after, e.row)
        ok = sheet_edit.same_row(below, sheet_edit.row_of(before or [], e.row + e.count))
        above = sheet_edit.row_of(after, e.row - 1) if e.row > 1 else []
        ok &= e.row == 1 or sheet_edit.same_row(above, sheet_edit.row_of(before or [], e.row - 1))
        return ok, {"above": above, "below": below}
    got = sheet_edit.trimmed(after)
    ok = len(got) <= len(e.values) and all(
        sheet_edit.holds_row(after, i, r) for i, r in enumerate(e.values, 1)
    )
    return ok, {"got": got}


def apply(engine: Engine, editor: SheetEditor, edit_id: str, now: datetime) -> Result:
    """The owner's yes on an edit card, written edit by edit after the checks above. Our word for how it ended."""
    book = Edits(engine)
    stored = book.get(edit_id)
    if stored is None or stored.state != "approved":
        return Result("refused", "not_approved")
    try:
        card = stored.card
    except NotAnEdit:
        book.move(edit_id, ("approved",), "refused", now, "changed")
        return Result("refused", "changed")
    total = len(card.edits)
    if card.fingerprint() != stored.fingerprint:
        book.move(edit_id, ("approved",), "refused", now, "changed")
        return Result("refused", "changed", total)
    if not book.take(edit_id, stored.fingerprint, now):
        why = "used" if stored.used_at is not None else "expired"
        book.move(edit_id, ("approved",), "refused", now, why)
        return Result("refused", why, total)
    tabs: Tabs = {}
    try:
        for s in card.seen:
            grid = _read(editor, tabs, s.file, s.tab)
            if (sheet_edit.seen_hash(grid) if grid is not None else "") != s.hash:
                book.move(edit_id, ("approved",), "refused", now, "changed")
                return Result("refused", "changed", total)
    except NotAnEdit:
        book.move(edit_id, ("approved",), "refused", now, "changed")
        return Result("refused", "changed", total)
    except Exception as fault:  # noqa: BLE001 - nothing was written: the card waits on no one, refused as unreadable
        book.move(edit_id, ("approved",), "refused", now, _kind(fault))
        return Result("refused", _kind(fault), total)
    done = 0
    for n, e in enumerate(card.edits, 1):
        key = (e.file, e.tab)
        before = tabs.get(key)
        saved = _saved(e, before)
        book.sent(edit_id, n, saved, now)
        try:
            _write(editor, e)
            after = _read(editor, tabs, *key)
        except Exception as fault:  # noqa: BLE001 - its kind only: what a call carried never reaches a word of ours
            book.move(edit_id, ("approved",), "stopped", now, _kind(fault))
            return Result("stopped", _kind(fault), total, done)
        ok, left = _left(e, before, after)
        book.step(edit_id, n, ("sent",), "done" if ok else "sent", now, saved | left)
        if not ok:
            book.move(edit_id, ("approved",), "stopped", now, "not_written")
            return Result("stopped", "not_written", total, done)
        done += 1
    book.move(edit_id, ("approved",), "applied", now, "applied")
    return Result("done", "applied", total, done)


def settle(engine: Engine, edit_id: str, now: datetime) -> None:
    """A card a crash left halfway: it stops there, for the owner to undo."""
    Edits(engine).move(edit_id, ("approved",), "stopped", now, "crashed")


# Undo


def _undo_set(editor: SheetEditor, e: Edit, step: EditStep, grid: list, moved: bool) -> tuple[int, int]:
    """Puts back each cell that still holds what the edit left. Gives (cells put back, cells kept)."""
    was, got = step.saved.get("was"), step.saved.get("got")
    if not isinstance(was, list):
        raise Stop("nothing_saved")
    ours = []
    for dr, r in enumerate(e.values):
        for dc, v in enumerate(r):
            now_ = sheet_edit.at(grid, e.row + dr, e.col + dc)
            mine = (
                sheet_edit.holds_typed(now_, got[dr][dc], moved) if isinstance(got, list) else v.holds(now_)
            )
            ours.append((dr, dc, mine))
    back = [(dr, dc) for dr, dc, mine in ours if mine]
    if len(back) == len(ours):
        editor.put(e.file, e.tab, e.row, e.col, [[sheet_edit.typed_value(x) for x in r] for r in was])
    else:
        for dr, dc in back:
            editor.put(e.file, e.tab, e.row + dr, e.col + dc, [[sheet_edit.typed_value(was[dr][dc])]])
    if back:
        after = editor.typed(e.file, e.tab)
        if not all(
            sheet_edit.holds_typed(sheet_edit.at(after, e.row + dr, e.col + dc), was[dr][dc], moved)
            for dr, dc in back
        ):
            raise Stop("not_put_back")
    return len(back), len(ours) - len(back)


def _rows_hold(grid: list, first: int, rows: Sequence[Sequence[object]], moved: bool = False) -> bool:
    for i, want in enumerate(rows):
        have = sheet_edit.row_of(grid, first + i)
        if len(have) != len(want) or not all(
            sheet_edit.holds_typed(h, w, moved) for h, w in zip(have, want, strict=True)
        ):
            return False
    return True


def _undo_insert(editor: SheetEditor, e: Edit, step: EditStep, grid: list, moved: bool) -> bool:
    """Takes out the rows it put in, if they hold what it left. Rows sent with no answer count as its own when each
    is empty or holds what it typed, and the row they pushed down is right below them, so a row that was never put in
    is never taken out."""
    got, below = step.saved.get("got"), step.saved.get("below")
    n = len(e.values)
    if isinstance(got, list) and len(got) == n:
        mine = _rows_hold(grid, e.row, got, moved)
    elif isinstance(below, list) and below:
        mine = all(not sheet_edit.row_of(grid, e.row + i) or sheet_edit.holds_row(grid, e.row + i, r)
                   for i, r in enumerate(e.values))  # fmt: skip
        mine &= sheet_edit.same_row(sheet_edit.row_of(grid, e.row + n), below)
    else:
        mine = all(sheet_edit.holds_row(grid, e.row + i, r) for i, r in enumerate(e.values))
    if not mine:
        return False
    editor.delete_rows(e.file, e.tab, e.row, n)
    return True


def _undo_delete(editor: SheetEditor, e: Edit, step: EditStep, grid: list, moved: bool) -> bool:
    rows, above, below = (step.saved.get(k) for k in ("rows", "above", "below"))
    if step.state != "done" or not isinstance(rows, list) or not isinstance(below, list):
        return False
    if not sheet_edit.same_row(sheet_edit.row_of(grid, e.row), below):
        return False
    if e.row > 1 and not sheet_edit.same_row(sheet_edit.row_of(grid, e.row - 1), above or []):
        return False
    editor.insert_rows(e.file, e.tab, e.row, e.count)
    width = max((len(r) for r in rows), default=0)
    if width:
        block = [[sheet_edit.typed_value(x) for x in r] + [""] * (width - len(r)) for r in rows]
        editor.put(e.file, e.tab, e.row, 1, block)
    after = editor.typed(e.file, e.tab)
    if not _rows_hold(after, e.row, rows, moved):
        raise Stop("not_put_back")
    return True


def _undo_tab(editor: SheetEditor, e: Edit, step: EditStep, grid: list | None, moved: bool) -> bool:
    if grid is None:
        return False
    got = step.saved.get("got")
    mine = (_rows_hold(grid, 1, got, moved) and len(sheet_edit.trimmed(grid)) == len(got) if isinstance(got, list)
            else all(sheet_edit.holds_row(grid, i, r) for i, r in enumerate(e.values, 1))
            and len(sheet_edit.trimmed(grid)) <= len(e.values))  # fmt: skip
    if not mine:
        return False
    editor.delete_tab(e.file, e.tab)
    return True


def undo(engine: Engine, editor: SheetEditor, edit_id: str, now: datetime) -> Result:
    """Puts back what the card changed, newest edit first, as above. Our word for how it ended, with the edits put
    back and the edits (or cells of one) left as the owner made them."""
    book = Edits(engine)
    stored = book.get(edit_id)
    if stored is None or stored.state not in ("applied", "stopped"):
        return Result("refused", "not_applied")
    card = stored.card
    steps = [s for s in book.steps(edit_id) if s.state in ("done", "sent")]
    done = kept = 0
    left: set[tuple[str, str]] = set()  # tabs where an edit was left, so the edits before it are left too
    tabs: Tabs = {}
    moved = {
        (e.file, e.tab) for e in card.edits if e.do in ("insert_rows", "delete_rows")
    }  # its formulas moved
    for step in reversed(steps):
        e = card.edits[step.position - 1]
        key = (e.file, e.tab)
        try:
            if key in left:
                book.step(
                    edit_id, step.position, ("done", "sent"), "kept", now, kept=max(e.cells, e.count, 1)
                )
                kept += 1
                continue
            grid = _read(editor, tabs, *key)
            if e.do == "set":
                if grid is None:
                    back, cells_kept = 0, e.cells
                else:
                    back, cells_kept = _undo_set(editor, e, step, grid, key in moved)
                state = "undone" if back else "kept"
                book.step(edit_id, step.position, ("done", "sent"), state, now, kept=cells_kept)
                done, kept = done + (1 if back else 0), kept + (0 if back else 1)
                continue
            if e.do == "add_tab":
                restored = _undo_tab(editor, e, step, grid, key in moved)
            else:
                undoing = _undo_insert if e.do == "insert_rows" else _undo_delete
                restored = grid is not None and undoing(editor, e, step, grid, key in moved)
            if restored:
                book.step(edit_id, step.position, ("done", "sent"), "undone", now)
                done += 1
            else:
                book.step(
                    edit_id, step.position, ("done", "sent"), "kept", now, kept=max(e.cells, e.count, 1)
                )
                kept += 1
                left.add(key)
        except Stop as why:
            return Result("stopped", str(why), len(steps), done, kept)
        except Exception as fault:  # noqa: BLE001 - its kind only
            return Result("stopped", _kind(fault), len(steps), done, kept)
    book.move(edit_id, ("applied", "stopped"), "undone", now, "undone")
    return Result("done", "undone", len(steps), done, kept)
