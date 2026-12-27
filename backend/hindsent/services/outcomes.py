"""How each month ended, with the decisions that led to it (build plan, Phase 7, task 5; the rules in
domain/outcomes.py; docs/architecture.md, The daily run, step 8b). On the main Sprite only.

- **Her judgements** (`judged`): each look-ahead's judgement of a coming planner entry she says costs money is kept in
  `suggestions`, in place of the last one for that entry: the line she said covers it, or plain code's suggested amount
  with no line. An entry still coming that a later look no longer counts as a cost is `gone`. The last judgement before
  an entry's first day is the one a month end links to.
- **Settling** (`step`, in the daily run inside the lock on her log, after her site's copy of this month): when a
  month is SETTLE_DAY days into the next and isn't settled, her tab is read once as Sheets holds it, and the month is
  counted against its plan as the last run in it kept it, with every row of the month, late receipts included. Each line
  is linked to her expenses on it, the owner's corrections to them or to the line, and her judgements of entries in the
  month; the month itself to what went on no line. Each line becomes a `month_end` note in her own namespace, which the
  next sync puts in her index. A month is settled once, all at once; its notes first, so a month with no room for
  them waits.
- **When it can't finish, nothing changes** (S23): her tab out of reach, a row of it that can't be read, no room for
  notes, or owner.db refusing the month leaves it for the next run, and the run goes on.

Nothing here reads an email or calls the model. What it gives back is counts and IDs, for the daily run's diary, and
each settled month gets a `month_end` diary line of its own.

    python -m hindsent.services.outcomes months           the months settled, with their verdicts and counts
    python -m hindsent.services.outcomes show MONTH        one month as settled, each line with what led to it
"""

import argparse
import sys
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, time
from decimal import Decimal

from sqlalchemy import Engine
from sqlalchemy.exc import SQLAlchemyError

from hindsent.core.settings import Settings
from hindsent.domain import brief as briefing
from hindsent.domain import lookahead, outcomes
from hindsent.domain.receipts import MANILA
from hindsent.infrastructure.db.engine import open_db
from hindsent.infrastructure.db.owner.migrate import owner_db, upgrade_owner
from hindsent.infrastructure.db.owner.repository import (
    Diary,
    DiaryLine,
    Full,
    Notes,
    Outcomes,
    Suggestion,
    Suggestions,
)
from hindsent.infrastructure.db.owner.tables import SHORT
from hindsent.infrastructure.mail import MailError
from hindsent.services import site_copy

_FROM = 7  # her tab's From column, from 0: the receipt's Gmail ID


@dataclass
class Settled:
    """What the step did, for the daily run's diary: counts, and the months settled by ID."""

    counts: Counter = field(default_factory=Counter)
    ids: list[str] = field(default_factory=list)


def due(engine: Engine, now: datetime) -> list[date]:
    """The months waiting to be settled this morning. Reads owner.db only, so the run asks before it reads the tab."""
    book = Outcomes(engine)
    return outcomes.due(book.counted(), book.settled(), now)


def read_rows(tab: Sequence[Sequence[object]]) -> tuple[list[outcomes.Row], int]:
    """Every row of her tab as Sheets holds it, heading first, as `site_copy.read_tab` reads it for her site, with the
    receipt in each row's From cell; and how many rows couldn't be read."""
    spent, problems = site_copy.read_tab(tab)
    out = []
    for s in spent:
        row = list(tab[s.row - 1]) + [""] * (_FROM + 1)
        source = row[_FROM] if isinstance(row[_FROM], str) else ""
        out.append(outcomes.Row(s.day, site_copy.centavos(s.pesos), s.line, source.strip(), s.row))
    return out, len(problems)


