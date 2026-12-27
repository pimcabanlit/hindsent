"""Her site's copy of what plain code counted (build plan, Phase 6, task 1; docs/architecture.md, The daily run, step
8a). Run on the main Sprite, by the daily run, inside the lock on her log.

Her own site reads owner.db and nothing else (services/owner.py): it never loads the mail module, so it can't read the
sheet. So each daily run, after her logging, reads her tab as Sheets holds it and counts the month's standing from the
plan the run read (domain/standing.py), the same count that says whether a month is in budget, and keeps it in
`month_standing` and `budget_lines`: each line's amount and what was spent on it, in centavos, and the plan's line
names, never a row or a shop. What the owner changes in the sheet after the run shows after the next one, and the page
says when it was counted.

**When a cell can't be read, nothing is counted** (safety rule 21): the month is kept as unsure, with no line, and her
page says so. When the tab can't be read at all, nothing changes, the month counted before stays as it was, and the
counts say so; the run goes on.

**What's coming** is the same idea for her look-ahead (`look`): when it ran, the costs it found in the next two
months with no budget line, soonest first, are kept in `coming_look` and `coming_costs` in place of the last ones: the
planner entry's title capped as a title, its days and plain code's suggested amount, exactly what the 8 AM note names
three of. When the look-ahead didn't run, the last look stays, and her page says when it was read.

What it gives back is counts, for the daily run's one diary line.
"""

import re
from collections.abc import Callable, Sequence
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_EVEN, Decimal, InvalidOperation

from sqlalchemy.exc import SQLAlchemyError

from hindsent.domain import brief as briefing
from hindsent.domain import lookahead, standing
from hindsent.domain.budget import Plan
from hindsent.domain.logbook import LOG_TAB, SHEETS_EPOCH
from hindsent.domain.planner import Problem, cell_name
from hindsent.domain.receipts import MANILA
from hindsent.infrastructure.db.owner.repository import (
    KeptCost,
    KeptLine,
    KeptLook,
    KeptMonth,
    Looks,
    Standings,
)
from hindsent.infrastructure.db.owner.tables import COMING_KEPT, LINES_KEPT, SHORT
from hindsent.infrastructure.mail import MailError

_DAY, _PESOS, _LINE = 0, 5, 6
_PESOS_TEXT = re.compile(
    r"-?(\d{1,3}(,\d{3}){0,3}|\d{1,12})(\.\d{1,2})?"
)  # a number typed as text, never a guess
PESOS_MAX = Decimal(10_000_000_000)


def read_tab(tab: Sequence[Sequence[object]]) -> tuple[list[standing.Spent], list[Problem]]:
    """Every row of her tab as Sheets holds it, heading first (LogWriter.tab): a day as Sheets' day number or as
    YYYY-MM-DD text, the pesos as a number or as the number typed. A row whose day or pesos can't be read is a
    problem, never skipped, so the month is unsure; an empty row is no expense."""
    out, problems = [], []
    for r, row in enumerate(tab[1:], 1):
        row = list(row) + [""] * (len(standing.LOG_HEADING) - len(row))
        if all(c in ("", None) for c in row):
            continue
        day = _day(row[_DAY])
        if day is None:
            problems.append(Problem(LOG_TAB, cell_name(r, _DAY), "unread_date"))
            continue
        pesos = _pesos(row[_PESOS])
        if pesos is None:
            problems.append(Problem(LOG_TAB, cell_name(r, _PESOS), "unread_amount"))
            continue
        line = row[_LINE] if isinstance(row[_LINE], str) else ""
        out.append(standing.Spent(day, pesos, line, r + 1))
    return out, problems


def _day(value: object) -> date | None:
    if isinstance(value, int | float) and not isinstance(value, bool):
        return (
            SHEETS_EPOCH + timedelta(days=int(value))
            if value == int(value) and 0 < value < 2_958_466
            else None
        )
    if isinstance(value, str):
        try:
            return date.fromisoformat(value.strip()) if len(value.strip()) == 10 else None
        except ValueError:
            return None
    return None


