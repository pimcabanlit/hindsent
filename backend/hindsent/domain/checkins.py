"""When Fleur reaches out first (build plan, Phase 4, task 3; open decision 4): after three quiet days, one nudge.

A quiet day is a whole day in Manila with no change to the owner's sheets and no answer from the owner. The count
starts from the last thing the owner did, or, before they have done anything, from the first time she read their
sheets. Plain code only: no network, no database, no model.

A change to a sheet is dated by the daily run that saw it, as Sheets gives no time for a change that our calls can
read. A change typed in the evening is seen at the next morning's run, so she may wait one day more after a change
than after an answer, never less.

One quiet stretch gets one nudge. Anything the owner does ends the stretch, and a nudge still waiting for an answer
then has nothing left to ask, so it is dropped.
"""

from dataclasses import dataclass
from datetime import date, datetime
from zoneinfo import ZoneInfo

QUIET_DAYS = 3  # Pim's open decision 4, Dec 26: three days without a sheet change or a reply
MANILA = ZoneInfo("Asia/Manila")
NUDGE = "nudge"  # the check-in's kind


@dataclass(frozen=True)
class Activity:
    """What the owner last did, as times with a zone. `watching_since` is when she first read their sheets."""

    watching_since: datetime
    sheets_changed_at: datetime | None = None
    answered_at: datetime | None = None
    nudged_at: datetime | None = None  # when her last nudge was booked, whatever became of it


@dataclass(frozen=True)
class Decision:
    last_active: datetime  # where the quiet stretch starts
    quiet_days: int
    nudge: bool  # book one now
    drop_waiting: bool  # the owner did something since her last nudge, so a nudge still waiting is dropped


def manila_day(when: datetime) -> date:
    if when.tzinfo is None:
        raise ValueError("a time without a time zone")
    return when.astimezone(MANILA).date()


def quiet_days(last_active: datetime, now: datetime) -> int:
    """Whole days in Manila after the day of `last_active` and before today. Active on the 1st, it is 3 on the 5th."""
    return max(0, (manila_day(now) - manila_day(last_active)).days - 1)


def decide(activity: Activity, now: datetime) -> Decision:
    times = (activity.watching_since, activity.sheets_changed_at, activity.answered_at)
    if any(t is not None and t.tzinfo is None for t in (*times, activity.nudged_at, now)):
        raise ValueError("a time without a time zone")
    # An answer given while the run was going is after its `now`: the owner is active, not in the future
    last = min(max(t for t in times if t is not None), now)
    days = quiet_days(last, now)
    nudged_since = activity.nudged_at is not None and activity.nudged_at >= last
    return Decision(
        last_active=last,
        quiet_days=days,
        nudge=days >= QUIET_DAYS and not nudged_since,
        drop_waiting=activity.nudged_at is not None and not nudged_since,
    )
