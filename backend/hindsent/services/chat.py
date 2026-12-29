"""The chat's turns, on the main Sprite (Pim, Dec 28). What she may read, her tools and the check of her reply are in
`domain/chat.py`; her step on a fork is `rehearsal chat`.

The owner writes on her site (`/chat`), which only keeps the message in owner.db (`Chats.ask`): her site can't reach
the sheets or Fly. This service looks for a waiting turn every second (`serve`), and for each:

1. **Waits for her morning run.** While the daily run or a worker's job holds her log's lock, or in the minutes before
   7:00 Manila, a turn waits, so a chat's fork never takes the one the 7:00 run needs (Fly allows three Sprites).
2. **Checks her limits and the pause** (`services/limits.py`). A paused Fleur, or one at her day's or hour's cap,
   answers with our words why, and nothing is spent.
3. **Reads both files whole**, every tab of the budget sheet and of the planner, as shown and as typed (formulas), and
   keeps them for a few minutes so a conversation doesn't read them each turn. Every call has its diary line and counts
   against her day's Composio cap. What she may see of them is `chat.workbook`: secrets held back.
4. **Runs her turn on a fresh fork** (`Rehearsals.task("chat")`), with the owner's message, the chat so far and the
   workbook, within the turn's own spend and time.
5. **Checks her reply again here.** Her tool calls are replayed on the same workbook without Claude (`chat.replay`),
   so a result she points at is one plain code made here, and `chat.render` checks every marker and every digit again
   before her words are kept. Her code runs again here too, in plain code's own small Python (`workings`), which
   can only read the workbook. A reply that fails is never shown; the owner sees our words why.
6. **Makes her card**, when she suggested a change (`suggest_change`): the plan tab is read again, and plain code makes
   a proposal of exactly those lines and amounts against it as it is now (`proposal.budget_change`), which waits for
   the owner's yes like any other (`Approvals.propose`, one waiting at a time). Her site shows it as a card beside her
   reply, with Approve and Not now, and only the worker applies it, after that yes. This service never loads the code
   that writes a change (`services/apply.py`); a card that no longer fits the plan tab is never made, and the page
   says so.
7. **Keeps what the owner told her they paid**, when she logged it (`log_expense`): each expense as plain code checked
   it against the owner's own message, kept with her reply. Plain code can't tell a payment from a question, so her
   site shows each under her reply with "Log it", and only that press asks the worker's job to write it; only the
   worker writes her log, under its lock, and her site then offers an Undo.
8. **Keeps what the owner told her to remember**, when she kept it (`remember`): each note their own words in this
   message, as plain code checked them, kept with her reply. Her site shows each with "Remember it", and only that
   press makes the notes; the owner can forget each on her memory page.
9. **Keeps the reply** in `chat_turns`, with the code she ran for it, which her diary's run page shows, and writes one
   `task` line in her diary, counts and IDs only, with its cost, so her limits count the chat too. Her calls on the
   fork have their `model_call` and `tool_call` lines (`trace.py`).

`python -m hindsent.services.chat --settings F serve` runs it, `once` does one look, `ask TEXT` asks as her site does,
and `show` prints the last turns, the owner's words and hers, on the main Sprite only.
"""

import argparse
import contextvars
import json
import sys
import time
import uuid
from collections.abc import Callable, Mapping
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path

from pydantic import Field, ValidationError
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import Engine

