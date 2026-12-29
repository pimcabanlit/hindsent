"""Her edit card, made on the main Sprite from the edits she gave in a chat turn (`chat.edit_sheet`), against the sheet
as it is now (Pim, Dec 29). Plain code reads each tab the edits touch, as shown and as typed, and checks the edits
again on it, one after another as each leaves the tab for the next: a tab to change is there, a tab to make isn't,
rows to take out are within the tab, and no cell held back is written over or taken out. Then it makes the card
(`sheet_edit.card`): every edit with what it changes as the owner sees it now, and a hash of each tab as typed, so a
yes covers the sheet exactly as the card shows it. It waits for the owner's yes beside her reply (`Edits.propose`, one
waiting at a time).

This only reads. It never loads the code that writes an edit, which only the worker runs (`services/edit_apply.py`).
"""

import uuid
from collections.abc import Callable, Sequence
from datetime import datetime

from sqlalchemy import Engine

from hindsent.domain import chat, sheet_edit
from hindsent.infrastructure.db.owner.repository import Edits
from hindsent.infrastructure.mail import MailError, SheetReader, tab_range
from hindsent.services import limits as limiting

RANGES_A_CALL = 20


def read_tabs(
    sheets: SheetReader, wanted: Sequence[tuple[str, str]]
) -> dict[tuple[str, str], tuple[list, list]]:
    """Each tab asked that is in its file, as shown and as typed: one call for each file's tab names, and two for
    every 20 of its tabs. A tab that isn't there is left out."""
    out: dict[tuple[str, str], tuple[list, list]] = {}
    for file in sheet_edit.FILES:
        names = [tab for f, tab in wanted if f == file]
        if not names:
            continue
        there = set(sheets.tabs(file))
        found = [n for n in dict.fromkeys(names) if n in there]
        for start in range(0, len(found), RANGES_A_CALL):
            part = found[start : start + RANGES_A_CALL]
            ranges = [tab_range(n) for n in part]
            shown = sheets.values(file, ranges)
            typed = sheets.values(file, ranges, formulas=True)
            out |= {(file, n): (s, t) for n, s, t in zip(part, shown, typed, strict=True)}
    return out


def held_cells(file: str, tab: str, shown: list, typed: list) -> set[tuple[int, int]]:
    """The cells she is never shown, (row, col) from 1, as `chat.workbook` holds them back."""
    book = chat.workbook({file: [(tab, shown, typed)]})
    t = book.tabs[0] if book.tabs else None
    if t is None:
        return set()
    if t.cut:
        raise sheet_edit.NotAnEdit("that tab is bigger than a card may touch")
    out = set()
    for place, value in t.cells.items():
        if value == chat.HELD:
            r, c = chat.sheetmap.place(place)
            out.add((r + 1, c + 1))
    return out


def card_now(
    tabs: dict[tuple[str, str], tuple[list, list]], edits: Sequence[sheet_edit.Edit], turn_id: str, card_id: str,
    now: datetime,
) -> sheet_edit.Card:  # fmt: skip
    """The card of these edits on the tabs as just read. Raises NotAnEdit when an edit no longer fits them."""
    order = list(dict.fromkeys((e.file, e.tab) for e in edits))
    typed = {k: (tabs[k][1] if k in tabs else None) for k in order}
    shown = {k: (tabs[k][0] if k in tabs else None) for k in order}
    held = {k: held_cells(*k, *tabs[k]) if k in tabs else set() for k in order}
    seen = [
        sheet_edit.Seen(*k, sheet_edit.seen_hash(typed[k]) if typed[k] is not None else "") for k in order
    ]
    before = []
    for n, e in enumerate(edits, 1):
        k = (e.file, e.tab)
        before.append(sheet_edit.shown_before(shown[k] or [], e))
        typed[k] = sheet_edit.on_tab(typed[k], e, f"edit {n}", held[k])
        held[k] = sheet_edit.moved_held(held[k], e)
        shown[k] = sheet_edit.shown_after(shown[k], e)
    return sheet_edit.card(card_id, now.isoformat(timespec="seconds"), f"chat:{turn_id}", edits, before, seen)


def make_card(engine: Engine, turn_id: str, edits: Sequence[sheet_edit.Edit], reader: Callable[[], SheetReader],
              now: datetime) -> dict[str, str]:  # fmt: skip
    """Her edit card as one waiting for the owner's yes, made by plain code from the tabs as they are now: the edits
    she gave, nothing else. What her reply keeps of it: the card's ID, or our word for why there is no card."""
    try:
        sheets = reader()
        tabs = read_tabs(sheets, [(e.file, e.tab) for e in edits])
        made = card_now(tabs, edits, turn_id, f"ed_{uuid.uuid4().hex[:20]}", now)
    except sheet_edit.NotAnEdit:
        return {"edit_refused": "changed"}
    except limiting.ComposioDayCap:
        return {"edit_refused": "composio_cap"}
    except MailError:
        return {"edit_refused": "sheets_unreadable"}
    return {"edit": Edits(engine).propose(made, turn_id, now).id}
