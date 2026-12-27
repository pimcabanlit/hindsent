"""Her own follow-ups, on the main Sprite: booking the ones her look-ahead asks for, and running the ones due
(build plan, Phase 4, task 4; the rules and the cap in domain/schedule.py).

- **Book.** What comes back from the rehearsal is untrusted, so her answer is checked against the slice again, and
  each follow-up is booked by `Schedule.book`, which counts the cap from `schedule` itself in the statement that
  writes it. One the cap or an earlier booking refuses is left out and counted.
- **Run.** The daily run calls `run_due` inside its lock, with the planner as it read it that morning. A follow-up due
  today or before asks its question: one waiting check-in, never two about the same entry. One whose entry was moved,
  renamed or crossed out, or whose days no longer fit, is cancelled. At most A_DAY run in a day, the earliest due
  first; the rest wait for the next run. Without the planner nothing about it can be checked, so nothing runs (S23).

Each returns counts only, for the diary: never a title, a day or an ID of the owner's.
"""

from datetime import date, datetime

from sqlalchemy import Engine

from hindsent.domain import lookahead, schedule
from hindsent.domain.planner import Event, Planner
from hindsent.infrastructure.db.owner.repository import Schedule


def taken(engine: Engine, now: datetime) -> tuple[dict[str, set[str]], int, tuple[date, ...]]:
    """What `lookahead.make_slice` takes as `booked`, `left` and `full`."""
    left, full, booked = Schedule(engine).taken(now)
    return booked, left, full


def book(
    engine: Engine, the_slice: lookahead.Slice, answer: lookahead.Answer, now: datetime
) -> dict[str, int]:
    lookahead.check(answer, the_slice)
    by_n, plan = {c.n: c for c in the_slice.coming}, Schedule(engine)
    counts = {"followups_booked": 0, "followups_refused": 0}
    for j in sorted((j for j in answer.entries if j.follow_up is not None), key=lambda j: j.n):
        entry = by_n[j.n]
        booked = plan.book(schedule.KINDS[j.follow_up.ask], schedule.ABOUT, entry.key, j.follow_up.on, now)
        counts["followups_booked" if booked else "followups_refused"] += 1
    return counts


def run_due(engine: Engine, now: datetime, planner: Planner | None) -> dict[str, int]:
    plan = Schedule(engine)
    entries = None if planner is None else entries_of(planner)
    room = schedule.A_DAY - plan.run_today(now)
    counts = {"followups_run": 0, "followups_cancelled": 0, "followups_left": 0, "followups_unsure": 0}
    for follow_up in plan.due(now):
        if entries is None or follow_up.about != schedule.ABOUT:
            counts["followups_unsure"] += 1
            continue
        entry = entries.get(follow_up.about_id)
        if (
            entry is None
            or entry.crossed_out is True
            or not schedule.still_fits(follow_up.kind, follow_up.day, entry.day, entry.last_day)
        ):
            plan.cancel(follow_up.id, now)
            counts["followups_cancelled"] += 1
        elif room <= 0:
            counts["followups_left"] += 1
        else:
            plan.done(follow_up, now)
            counts["followups_run"] += 1
            room -= 1
    return counts


def entries_of(planner: Planner) -> dict[str, Event]:
    """Each entry by its key, joined across a week's or a month's end as the look-ahead joins it."""
    return {schedule.entry_key(e.tab, e.cell, e.title): e for e in lookahead.joined(planner.events)}