from hindsent.core.settings import Settings
from hindsent.domain import chat, chat_mail, notes, proposal, receipts, sheetmap
from hindsent.domain.budget import PLAN_TAB, amount_cell, read_plan
from hindsent.domain.receipts import MANILA
from hindsent.infrastructure.db.engine import open_db
from hindsent.infrastructure.db.owner.migrate import owner_db, upgrade_owner
from hindsent.infrastructure.db.owner.repository import (
    Approvals,
    Chats,
    ChatTurn,
    Diary,
    DiaryLine,
    SheetMaps,
    job,
)
from hindsent.infrastructure.db.owner.tables import CHAT_REPLY
from hindsent.infrastructure.mail import (
    MailError,
    MailReader,
    MailSettings,
    SheetReader,
    SheetSettings,
    sprite_gateway,
    tab_range,
)
from hindsent.infrastructure.memory import Memory, MemorySettings
from hindsent.infrastructure.memory import sprite_gateway as memory_gateway
from hindsent.infrastructure.sprites import (
    NotForked,
    Rehearsals,
    RehearsalSettings,
    SpriteError,
    TooBig,
    post_here,
    run_here,
    stream_here,
)
from hindsent.services import edit_card, logbook, plan_tab
from hindsent.services import limits as limiting
from hindsent.services.trace import Tracer

LOOK_EVERY = (
    0.5  # seconds between looks for a turn: a message waits half a second on average before she starts
)
RANGES_A_CALL = 20  # as SheetReader.values takes
MILLION = 1_000_000
FAULTS = {
    "refused", "cut_off", "no_answer", "too_many_steps", "too_long", "too_slow", "too_expensive", "unavailable",
    "rejected", "tool_failed",
}  # fmt: skip
# minutes before and after 7:00 Manila in which no turn starts, so the daily run has its fork and its lock: a turn
# takes at most ChatSettings.turn_seconds, so one started before stops before 7:00
CODE_ROOM = 200  # characters kept free in a turn's row beside her code
QUIET_AROUND_SEVEN = 8  # a turn that searches mail takes two forks (`chat_records.with_mail`)
# Her memory's first search after a quiet spell can hang until Fly's gateway gives up at 15 s, then the next try answers
# in half a second (seen live, Dec 28), so in a turn each try waits 5 s, and there are two
MEMORY_IN_A_TURN = {"timeout_seconds": 5.0, "tries": 2}


class ChatSettings(BaseSettings):
    """The chat's own limits. None is a secret."""

    model_config = SettingsConfigDict(env_prefix="HINDSENT_CHAT_", extra="ignore")

    turn_dollars: float = Field(0.5, gt=0, le=2)  # what one turn may spend on Claude
    turn_seconds: int = Field(
        150, ge=120, le=300
    )  # how long one turn's fork may take, the model a minute less
    keep_minutes: int = Field(10, ge=0, le=60)  # how long both files, once read, serve the next turns
    tries_max: int = Field(30, ge=1, le=100)  # looks a turn waits for a fork before it fails as busy


class ChatFault(Exception):
    """Her turn ended without a reply. `reason` is a word of ours, never her words."""

    def __init__(self, reason: str, used: tuple[int, int, int] = (0, 0, 0), known: bool = False):
        super().__init__(reason)
        self.reason, self.used, self.known = reason, used, known


class WantsMail(Exception):
    """Her fork ended its part of the turn by asking for searches of the mailbox (`chat_mail.MailAsk`), checked for
    its shape only. What that part used is known."""

    def __init__(self, asked: chat_mail.MailAsk, used: tuple[int, int, int], steps: int):
        super().__init__("wants_mail")
        self.asked, self.used, self.steps = asked, used, steps


@dataclass(frozen=True)
class Thought:
    """What came back from her fork, untrusted until it is checked here."""

    reply: chat.Reply
    calls: list
    tokens_in: int
    tokens_out: int
    cost: int  # millionths of a dollar
    steps: int
    turn: chat.Turn | None = (
        None  # the turn she answered, when it isn't the one given: with the mail she asked for
    )
    counts: Mapping[str, int] = field(default_factory=dict)  # for the turn's diary line


Thinker = Callable[..., Thought]  # (turn, step=None): `step` is handed each of her step lines as she works
# Her records for a turn: the owner's message and now give the tabs to add, what she may do with the mailbox, and counts
Desk = Callable[[str, datetime], tuple[tuple[chat.Tab, ...], chat_mail.Mail, Mapping[str, int]]]
Files = dict[str, list[tuple[str, list[list], list[list]]]]


