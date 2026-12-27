"""The simulated owner of a practice run (docs/practice-test.md, What she is given at a cutoff). Fixed rules in code,
read from the answer key, never from what she said:

- **Each evening at 20:00** the owner answers every question she has asked by then, where her site would: a question
  about a correction with no reason, and any other with "Nothing to add". Her site can't yet log an amount given as
  an answer (build plan, Phase 6, task 1), so the true answer from the key is kept beside the question for the
  counts, and nothing is logged from it. The owner never volunteers anything.
- **Corrections,** while she is learning: the owner puts each row she logged on the wrong line on the key's line, and
  each wrong amount to the key's amount, in her tab, as a person would in Sheets. Her next run notes them, as on the
  main Sprite (`services/corrections.py`).

Each question is kept with what it was about, as the key's plan IDs found by where its entry sits in the planner that
morning. Only plain code reads that.
"""

from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from decimal import Decimal

from hindsent.domain.checkins import NUDGE
from hindsent.domain.corrections import ABOUT as CORRECTION
from hindsent.domain.receipts import MANILA
from hindsent.domain.schedule import ABOUT as ENTRY
from hindsent.infrastructure.db.owner.repository import Checkins
from hindsent.services import corrections, followups, overnight, sheet_map

from .lookahead import entry_plans

EVENING = time(20, 0)
AMOUNT, PESOS, LINE = 3, 5, 6  # columns of her tab, from 0


@dataclass
class Question:
    id: str
    kind: str
    about: str
    day: date  # the day she asked it
    plans: tuple[str, ...] = ()  # the key's plans its entry is, for a follow-up
    answered: str = ""


@dataclass
class Owner:
    world: object
    asked: list[Question] = field(default_factory=list)

    def evening(self, day: date) -> int:
        """Answers every question asked by 20:00 on `day`. Gives how many."""
        w = self.world
        at = datetime.combine(day, EVENING, MANILA)
        quiet = Checkins(w.engine)
        waiting = quiet.waiting(at)
        entries = None
        for checkin_id, kind, about, about_id in waiting:
            q = Question(checkin_id, kind, about, day)
            if about == ENTRY and about_id:
                if entries is None:
                    the_planner = overnight.planner(w.writer())
                    entries = {} if the_planner is None else followups.entries_of(the_planner)
                    places = entry_plans(w.rows, day - timedelta(days=1))
                e = entries.get(about_id)
                if e is not None:
                    q.plans = tuple(sorted(places.get((e.tab, e.cell, e.day.isoformat()), ())))
            if about == CORRECTION:
                corrections.answer(w.engine, checkin_id, "", at)
                q.answered = "no reason"
            else:
                quiet.answer(checkin_id, "nothing", None, at)
                q.answered = "nothing to add" if kind != NUDGE else "nudge seen"
            self.asked.append(q)
        return len(waiting)

    def correct(self, fixes: list[tuple[int, str | None, tuple[Decimal, Decimal | None] | None]]) -> int:
        """Puts each (row of her tab from 1, the key's line, the key's amount and its pesos) right in her tab: the line
        when it differs, and the amount with its pesos when given, as a person would type them. Gives how many cells
        changed."""
        tab, n = self.world.tab(), 0
        for row, line, money in fixes:
            cells = tab[row - 1]
            cells += [""] * (8 - len(cells))
            if line is not None and str(cells[LINE] or "") != line:
                cells[LINE] = line
                n += 1
            if money is not None:
                amount, pesos = money
                cells[AMOUNT], cells[PESOS] = float(amount), "" if pesos is None else float(pesos)
                n += 1
        return n

    def noted(self, day: date, job_id: str = "j_owner") -> dict:
        """What her next run's first step makes of the owner's changes, run now: notes, and a question about each."""
        w = self.world
        writer = w.writer()
        for_run = sheet_map.plan(w.engine, writer)
        at = datetime.combine(day, EVENING, MANILA)
        done = corrections.step(w.engine, writer.tab(), for_run.plan, "layout", at, job_id)
        return dict(done.counts)
