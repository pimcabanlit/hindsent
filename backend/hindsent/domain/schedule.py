"""Her own follow-ups: one-time questions she books for a day, and their cap (build plan, Phase 4, task 4).

She books them in her look-ahead, as fixed fields (S20): for one coming planner entry, a day and which question.
Plain code checks every booking against the rules below and the cap, both on the rehearsal Sprite, where a refusal goes
back to her, and again on the main Sprite, where the cap is counted from `schedule` itself. The daily run on that day
asks the question: it becomes one waiting check-in, never two about the same entry.

- **Two questions.** `before`: before the entry's first day, whether the owner has already paid for anything for it,
  such as a deposit or a gift, which may never reach email. `after`: after its last day, and at most AFTER_MAX days
  after it, what it cost. One of each at most for an entry, ever.
- **A day after today,** and no later than the look-ahead's own window, AFTER_MAX days on.
- **The cap: A_DAY a day.** At most A_DAY booked in one day, A_DAY due on one day, and A_DAY run in one day. A due one
  over the cap waits for the next day's run, oldest first.
- **The entry is named by a key** made from its tab, cell and title, never by text in the row: `about_id` is an ID. An
  entry moved, renamed or crossed out since is no longer the one she booked for, so its follow-up is cancelled, and
  the next look-ahead can book again.

Days are Manila's, which has no summer time: a follow-up is due from midnight on its day, so the 7:00 run asks it.
"""

import hashlib
from datetime import UTC, date, datetime, time, timedelta, timezone
from typing import Literal

from pydantic import BaseModel, ConfigDict

MANILA = timezone(timedelta(hours=8))  # no summer time
A_DAY = 5  # follow-ups booked in one day, due on one day, and run in one day (architecture.md, Limits)
AFTER_MAX = 14  # days after an entry's last day on which she may still ask what it cost
ABOUT = "planner_event"
KINDS = {"before": "ask_before_event", "after": "ask_after_event"}


class FollowUp(BaseModel):
    """One follow-up she books for a coming entry: the day, and which question."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    on: date
    ask: Literal["before", "after"]


def entry_key(tab: str, cell: str, title: str) -> str:
    """The ID of a planner entry: the same entry gives the same key, and nothing of its text can be read from it."""
    digest = hashlib.sha256(f"{tab}\0{cell}\0{title}".encode()).hexdigest()
    return f"pe_{digest[:24]}"


def manila_day(at: datetime) -> date:
    if at.tzinfo is None:
        raise ValueError("a time without a time zone")
    return at.astimezone(MANILA).date()


def due_at(day: date) -> datetime:
    """Midnight in Manila on that day, as a time in UTC."""
    return datetime.combine(day, time(), MANILA).astimezone(UTC)


def fault(f: FollowUp, today: date, window: date, first: date, last: date) -> str | None:
    """Why a follow-up for an entry from `first` to `last` can't be booked from `today`, whose look-ahead runs to
    `window`, in our words only; None when it can."""
    if f.on <= today:
        return "its day is not after today"
    if f.on > window + timedelta(days=AFTER_MAX):
        return "its day is too far ahead"
    if f.ask == "before" and f.on >= first:
        return "a before question must come before the entry's first day"
    if f.ask == "after" and not last < f.on <= last + timedelta(days=AFTER_MAX):
        return f"an after question must come after the entry's last day, within {AFTER_MAX} days"
    return None


def still_fits(kind: str, on: date, first: date, last: date) -> bool:
    """Whether a booked follow-up still fits its entry as the planner holds it now, such as after its days changed."""
    if kind == KINDS["before"]:
        return on < first
    return kind == KINDS["after"] and last < on <= last + timedelta(days=AFTER_MAX)