def read_files(reader: Callable[[], SheetReader]) -> Files:
    """Every tab of each file the settings name, as shown and as typed, in its order: one call for its tabs and two for
    every 20 of them. Both files are read at once, each in its own thread with a reader of its own, so a turn waits for
    the slower one only (Pim, Dec 28: answers took too long); each call keeps its diary line under the turn's job."""
    first = reader()

    def one(file: str, sheets: SheetReader) -> list[tuple[str, list[list], list[list]]]:
        names = sheets.tabs(file)[: chat.TABS_MAX]
        tabs = []
        for start in range(0, len(names), RANGES_A_CALL):
            part = names[start : start + RANGES_A_CALL]
            ranges = [tab_range(n) for n in part]
            shown = sheets.values(file, ranges)
            typed = sheets.values(file, ranges, formulas=True)
            tabs += [(n, s, t) for n, s, t in zip(part, shown, typed, strict=True)]
        return tabs

    wanted = [f for f in chat.FILES if first.has(f)]
    if not wanted:
        return {}
    with ThreadPoolExecutor(len(wanted)) as pool:
        reading = [
            pool.submit(contextvars.copy_context().run, one, f, first if n == 0 else reader())
            for n, f in enumerate(wanted)
        ]
        return {f: r.result() for f, r in zip(wanted, reading, strict=True)}


Links = dict[str, tuple[str, dict[str, int]]]  # file -> (its spreadsheet's ID, each tab's gid)


def read_links(sheets: SheetReader) -> Links:
    """Each file's spreadsheet ID and its tabs' numbers, for links to the cells behind a number: one call a file."""
    return {file: sheets.tab_ids(file) for file in chat.FILES if sheets.has(file)}


def with_links(shown: dict, links: Links) -> dict:
    """Her reply as kept, with what her site needs to link each source to its cells in Google Sheets: the IDs of the
    spreadsheets and the numbers of the tabs its sources name, and nothing else. They stay in the owner's own database
    and never reach a fork, Claude or her diary."""
    used: dict[str, dict] = {}
    for s in shown["sources"]:
        for file, tab in [(p[0], p[1]) for p in s.get("places", ())] or [(s["file"], s["tab"])]:
            if file in links and tab in links[file][1]:
                used.setdefault(file, {"id": links[file][0], "tabs": {}})["tabs"][tab] = links[file][1][tab]
    return shown | ({"sheets": used} if used else {})


def plan_lines(engine: Engine, files: Files, book: chat.Workbook) -> chat.PlanLines | None:
    """The plan's lines a card may change, read from the budget sheet's tabs as just read, the way the daily run reads
    its plan: by the owner's confirmed map, or the fixed layout before any map. None when there is no plan tab, or
    when plain code can't read it whole, as no change to it could then be checked. A line whose name she may not see
    in the workbook (`book`: a cell held back, or beside a word like "password") or that holds a code or a long
    number is left out, so the plan never shows her what her tabs hold back."""
    budget = {name: (shown, typed) for name, shown, typed in files.get("budget", ())}
    confirmed = SheetMaps(engine).confirmed()
    if confirmed is not None:
        m = sheetmap.Map.from_json(confirmed.body)
        if m.tab not in budget:
            return None
        shown, typed = budget[m.tab]
        plan = sheetmap.read(m, shown, typed, confirmed.layout)
    elif PLAN_TAB in budget:
        shown = budget[PLAN_TAB][0]
        plan = read_plan(shown)
    else:
        return None
    if plan.problems:
        return None
    tab = book.tab("budget", plan.tab)
    seen = [] if tab is None else [v for v in tab.cells.values() if v != chat.HELD]

    def may_see(name: str) -> bool:
        return (
            any(v.startswith(name) for v in seen)
            and not sheetmap.secret(name)
            and receipts.mask(name) == name
            and not notes.sensitive(name)
        )

    lines = tuple(
        chat.PlanLine(x.name, x.monthly, c)
        for x in plan.lines
        if may_see(x.name) and (c := amount_cell(shown, x))
    )
    return chat.PlanLines(plan.tab, lines[: chat.PLAN_LINES_MAX]) if lines else None