def _pesos(value: object) -> Decimal | None:
    if isinstance(value, bool):
        return None
    try:
        if isinstance(value, int | float):
            number = Decimal(repr(value) if isinstance(value, float) else value)
        elif isinstance(value, str) and _PESOS_TEXT.fullmatch(value.strip()):
            number = Decimal(value.strip().replace(",", ""))
        else:
            return None
    except InvalidOperation:
        return None
    if not number.is_finite() or abs(number) >= PESOS_MAX:
        return None
    return number.quantize(Decimal("0.01"))


def centavos(pesos: Decimal) -> int:
    return int((pesos * 100).to_integral_value(ROUND_HALF_EVEN))


def kept(s: standing.Standing, now: datetime, job_id: str | None) -> KeptMonth:
    """The standing as her site keeps it. A plan with no line, or lines it can't keep one by one (more than
    LINES_KEPT, two names alike once cut to SHORT, or a name SQLite would refuse), make the month unsure, as a plan read in part does."""
    names = [x.name[:SHORT] for x in s.lines]
    problems = len(s.problems)
    if not problems and (
        not names
        or len(names) > LINES_KEPT
        or len(set(names)) != len(names)
        or not all(n and "\x00" not in n for n in names)
    ):
        problems = 1
    verdict = "unsure" if problems else s.verdict
    lines = (
        ()
        if problems
        else tuple(
            KeptLine(n, centavos(x.budget), centavos(x.spent)) for n, x in zip(names, s.lines, strict=True)
        )
    )
    return KeptMonth(s.month, now, job_id, verdict, None if s.pay is None else centavos(s.pay),
                     centavos(s.no_line), problems, lines)  # fmt: skip


def step(
    engine, her_tab: Callable[[], list[list]], plan: Plan, now: datetime, job_id: str | None
) -> dict[str, int]:
    """This Manila month's standing, counted from her tab as Sheets holds it now (`her_tab`, the daily run's
    LogWriter.tab, which only reads) and the plan as the run read it."""
    if now.tzinfo is None:
        raise ValueError("a time without a time zone")
    try:
        rows = her_tab()
    except MailError as fault:
        return {"standing_unread": 1, f"standing_{type(fault).__name__.lower()}": 1}
    log, problems = read_tab(rows)
    month = now.astimezone(MANILA).date().replace(day=1)
    s = standing.count(plan, log, problems, month)
    copy = kept(s, now, job_id)
    Standings(engine).keep(copy)
    return {"standing_kept": 1, "standing_lines": len(copy.lines), "standing_problems": copy.problems}


def look(engine, coming: list[lookahead.Unbudgeted], now: datetime, job_id: str | None) -> dict[str, int]:
    """Her look-ahead's costs with no line, as the run worked them out (lookahead.unbudgeted), kept for her site in
    place of the last look, each amount rounded as the note rounds it (brief.centavos). A title SQLite would refuse is
    never kept, and the count still holds it; an amount past PESOS_MAX is kept as nothing to go on. If owner.db refuses
    the look anyway, the last one stays, the counts say so, and the run goes on."""
    if now.tzinfo is None:
        raise ValueError("a time without a time zone")
    costs = []
    for u in coming:
        title = u.entry.title.encode("utf-8", "replace").decode().replace("\x00", "").strip()[:SHORT]
        if not title or len(costs) == COMING_KEPT:
            continue
        sane = u.suggested is not None and u.basis != "none" and abs(u.suggested) < PESOS_MAX
        amount = briefing.centavos(u.suggested) if sane else None
        costs.append(KeptCost(title, u.entry.day, max(u.entry.day, u.entry.last_day), amount,
                              "none" if amount is None else u.basis))  # fmt: skip
    try:
        Looks(engine).keep(KeptLook(now.astimezone(MANILA).date(), now, job_id, len(coming), tuple(costs)))
    except (SQLAlchemyError, OverflowError) as fault:
        return {"coming_unkept": 1, f"coming_{type(fault).__name__.lower()}": 1}
    return {"coming_kept": len(costs)}