def step(
    engine: Engine, her_tab: Callable[[], list[list]], now: datetime, job_id: str | None, started_by: str
) -> Settled:
    """Settles each month that is due, the oldest first. `her_tab` is the daily run's LogWriter.tab, which only reads,
    and is called once, only when a month is due."""
    if now.tzinfo is None:
        raise ValueError("a time without a time zone")
    done, book = Settled(), Outcomes(engine)
    months = due(engine, now)
    if not months:
        return done
    try:
        tab = her_tab()
    except MailError as fault:
        done.counts["months_waiting"] = len(months)
        done.counts["outcome_unread"], done.counts[f"outcome_{type(fault).__name__.lower()}"] = 1, 1
        return done
    rows, unread = read_rows(tab)
    mine = book.expenses([r.source for r in rows if r.source])
    for month in months:
        planned = book.planned(month)
        if planned is None:  # counted, and then its count went: nothing to settle against
            done.counts["months_waiting"] += 1
            continue
        end = outcomes.month_after(month)
        expense_ids = sorted({mine[r.source].id for r in rows if month <= r.day < end and r.source in mine})
        fixes = book.corrections(expense_ids, datetime.combine(month, time(0), MANILA), planned.counted_at)
        judged = [outcomes.Judged(s.key, s.first, s.line) for s in Suggestions(engine).standing(month, end)]
        ended = outcomes.settle(planned, rows, unread, mine, fixes, judged, now)
        if ended is None:
            done.counts["months_waiting"] += 1
            done.counts["outcome_unread_rows"] = unread
            continue
        made = [x.note for x in ended.planned_lines if x.note is not None]
        try:
            Notes(engine).add(made)
        except Full:
            done.counts["months_waiting"] += 1
            done.counts["outcome_notes_full"] = 1
            continue
        note_ids = {x.position: x.note.id for x in ended.planned_lines if x.note is not None}
        try:
            if not book.settle(ended, note_ids, now, job_id):
                continue
        except (
            SQLAlchemyError,
            OverflowError,
        ) as fault:  # nothing of the month was kept: the next run tries again
            done.counts["months_waiting"] += 1
            done.counts["outcome_unkept"], done.counts[f"outcome_{type(fault).__name__.lower()}"] = 1, 1
            continue
        counts = _counts(ended, len(made))
        done.counts["months_settled"] += 1
        done.counts.update({f"end_{k}": v for k, v in counts.items() if k in ("lines", "over", "late")})
        done.ids.append(f"{month:%Y-%m}")
        Diary(engine).write(DiaryLine(at=now, event="month_end", started_by=started_by, job_id=job_id,
                                      counts={k: v for k, v in counts.items() if v},
                                      ids=[f"{month:%Y-%m}", *note_ids.values()][:100],
                                      outcome=ended.verdict))  # fmt: skip
    return done


def _counts(ended: outcomes.MonthEnd, notes_made: int) -> dict[str, int]:
    lines = ended.lines
    return {
        "lines": len(ended.planned_lines),
        "over": sum(1 for x in lines if x.over),
        "rows": sum(x.rows for x in lines),
        "typed": sum(x.typed for x in lines),
        "late": sum(x.late for x in lines),
        "logged": sum(len(x.logged) for x in lines),
        "corrected": sum(len(x.corrected) for x in lines),
        "suggested": sum(len(x.suggested) for x in lines),
        "links_cut": sum(x.cut for x in lines),
        "notes": notes_made,
        "no_line": int(ended.no_line.spent > 0),
    }