PlanTabNow = Callable[[], plan_tab.PlanTab]


def make_card(
    engine: Engine, turn_id: str, changes: list[tuple[str, str]], read: PlanTabNow, now: datetime
) -> dict[str, str]:
    """Her card as a proposal waiting for the owner's yes, made by plain code from the plan tab as it is now: the
    lines she named and the amounts she gave, nothing else. What her reply keeps of it: the proposal's ID, or our
    word for why there is no card."""
    try:
        tab = read()
        made = proposal.budget_change(
            tab.shown, changes, f"chat:{turn_id}", f"pr_{uuid.uuid4().hex[:20]}", now.isoformat(timespec="seconds"),
            tab.plan_of,
        )  # fmt: skip
    except (proposal.NotAProposal, plan_tab.NoPlanTab):
        return {"card_refused": "changed"}
    except limiting.ComposioDayCap:
        return {"card_refused": "composio_cap"}
    except MailError:
        return {"card_refused": "sheets_unreadable"}
    return {"card": Approvals(engine).propose(made, turn_id, now).id}


class Kept:
    """Both files as last read (or their links), for `keep_minutes`, so the turns of one conversation read them once."""

    def __init__(self, read: Callable[[], Files], minutes: int, clock: Callable[[], datetime]):
        self._read, self._minutes, self._clock = read, minutes, clock
        self._files: Files | None = None
        self._at: datetime | None = None

    def __call__(self) -> Files:
        now = self._clock()
        if self._files is None or self._at is None or now - self._at > timedelta(minutes=self._minutes):
            self._files, self._at = self._read(), now
        return self._files


def _used(used: object) -> tuple[int, int, int, int]:
    """Tokens in, tokens out, millionths of a dollar and steps, from the model module's `Used`."""
    if not isinstance(used, dict):
        return 0, 0, 0, 0

    def whole(name: str) -> int:
        value = used.get(name)
        return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else 0

    dollars = used.get("dollars")
    cost = round(dollars * MILLION) if isinstance(dollars, int | float) and 0 <= dollars < 1_000 else 0
    tokens_in = whole("tokens_new") + whole("tokens_saved") + whole("tokens_cached")
    return tokens_in, whole("tokens_out"), cost, whole("steps")


def fork_thinker(rehearsals: Rehearsals, settings: ChatSettings) -> Thinker:
    """Her turn on a fresh fork. What the fork printed is checked for its shape only: the reply is checked against the
    workbook by the caller (`run_turn`)."""

    def think(turn: chat.Turn, step: Callable[[dict], None] | None = None) -> Thought:
        code, printed = rehearsals.task(
            "chat", chat.to_json(turn), settings.turn_dollars, settings.turn_seconds, step=step
        )
        try:
            answer = json.loads(printed)
        except ValueError:
            answer = None
        if not isinstance(answer, dict):
            raise ChatFault("no_answer")
        tokens_in, tokens_out, cost, steps = _used(answer.get("used"))
        known = isinstance(answer.get("used"), dict)
        used = (tokens_in, tokens_out, cost)
        if code == 0 and known and "mail" in answer and "reply" not in answer:
            try:
                asked = chat_mail.MailAsk.model_validate(answer["mail"])
            except ValidationError:
                raise ChatFault("rejected", used, known) from None
            raise WantsMail(asked, used, steps)
        if code != 0 or "reply" not in answer:
            fault = answer.get("fault")
            raise ChatFault(fault if fault in FAULTS else "no_answer", used, known)
        calls = answer.get("calls")
        try:
            reply = chat.Reply.model_validate(answer["reply"])
        except ValidationError:
            raise ChatFault("rejected", used, known) from None
        if not isinstance(calls, list) or not all(
            isinstance(c, list)
            and len(c) == 2
            and isinstance(c[0], str)
            and c[0] in chat.TOOLS
            and isinstance(c[1], dict)
            for c in calls
        ):
            raise ChatFault("rejected", used, known)
        return Thought(reply, calls, tokens_in, tokens_out, cost, steps)

    return think


