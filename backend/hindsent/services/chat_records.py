"""Her records and her mail for the chat's turns, on the main Sprite (build plan, Phase 9, task 4, part 3). What the
tabs hold is `domain/chat_records.py`; what she may ask of the mailbox is `domain/chat_mail.py`.

- **Her records** (`desk`): each turn, plain code reads her kept notes, each month's standing and her last look-ahead
  from owner.db, and makes them tabs of the file `fleur`, beside the owner's sheets. When her memory is set up, it also
  searches it for the owner's message (`memory.recall`, by words and meaning, as her daily run does), and ranks the
  notes found. A search her memory can't make, or one over her day's Pinecone cap, leaves the ranks out and is
  counted; the turn goes on.
- **Her mail** (`with_mail`): her fork can end its part of a turn by asking for searches (`WantsMail`). The main
  Sprite then runs them with the mail module, which only reads, one Gmail call each, screens and masks what it found
  (`receipts.screen`, `receipts.mask`) and starts her again on a fresh fork with the Mail found tab. Both parts spend
  from the turn's one allowance, `ChatSettings.turn_dollars`, and the second runs only with enough of it left. Her
  reply is replayed and checked on the turn she answered, with that tab, which the main Sprite made itself.

Every Gmail and Pinecone call has its diary line and counts against her day's caps, through the traced gateways.
"""

from collections.abc import Callable, Mapping
from dataclasses import replace
from datetime import datetime

from sqlalchemy import Engine

from hindsent.domain import chat, chat_mail, notes, receipts
from hindsent.domain import chat_records as records
from hindsent.infrastructure.db.owner.repository import Looks, Notes, Standings
from hindsent.infrastructure.mail import MailError, MailReader
from hindsent.infrastructure.memory import Memory, MemoryFault
from hindsent.infrastructure.sprites import NotForked
from hindsent.services import limits as limiting
from hindsent.services.chat import MILLION, ChatFault, ChatSettings, Thinker, Thought, WantsMail
from hindsent.services.memory import recall

ROUND_MIN = 0.05  # dollars left of a turn below which her second part doesn't start


def desk(
    engine: Engine, memory: Callable[[], Memory] | None, mail_ready: bool
) -> Callable[[str, datetime], tuple[tuple[chat.Tab, ...], chat_mail.Mail, Mapping[str, int]]]:
    """Her records for a turn, as `services.chat.run_turn` takes them."""

    def gather(message: str, now: datetime) -> tuple[tuple[chat.Tab, ...], chat_mail.Mail, Mapping[str, int]]:
        book = Notes(engine)
        kept = book.kept()
        counts = {"chat_notes": len(kept)}
        found: list[records.Found] = []
        if memory is not None and kept:
            try:
                remember = memory()
                for namespace in notes.NAMESPACES:
                    for n in recall(book, remember, namespace, message, records.FOUND_NOTES, now):
                        found.append(records.Found(n.id, len(found) + 1))
                counts["chat_notes_found"] = len(found)
            except (MemoryFault, limiting.PineconeDayCap):
                found = []
                counts["chat_notes_unsearched"] = 1
        standings = Standings(engine)
        months = []
        for month in standings.months(records.MONTHS_SHOWN):
            kept_month = standings.get(month)
            if kept_month is not None:
                months.append(records.Month(
                    kept_month.month, kept_month.counted_at, kept_month.verdict, kept_month.pay,
                    kept_month.no_line, kept_month.problems,
                    tuple(records.Line(x.name, x.budget, x.spent) for x in kept_month.lines),
                ))  # fmt: skip
        look = Looks(engine).latest()
        coming = records.coming_tab(
            None if look is None else look.day,
            ()
            if look is None
            else [records.Cost(c.title, c.first, c.last, c.centavos, c.basis) for c in look.costs],
        )
        tabs = records.records(records.memory_tab(kept, found), *records.month_tabs(months), coming)
        counts |= {"chat_months": len(months), "chat_coming": 0 if look is None else len(look.costs)}
        return tabs, chat_mail.Mail(ready=mail_ready), counts

    return gather


Search = Callable[[chat_mail.MailAsk], tuple[chat.Tab, int, int]]


def searcher(reader: Callable[[], MailReader]) -> Search:
    """Her searches of the mailbox, run here: the Mail found tab, how many emails it holds and how many were held back.
    One Gmail call a search, and one to check it is the mailbox in the settings."""

    def search(asked: chat_mail.MailAsk) -> tuple[chat.Tab, int, int]:
        mailbox = reader()
        found, held = [], set()
        for n, s in enumerate(asked.searches, 1):
            copy = mailbox.search(chat_mail.gmail_query(s), chat_mail.FOUND_A_SEARCH)
            screened = receipts.screen(m.message for m in copy.messages)
            held |= {h.message_id for h in screened.held}
            found += [(n, r) for r in screened.receipts]
        emails = records.emails(found)
        return records.mail_tab(emails), len(emails), len(held)

    return search


def _plus(a: tuple[int, int, int], b: tuple[int, int, int]) -> tuple[int, int, int]:
    return a[0] + b[0], a[1] + b[1], a[2] + b[2]


def with_mail(
    think_with: Callable[[float], Thinker], search: Search | None, settings: ChatSettings
) -> Thinker:
    """Her turn in one part, or in two when she asks for mail. `think_with(dollars)` is her turn on a fresh fork with
    that much to spend."""

    def think(turn: chat.Turn, step: Callable[[dict], None] | None = None) -> Thought:
        try:
            return think_with(settings.turn_dollars)(turn, step=step)
        except WantsMail as asked:
            wants = asked
        spent = wants.used
        if search is None or not turn.mail.ready or turn.mail.searched:
            raise ChatFault("rejected", spent, True)
        left = settings.turn_dollars - spent[2] / MILLION
        if left < ROUND_MIN:
            raise ChatFault("too_expensive", spent, True)
        try:
            tab, found, held = search(wants.asked)
        except limiting.ComposioDayCap:
            raise ChatFault("mail_cap", spent, True) from None
        except MailError:
            raise ChatFault("mail_unreadable", spent, True) from None
        mail = chat_mail.Mail(True, tuple(wants.asked.searches), found, held)
        again = replace(turn, book=chat.Workbook((*turn.book.tabs, tab)), mail=mail)
        try:
            second = think_with(round(left, 2))(again, step=step)
        except WantsMail as twice:
            raise ChatFault("rejected", _plus(spent, twice.used), True) from None
        except ChatFault as fault:
            used = _plus(spent, fault.used) if fault.known else fault.used
            raise ChatFault(fault.reason, used, fault.known) from None
        except NotForked:
            raise ChatFault("no_second_fork", spent, True) from None
        counts = {"chat_parts": 2, "chat_mail_searches": len(wants.asked.searches), "chat_mail_found": found,
                  "chat_mail_held": held}  # fmt: skip
        return replace(
            second, tokens_in=second.tokens_in + spent[0], tokens_out=second.tokens_out + spent[1],
            cost=second.cost + spent[2], steps=second.steps + wants.steps, turn=again,
            counts={**second.counts, **counts},
        )  # fmt: skip

    return think