def judged(
    engine: Engine, the_slice: lookahead.Slice, answer: lookahead.Answer, coming: Sequence[lookahead.Unbudgeted],
    now: datetime, job_id: str | None,
) -> dict[str, int]:  # fmt: skip
    """Keeps this look-ahead's judgement of each entry she said costs money (`answer`, checked by the run), with the
    amount plain code worked out for those with no line (`coming`, lookahead.unbudgeted). A title SQLite would refuse is
    never kept, and is counted. If owner.db refuses the look, the last judgements stay, the counts say so, and the run
    goes on."""
    if now.tzinfo is None:
        raise ValueError("a time without a time zone")
    lookahead.check(answer, the_slice)
    by_n = {c.n: c for c in the_slice.coming}
    unbudgeted = {u.entry.key: u for u in coming}
    kept, untitled = [], 0
    for j in sorted(answer.entries, key=lambda j: j.n):
        if not j.costs_money:
            continue
        entry = by_n[j.n]
        title = entry.title.encode("utf-8", "replace").decode().replace("\x00", "").strip()[:SHORT]
        if not title:
            untitled += 1
            continue
        last = max(entry.day, entry.last_day)
        if j.line is not None:
            kept.append(
                Suggestion(entry.key, title, entry.day, last, j.line[:SHORT], None, "line", len(j.like))
            )
            continue
        u = unbudgeted.get(entry.key)
        sane = (
            u is not None
            and u.suggested is not None
            and u.basis != "none"
            and abs(u.suggested) < site_copy.PESOS_MAX
        )
        amount = briefing.centavos(u.suggested) if sane else None  # as the note and her site round it
        kept.append(Suggestion(entry.key, title, entry.day, last, None, amount, u.basis if sane else "none",
                               len(u.sources) if u is not None else 0))  # fmt: skip
    # with as many entries as a look takes, the ones past the last it took are left as they were
    through = lookahead.window_end(the_slice.on)
    if len(the_slice.coming) >= lookahead.MAX_COMING:
        through = min(through, max(c.day for c in the_slice.coming))
    try:
        counts = Suggestions(engine).keep(kept, the_slice.on, through, now, job_id)
    except (SQLAlchemyError, OverflowError) as fault:
        return {"judged_unkept": 1, f"judged_{type(fault).__name__.lower()}": 1}
    return {k: v for k, v in (counts | {"judged_untitled": untitled}).items() if v}


# The command, on the main Sprite: what a month end holds, for the owner


def _pesos(centavos: int | None) -> str:
    if centavos is None:
        return "none"
    shown = f"{Decimal(centavos) / 100:,.2f}".removesuffix(".00")
    return f"₱{shown}"


def show(engine: Engine, month: date) -> list[str]:
    ended = Outcomes(engine).get(month)
    if ended is None:
        return [f"{month:%Y-%m} not settled"]
    said = [
        (
            f"{month:%Y-%m} {ended.verdict}, settled {ended.settled_at.astimezone(MANILA):%Y-%m-%d %H:%M} by {ended.job_id}"
            f" against the plan counted {ended.counted_at.astimezone(MANILA):%Y-%m-%d %H:%M} by {ended.counted_job}:"
            f" {ended.rows} rows, {ended.typed} typed by the owner, {ended.late} logged after the month ended"
        )
    ]
    keys = [k for x in ended.lines for k in x.links["suggested"]]
    judged = Suggestions(engine).get(keys)
    for x in ended.lines:
        name = repr(x.line) if x.line is not None else "no line"
        head = (
            f"  {name}: {_pesos(x.planned)} planned, {_pesos(x.spent)} spent"
            if x.line
            else f"  {name}: {_pesos(x.spent)} spent"
        )
        said.append(
            f"{head}; {x.rows} rows, {x.typed} typed, {x.late} late"
            + (f"; note {x.note_id}" if x.note_id else "")
        )
        for kind in ("logged", "corrected"):
            if x.links[kind]:
                said.append(f"    {kind} {' '.join(x.links[kind])}")
        for key in x.links["suggested"]:
            s = judged.get(key)
            if s is None:
                continue
            what = (
                f"covered by {s.line!r}"
                if s.basis == "line"
                else f"{_pesos(s.centavos)} suggested ({s.basis})"
            )
            said.append(f"    suggested {key} {s.title!r} from {s.first:%Y-%m-%d}: {what}")
    return said


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m hindsent.services.outcomes", description="How each month ended, and what led to it."
    )
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("months", help="the months settled")
    one = commands.add_parser("show", help="one month as settled, with what led to it")
    one.add_argument("month", type=lambda s: date.fromisoformat(f"{s}-01"), help="such as 2026-11")
    args = parser.parse_args(argv)
    path = owner_db(Settings().data_dir)
    upgrade_owner(path)
    engine = open_db(path)
    if args.command == "months":
        book = Outcomes(engine)
        months = book.settled()
        for m in months:
            e = book.get(m)
            print(f"{m:%Y-%m}", e.verdict, f"{len(e.lines) - 1} lines", f"{e.rows} rows", f"{e.late} late")
        if not months:
            print("no month settled yet")
        return 0
    print("\n".join(show(engine, args.month)))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as fault:  # noqa: BLE001 - only its kind is printed
        print(f"stopped: {type(fault).__name__}", file=sys.stderr)
        sys.exit(1)