def busy(path: Path, now: datetime) -> bool:
    """Whether a turn should wait: her log's lock is held (the daily run, or a job of the worker's), or it is the
    minutes around 7:00 Manila, when the daily run is about to need its fork and its lock."""
    here = now.astimezone(MANILA)
    seven = here.replace(hour=7, minute=0, second=0, microsecond=0)
    if abs(seven - here) <= timedelta(minutes=QUIET_AROUND_SEVEN):
        return True
    try:
        with logbook.held(path):
            return False
    except logbook.Busy:
        return True


def history(engine: Engine, before: ChatTurn) -> tuple[tuple[str, str], ...]:
    """The answered turns before this one, the owner's words and hers as the site showed them, oldest first."""
    out = []
    for t in Chats(engine).latest(chat.HISTORY_MAX + 1):
        shown = t.shown()
        if t.id == before.id or t.asked_at > before.asked_at or shown is None:
            continue
        out.append((t.text, chat.plain_text(shown["parts"], shown["sources"])))
    return tuple(out[-chat.HISTORY_MAX :])


def run_turn(
    engine: Engine,
    turn: ChatTurn,
    files: Callable[[], Files],
    think: Thinker,
    now: Callable[[], datetime],
    limits: limiting.Limits,
    settings: ChatSettings,
    desk: Desk | None = None,
    links: Callable[[], Links] | None = None,
    plan_now: PlanTabNow | None = None,
    edit_now: Callable[[], SheetReader] | None = None,
) -> str:
    """One turn, already started (`Chats.start`): our word for how it ended. A fork Fly refused leaves it waiting.
        `desk` adds her own records to the workbook and says whether she may search the mailbox
        (`services/chat_records.py`). `links` gives what her site needs to link each number to its cells; a turn whose
        links can't be read is still answered, without them. `plan_now` reads the plan tab as it is now, for her card; without it
        she is given no plan, so she can't suggest a change. `edit_now` gives a reader of the sheets as they are now, for her
    edit card; without it an edit she gave makes no card, and her site says so."""
    chats, diary = Chats(engine), Diary(engine)
    counts: dict[str, int] = {"chat_turn": 1}

    def line(outcome: str, used=(0, 0, 0), more: Mapping[str, int] | None = None) -> None:
        tokens_in, tokens_out, cost = used
        diary.write(
            DiaryLine(at=now(), event="task", started_by="owner", job_id=turn.id, counts=counts | dict(more or {}),
                      ids=[turn.id], tokens_in=tokens_in, tokens_out=tokens_out, cost=cost, outcome=outcome)
        )  # fmt: skip

    def failed(why: str, used=(0, 0, 0), steps: int = 0, known: bool = True) -> str:
        line("couldnt_finish" if why not in ("paused", "spend_cap", "hour_cap") else "refused", used,
             {f"why_{why}": 1, **({} if known else {"cost_unknown": 1})})  # fmt: skip
        chats.fail(turn.id, why, now(), steps, used[2])
        return why

    with job(turn.id, "owner"):
        if limiting.paused(engine):
            return failed("paused")
        cap = limiting.room(engine, now(), settings.turn_dollars, limits)
        if cap is not None:
            return failed(cap)
        # Her records, and her memory's search for the message, are gathered while both files are read, in a thread
        # of their own under the turn's job (Pim, Dec 28: answers took too long). Leaving this block waits for it
        with ThreadPoolExecutor(1) as pool:
            gather = contextvars.copy_context().run
            records = None if desk is None else pool.submit(gather, desk, turn.text, now())
            try:
                book = chat.workbook(files())
            except limiting.ComposioDayCap:
                return failed("composio_cap")
            except MailError:
                return failed("sheets_unreadable")
            counts |= {"chat_tabs": len(book.tabs), "chat_cells": sum(len(t.cells) for t in book.tabs)}
            if not book.tabs:
                return failed("no_sheets")
            mail = chat_mail.NO_MAIL
            if records is not None:
                extra, mail, more = records.result()
                book = chat.Workbook(book.tabs + tuple(extra))
                counts |= dict(more)
        plan = plan_lines(engine, files(), book) if plan_now is not None else None
        the_turn = chat.Turn(
            now().astimezone(MANILA).date(), turn.text, history(engine, turn), book, mail, plan
        )
        # The page's line while her fork starts and loads her code, the longest wait before her first step
        chats.step(turn.id, "begin", None, None, now())
        try:
            thought = think(the_turn, step=stepper(chats, turn.id, book, now))
        except NotForked:
            if turn.tries + 1 >= settings.tries_max:
                return failed("busy")
            chats.again(turn.id)
            return "waiting"
        except TooBig:
            return failed("too_big")
        except SpriteError:
            return failed("sprite_error", (0, 0, round(settings.turn_dollars * MILLION)), known=False)
        except ChatFault as fault:
            spent = fault.used if fault.known else (0, 0, round(settings.turn_dollars * MILLION))
            return failed(f"fault_{fault.reason}", spent, known=fault.known)
        used = (thought.tokens_in, thought.tokens_out, thought.cost)
        try:
            session = chat.replay(thought.turn or the_turn, thought.calls)
            parts, sources = chat.render(thought.reply, session)
        except (chat.Refused, ValueError, ValidationError):
            return failed("refused_here", used, thought.steps)
        shown = {"parts": parts, "sources": [chat.kept(s) for s in sources]}
        linked = 0
        if links is not None and sources:
            try:
                shown = with_links(shown, links())
                linked = sum(len(f["tabs"]) for f in shown.get("sheets", {}).values())
            except (limiting.ComposioDayCap, MailError):
                pass  # a link is a help beside the answer, never the answer
        changes = chat.card(session)
        if changes is not None and plan_now is not None:
            shown |= make_card(engine, turn.id, changes, plan_now, now())
        edits = chat.edited(session)
        if edits:  # a card beside her reply, written by the worker only on the owner's yes there
            shown |= (
                edit_card.make_card(engine, turn.id, edits, edit_now, now())
                if edit_now is not None
                else {"edit_refused": "off"}
            )
        told = chat.logged(session)
        if told:  # shown under her reply, and logged by the worker only on the owner's "Log it" there
            shown["log"] = [x.to_json() for x in told]
        keep = chat.kept_notes(session)
        if keep:  # shown under her reply, and kept as notes only on the owner's "Remember it" there
            shown["remember"] = [x.to_json() for x in keep]
        shown = kept_code(shown, session)
        line(
            "done",
            used,
            {
                "chat_results": len(session.results),
                "chat_sources": len(sources),
                "chat_linked_tabs": linked,
                **thought.counts,
            }
            | ({"chat_card": 1} if "card" in shown else {})
            | ({"chat_log": len(told)} if told else {})
            | ({"chat_remember": len(keep)} if keep else {})
            | ({f"chat_card_{shown['card_refused']}": 1} if "card_refused" in shown else {})
            | ({"chat_edit": 1} if "edit" in shown else {})
            | ({f"chat_edit_{shown['edit_refused']}": 1} if "edit_refused" in shown else {}),
        )
        chats.answer(turn.id, shown, thought.steps, thought.cost, now())
        return "answered"


