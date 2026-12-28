"""The 8 AM note in fixed fields (build plan, Phase 4, task 5; architecture.md, Overnight, then the 8 AM note).

Plain code only: no network, no database, no model. The daily run counts each field from the tables and from plain
code's own look-ahead sums, and `fleur.note` and `fleur.brief` turn them into her words with templates. The only
words in it that someone typed are a planner entry's title, capped, which the page shows as a quote beside a sentence,
never inside one, and which the notification never holds.
"""

import re
from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal
from typing import Literal

COMING_MAX = 3  # as tables.COMING_MAX: coming costs one note names
ASKS_MAX = 5  # as tables.ASKS_MAX: questions one note names
TITLE_MAX = 80  # as tables.SHORT
# The pages a tap on the note opens, on her own site (services/owner.py, PAGES); the iPhone's helper opens only a path
NOTE_PAGE = "/iphone?from=note"
CHECKINS, COMING, BUDGET, DIARY, LIMITS = "/checkins", "/coming", "/budget", "/diary", "/limits"
# As owner.CHECKIN_ID: each question on /checkins is an anchor by its check-in's ID
CHECKIN_ID = re.compile(r"c_[0-9a-f]{20}")
Trouble = Literal[
    "mail", "sheets", "planner", "thinking", "spend", "log", "other", "no_start", "no_run", "memory",
    "paused", "spend_hour", "calls",
]  # fmt: skip
# Troubles that a limit or the owner's pause made: a tap opens her limits page, which says which and why
LIMITED = ("paused", "spend", "spend_hour", "calls")


@dataclass(frozen=True)
class Coming:
    """A coming cost with no budget line, from the look-ahead: its days, plain code's suggested amount in centavos
    (None when there is nothing to go on) and what that amount rests on: past, typed or none."""

    title: str
    first: date
    last: date
    centavos: int | None
    basis: Literal["past", "typed", "none"]


@dataclass(frozen=True)
class Ask:
    """One of her questions waiting for the owner. `title`, `first` and `last` come from the planner as read this
    morning; None when it couldn't be read, or the entry is no longer in it."""

    checkin: str
    kind: str
    title: str | None = None
    first: date | None = None
    last: date | None = None


@dataclass(frozen=True)
class Brief:
    day: date  # Manila's
    outcome: str = "done"
    trouble: Trouble | None = None
    logged: int = 0
    centavos: int = 0  # the pesos of what she logged, where known
    foreign: int = 0  # payments in another currency with no rate, not in `centavos`
    not_logged: int = 0
    looked_ahead: bool = False
    coming: int = 0
    coming_named: tuple[Coming, ...] = ()
    asks: int = 0
    asks_named: tuple[Ask, ...] = ()
    nudge_days: int | None = None
    job_id: str | None = None
    state: str = "made"

    def fields(self) -> dict:
        """The row of `briefs` it is, but for its day and how far it got."""
        return {
            "job_id": self.job_id, "outcome": self.outcome, "trouble": self.trouble, "logged": self.logged,
            "logged_pesos": self.centavos, "not_logged": self.not_logged, "looked_ahead": int(self.looked_ahead),
            "coming": self.coming, "asks": self.asks, "nudge_days": self.nudge_days,
            "items": {
                "foreign": self.foreign,
                "coming": [[c.title[:TITLE_MAX], c.first.isoformat(), c.last.isoformat(), c.centavos, c.basis]
                           for c in self.coming_named[:COMING_MAX]],
                "asks": [[a.checkin, a.kind, None if a.title is None else a.title[:TITLE_MAX],
                          None if a.first is None else a.first.isoformat(),
                          None if a.last is None else a.last.isoformat()]
                         for a in self.asks_named[:ASKS_MAX]],
            },
        }  # fmt: skip

    @classmethod
    def from_row(cls, row: dict) -> "Brief":
        items = row["items"]

        def day(text):
            return None if text is None else date.fromisoformat(text)

        return cls(
            day=row["day"], outcome=row["outcome"], trouble=row["trouble"], logged=row["logged"],
            centavos=row["logged_pesos"], foreign=int(items.get("foreign", 0)), not_logged=row["not_logged"],
            looked_ahead=bool(row["looked_ahead"]), coming=row["coming"],
            coming_named=tuple(Coming(t, day(a), day(b), c, k) for t, a, b, c, k in items.get("coming", [])),
            asks=row["asks"],
            asks_named=tuple(Ask(i, k, t, day(a), day(b)) for i, k, t, a, b in items.get("asks", [])),
            nudge_days=row["nudge_days"], job_id=row["job_id"], state=row["state"],
        )  # fmt: skip


def centavos(pesos: Decimal | None) -> int | None:
    """A suggested amount in pesos as whole centavos, rounded up: plain code's sum is exact to the centavo already."""
    if pesos is None:
        return None
    return int((pesos * 100).to_integral_value(rounding="ROUND_CEILING"))


def tap(b: Brief) -> str:
    """The page a tap on the note opens: what most needs the owner. Her limits page when she is paused; her questions,
    at the first one the note names, when any wait; what's coming when costs are coming with no line; her limits page
    when a limit stopped her, and the diary when something else went wrong; her budget when she logged something;
    otherwise the note."""
    if b.trouble == "paused":
        return LIMITS
    if b.asks:
        first = next((a.checkin for a in b.asks_named if CHECKIN_ID.fullmatch(a.checkin)), None)
        return CHECKINS if first is None else f"{CHECKINS}#{first}"
    if b.looked_ahead and b.coming:
        return COMING
    if b.trouble in LIMITED:
        return LIMITS
    if b.trouble:
        return DIARY
    if b.logged:
        return BUDGET
    return NOTE_PAGE


def as_now(b: Brief, waiting: set[str], nudging: bool) -> Brief:
    """The note as things stand (build plan, Phase 6, task 5): a question answered since it was made, on any surface,
    leaves it, and so does a nudge, so every surface says what her questions page says. `waiting` is the IDs of her
    questions waiting now, nudges aside; `nudging`, whether her nudge still waits. Nothing else in the note changes."""
    return replace(
        b,
        asks=len(waiting),
        asks_named=tuple(a for a in b.asks_named if a.checkin in waiting),
        nudge_days=b.nudge_days if nudging else None,
    )