def stepper(
    chats: Chats, turn_id: str, book: chat.Workbook, now: Callable[[], datetime]
) -> Callable[[dict], None]:
    """What keeps her step lines for the chat page as she works. A line is hers, so untrusted: only a tool of her
    chat is kept, and a file and tab only when the workbook holds that tab, so no text of hers is ever shown."""
    tabs = {(t.file, t.name) for t in book.tabs}
    files = {file for file, _ in tabs}

    def step(line: dict) -> None:
        tool = line.get("step")
        if not isinstance(tool, str) or (
            tool not in chat.TOOLS and tool not in ("hand_in", "search_mail", "think")
        ):
            return
        file, tab = (x if isinstance(x, str) else None for x in (line.get("file"), line.get("tab")))
        if (file, tab) not in tabs:
            tab = None
            file = file if file in files else None
        chats.step(turn_id, tool, file, tab, now())

    return step


def kept_code(shown: dict, session: chat.Session) -> dict:
    """Her reply as the site keeps it, with the code she ran for it, each piece by its result, for her diary's run
    page. What doesn't fit in the turn's row is left out, and the reply says so."""
    room = CHAT_REPLY - len(json.dumps(shown, ensure_ascii=False, separators=(",", ":"))) - CODE_ROOM
    code, cut = [], False
    for r in session.results:
        if r.kind != "code":
            continue
        piece = {"result": r.n, "code": r.code}
        size = len(json.dumps(piece, ensure_ascii=False, separators=(",", ":"))) + 1
        if size > room:
            cut = True
            continue
        code.append(piece)
        room -= size
    return shown | ({"code": code} if code else {}) | ({"code_cut": True} if cut else {})


def settle(engine: Engine, now: datetime) -> int:
    """Turns a crash left working: they end as `crashed`, as what they spent can't be known here."""
    chats, n = Chats(engine), 0
    for t in chats.working():
        chats.fail(t.id, "crashed", now)
        n += 1
    return n


def once(
    path: Path,
    engine: Engine,
    files: Callable[[], Files],
    think: Thinker,
    limits: limiting.Limits,
    settings: ChatSettings,
    clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    lease: Rehearsals | None = None,
    desk: Desk | None = None,
    links: Callable[[], Links] | None = None,
    plan_now: PlanTabNow | None = None,
    edit_now: Callable[[], SheetReader] | None = None,
) -> str | None:
    """One look: the turn waiting, if any and if nothing is in the way, and how it ended."""
    chats = Chats(engine)
    turn = chats.next_waiting()
    if turn is None or busy(path, clock()):
        return None
    if not chats.start(turn.id, clock()):
        return None
    turn = chats.get(turn.id)
    if lease is not None:
        lease.keep_awake(5)
    try:
        return run_turn(engine, turn, files, think, clock, limits, settings, desk, links, plan_now, edit_now)
    except Exception:
        chats.fail(turn.id, "crashed", clock())
        raise
    finally:
        if lease is not None:
            lease.release()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m hindsent.services.chat", description="The chat's turns.")
    parser.add_argument("--settings", type=Path,
                        help='a JSON file: {"sheets": {...}, "rehearsal": {...}}, with "mail" and "memory" to let her '
                             "search the mailbox and her memory")  # fmt: skip
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("serve", help="looks for a turn every second, and answers it")
    commands.add_parser("once", help="one look")
    asking = commands.add_parser("ask", help="asks as her site does: a turn waiting")
    asking.add_argument("text")
    showing = commands.add_parser("show", help="the last turns, the owner's words and hers")
    showing.add_argument("count", type=int, nargs="?", default=5)
    args = parser.parse_args(argv)
    path = owner_db(Settings().data_dir)
    upgrade_owner(path)
    engine = open_db(path)
    if args.command == "ask":
        text = chat.message(args.text)
        if text is None:
            print("refused: empty, or it holds a code or a password")
            return 1
        t = Chats(engine).ask(text, datetime.now(UTC))
        print("refused: another turn is open" if t is None else t.id)
        return 0 if t else 1
    if args.command == "show":
        for t in Chats(engine).latest(args.count):
            shown = t.shown()
            print(t.id, t.state, t.why or "-", t.steps, t.cost)
            print("  owner:", t.text)
            if shown is not None:
                print("  fleur:", chat.plain_text(shown["parts"], shown["sources"]))
                for n, s in enumerate(shown["sources"], 1):
                    print(f"    [{n}] {s['kind']} {s['file']} / {s['tab']} / {s['place']} ({s['count']})")
        return 0
    given = json.loads(args.settings.read_text()) if args.settings else {}

    def from_file(kind, name):
        return kind(_env_file=None, **given[name]) if name in given else kind()

    trace, limits = Tracer(engine), limiting.LiveLimits()  # read again on each turn
    allowance = limiting.Allowance(engine, limits)
    sheets = from_file(SheetSettings, "sheets")
    settings = from_file(ChatSettings, "chat")
    run, post = trace.sprites(run_here, post_here)
    # A ledger of its own: the daily run's sweep deletes the forks its ledger names, and never a turn's
    rehearsals = Rehearsals(
        from_file(RehearsalSettings, "rehearsal"), run, post, ledger=path.parent / "forks-chat",
        stream=trace.stream(stream_here),
    )  # fmt: skip

    def reader() -> SheetReader:
        return SheetReader(sheets, allowance.composio(trace.composio(sprite_gateway(sheets))))

    kept = Kept(lambda: read_files(reader), settings.keep_minutes, lambda: datetime.now(UTC))
    linking = Kept(lambda: read_links(reader()), settings.keep_minutes, lambda: datetime.now(UTC))
    # Her records and her mail (services/chat_records.py), which loads this module, so it is loaded here
    from hindsent.services import chat_records

    mail_settings = from_file(MailSettings, "mail") if "mail" in given else None
    memory_settings = from_file(MemorySettings, "memory") if "memory" in given else None
    # a turn waits on her memory briefly: without it she still answers, from the files
    if memory_settings is not None:
        memory_settings = memory_settings.model_copy(update=MEMORY_IN_A_TURN)
    desk = chat_records.desk(
        engine,
        None if memory_settings is None
        else lambda: Memory(memory_settings, allowance.pinecone(trace.pinecone(memory_gateway(memory_settings)))),
        mail_settings is not None,
    )  # fmt: skip
    search = None if mail_settings is None else chat_records.searcher(
        lambda: MailReader(mail_settings, allowance.composio(trace.composio(sprite_gateway(mail_settings))))
    )  # fmt: skip
    think = chat_records.with_mail(
        lambda dollars: fork_thinker(rehearsals, settings.model_copy(update={"turn_dollars": dollars})),
        search,
        settings,
    )
    settle(engine, datetime.now(UTC))
    while True:
        ended = once(path, engine, kept, think, limits, settings, lease=rehearsals, desk=desk, links=linking,
                     plan_now=lambda: plan_tab.read(engine, reader()), edit_now=reader)  # fmt: skip
        if ended is not None:
            print(ended, flush=True)
        if args.command == "once":
            return 0
        time.sleep(LOOK_EVERY)


if __name__ == "__main__":
    # Run as `python -m`, this file is `__main__`, a second copy of the module: its WantsMail and ChatFault would not be
    # the ones `chat_records` raises and catches, so the turn runs in the module loaded by its name
    from hindsent.services.chat import main as by_name

    try:
        sys.exit(by_name())
    except Exception as fault:  # noqa: BLE001 - only its kind is printed: a traceback can hold what a call carried
        print(f"stopped: {type(fault).__name__}", file=sys.stderr)
        sys.exit(1)
