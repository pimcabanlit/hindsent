"""Dreaming: once a night, before the 8 AM note, her memory is tidied (build plan, Phase 5, task 3; docs/architecture.md,
Her memory, Dreaming).

Notes repeat and clash. Corrections make one note for each payment the owner moves, so two Grab rides moved to
Transport are two notes that say the same thing, and a planner read for a year holds the same trip on two tabs. A
later correction can also say the opposite of an earlier one. Left alone, her memory fills with repeats, and a search
gives her both sides of a clash.

- **Plain code merges exact repeats by itself** (`exact_repeats`): notes of one kind and namespace whose subjects are
  the same once case, spaces and signs are left out, and whose fields say the same thing (`Rule.claim`). The newest
  stays kept and the others are merged into it.
- **She finds the rest** (`make_slice`, then her task on a fork): the notes made since the last dream, each beside the
  kept notes plain code thinks may be about the same thing, numbered, with no ID of ours. She hands in (`Dream`) which
  of them repeat ("GRAB*PH" and "Grab"), which clash (a shop on two lines), and which look old. Her answer is only
  note numbers: nothing she hands in can write a note, change one's words or change how she works.
- **Plain code checks every finding** (`check`) before anything changes: each group is of one kind and namespace,
  holds subjects that share a word, and holds the fixed parts its kind needs to match (a month for a month's end).
  A repeat's notes say the same thing; a clash's say different things, and only kinds that can clash may (a payment
  whose amount the owner changed is one payment, never a clash with another). A note called old has been neither made
  nor used for OLD_DAYS. A refusal names numbers, never a note's words.
- **What changes** (`plan`): a repeat's older notes are `merged` into its newest; in a clash, the newest stays in use
  and the older ones are `clashing`, out of use until the owner settles it on the memory page (Phase 5, task 4); a note
  that looks old is only marked, for the owner to see. Each mark is kept with the state before it, so a dream can be
  undone.
- **The limit** (`retire`): past KEEP_MAX kept notes, plain code retires her own lessons (`fleur`) that are old by
  its own rule, oldest first, so a new note always has room under notes.NOTES_MAX. It never retires one of the
  owner's notes: only the owner forgets those.

Merged, clashing and retired notes aren't kept, so the next sync deletes their records from the index by ID and a
search never uses them (services/memory.py). Everything here is plain code but the task itself; it reads no email.
"""

import json
import re
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from .notes import KINDS, SUBJECT_MAX, Note, plain, read_value
from .receipts import MANILA

OLD_DAYS = 180  # a note neither made nor used in this many days looks old
KEEP_MAX = 1_800  # kept notes after a dream: notes.NOTES_MAX less room for a few months of new ones
NEW_MAX = 40  # notes made since the last dream, in one task; the rest wait for the next night
NEAR_MAX = 5  # kept notes beside each new one
SLICE_MAX = 80  # notes in one task in all
OLD_MAX = 10  # notes that may look old, in one task
GROUP_MAX = 10  # notes in one repeat or clash
FINDINGS_MAX = 40  # repeats, and clashes, in one answer
_WORD = re.compile(r"[^\W_]+")

Mark = Literal["merged", "clashing", "old", "retired"]


# What each kind of note is about, and what it says


@dataclass(frozen=True)
class Rule:
    """`fixed`: what two notes must share to be about the same thing at all, beyond a subject. `claim`: what a note
    says; two notes about the same thing that claim the same are a repeat, and two that claim different things clash
    when `clashes`."""

    fixed: Callable[[Note], tuple]
    claim: Callable[[Note], tuple]
    clashes: bool


def _f(note: Note, *names: str) -> tuple:
    return tuple(getattr(note.fields, n) for n in names)


RULES: Mapping[str, Rule] = {
    # the same entry on two tabs; or a date or price the owner changed in one place and not in another
    "planner_entry": Rule(lambda n: (), lambda n: _f(n, "first", "last", "low", "high", "guess"), True),
    # a shop on a line, again; or a shop on two lines
    "shop_line": Rule(lambda n: (), lambda n: (squash(n.fields.line),), True),
    # each amount the owner changed is its own payment: the same change again is a repeat, another is no clash
    "shop_amount": Rule(lambda n: _f(n, "currency"), lambda n: _f(n, "was", "now"), False),
    # plain code's count of one line in one month: counted again the same, or counted again since
    "month_end": Rule(lambda n: _f(n, "month"), lambda n: _f(n, "planned", "spent"), True),
    # a line's monthly amount the owner changed: the same amount again is a repeat, a later one is the newer state
    "line_amount": Rule(lambda n: (), lambda n: _f(n, "now"), False),
}


def squash(text: str) -> str:
    """Small letters and digits only: "GRAB*PH" is "grabph"."""
    return "".join(_WORD.findall(text.casefold()))


def _words(text: str) -> set[str]:
    return {w for w in _WORD.findall(text.casefold()) if len(w) >= 3 or w.isdigit()}


def related(a: str, b: str) -> bool:
    """Whether two subjects may be about the same thing: the same once squashed, one inside the other, or a word of
    three letters or more, or a number, in both. A guard against a finding that can't be right, never a proof."""
    sa, sb = squash(a), squash(b)
    if not sa or not sb:
        return False
    if sa == sb or (min(len(sa), len(sb)) >= 3 and (sa in sb or sb in sa)):
        return True
    return bool(_words(a) & _words(b))


def ruled(note: Note) -> bool:
    return note.kind in RULES and note.kind in KINDS and note.state == "kept"


def newest(group: Iterable[Note]) -> Note:
    return max(group, key=lambda n: (n.made_at, n.id))


def looks_old(note: Note, now: datetime) -> bool:
    """Neither made nor used in OLD_DAYS. The day a note is about doesn't count: a past planner entry is what she
    remembers it for."""
    line = now - timedelta(days=OLD_DAYS)
    return note.made_at <= line and (note.used_at is None or note.used_at <= line)


def _key(note: Note) -> tuple:
    rule = RULES[note.kind]
    return note.namespace, note.kind, rule.fixed(note)


# Plain code's own merges


def exact_repeats(kept: Sequence[Note]) -> list[tuple[Note, tuple[Note, ...]]]:
    """Each group of kept notes that say the same thing about the same subject, as (the newest, the others)."""
    groups: dict[tuple, list[Note]] = {}
    for n in kept:
        if ruled(n):
            groups.setdefault((*_key(n), squash(n.subject), RULES[n.kind].claim(n)), []).append(n)
    out = []
    for group in groups.values():
        if len(group) > 1 and squash(group[0].subject):
            top = newest(group)
            out.append((top, tuple(sorted((n for n in group if n is not top), key=lambda n: n.id))))
    return sorted(out, key=lambda pair: pair[0].id)


# Her task: the slice, her answer and its check


@dataclass(frozen=True)
class Seen:
    """One note as she is shown it. `note` is ours, ID and all, and its ID never goes to the rehearsal."""

    n: int
    note: Note
    new: bool  # made since the last dream
    may_be_old: bool  # plain code's rule says it looks old


@dataclass(frozen=True)
class Slice:
    on: date
    seen: tuple[Seen, ...]
    through: tuple[datetime, str] | None  # the last new note handled, where the next dream starts after

    def opening(self) -> str:
        return json.dumps(
            {
                "today": self.on.isoformat(),
                "notes": [
                    {
                        "n": s.n, "kind": s.note.kind, "about": s.note.subject,
                        "says": json.loads(s.note.value), "from": s.note.source,
                        "made": s.note.made_at.date().isoformat(),
                        "last_used": None if s.note.used_at is None else s.note.used_at.date().isoformat(),
                        "new": s.new, "may_be_old": s.may_be_old,
                    }
                    for s in self.seen
                ],
            },
            ensure_ascii=False,
            indent=1,
        )  # fmt: skip


def make_slice(
    kept: Sequence[Note], since: tuple[datetime, str] | None, marked_old: Collection[str], now: datetime
) -> Slice:
    """The notes made after `since` (all of them at the first dream), oldest first and at most NEW_MAX; beside each,
    the kept notes plain code thinks may be about the same thing; then a few that may look old and aren't marked so
    yet. At most SLICE_MAX in all, numbered in an order that keeps a subject's notes together."""
    notes = [n for n in kept if ruled(n)]
    new = sorted(
        (n for n in notes if since is None or (n.made_at, n.id) > since), key=lambda n: (n.made_at, n.id)
    )
    new = new[:NEW_MAX]
    picked = {n.id: n for n in new}
    for n in new:
        near = [
            m for m in notes if m.id not in picked and _key(m) == _key(n) and related(m.subject, n.subject)
        ]
        for m in sorted(near, key=lambda m: (m.made_at, m.id), reverse=True)[:NEAR_MAX]:
            if len(picked) < SLICE_MAX - OLD_MAX:
                picked[m.id] = m
    old = sorted(
        (n for n in notes if n.id not in marked_old and looks_old(n, now)), key=lambda n: (n.made_at, n.id)
    )
    for n in old[:OLD_MAX]:
        picked.setdefault(n.id, n)
    new_ids = {n.id for n in new}
    order = sorted(picked.values(), key=lambda n: (n.kind, squash(n.subject), n.made_at, n.id))
    seen = tuple(
        Seen(i, n, n.id in new_ids, n.id not in marked_old and looks_old(n, now))
        for i, n in enumerate(order, 1)
    )
    through = (new[-1].made_at, new[-1].id) if new else since
    return Slice(now.astimezone(MANILA).date(), seen, through)


class Group(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    notes: list[int] = Field(min_length=2, max_length=GROUP_MAX)


class Dream(BaseModel):
    """Her whole answer: note numbers only."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    repeats: list[Group] = Field(default_factory=list, max_length=FINDINGS_MAX)
    clashes: list[Group] = Field(default_factory=list, max_length=FINDINGS_MAX)
    old: list[int] = Field(default_factory=list, max_length=OLD_MAX)


class NotADream(ValueError):
    """Her answer doesn't fit the slice or a rule. The message names numbers and field names, never a note's words."""


def check(dream: Dream, the_slice: Slice) -> None:
    by_n = {s.n: s for s in the_slice.seen}
    named = [n for g in (*dream.repeats, *dream.clashes) for n in g.notes] + list(dream.old)
    unknown = sorted({n for n in named if n not in by_n})
    if unknown:
        raise NotADream(f"notes {unknown[:10]} weren't given")
    twice = sorted({n for n in named if named.count(n) > 1})
    if twice:
        raise NotADream(f"notes {twice[:10]} are named twice: a note goes in one finding at most")
    for field, groups in (("repeats", dream.repeats), ("clashes", dream.clashes)):
        for g in groups:
            notes = [by_n[n].note for n in g.notes]
            if len({_key(n) for n in notes}) != 1:
                raise NotADream(f"{field} {g.notes}: notes of different kinds, or about a different month")
            if not all(related(a.subject, b.subject) for i, a in enumerate(notes) for b in notes[i + 1 :]):
                raise NotADream(f"{field} {g.notes}: their subjects share no word")
            claims = [RULES[n.kind].claim(n) for n in notes]
            if field == "repeats" and len(set(claims)) != 1:
                raise NotADream(f"repeats {g.notes}: they don't say the same thing, so they aren't repeats")
            if field == "clashes":
                if not RULES[notes[0].kind].clashes:
                    raise NotADream(f"clashes {g.notes}: notes of this kind don't clash, each is its own")
                if len(set(claims)) != len(claims):
                    raise NotADream(f"clashes {g.notes}: two of them say the same thing, which is a repeat")
    not_old = sorted(n for n in dream.old if not by_n[n].may_be_old)
    if not_old:
        raise NotADream(f"old {not_old[:10]}: may_be_old is false for these")


@dataclass(frozen=True)
class Marked:
    """One change a dream makes: a note, its mark, and the note it was merged into or clashes with."""

    note_id: str
    mark: Mark
    other: str | None = None


def plan(dream: Dream, the_slice: Slice) -> list[Marked]:
    """What her answer changes, once `check` passes it."""
    check(dream, the_slice)
    by_n = {s.n: s.note for s in the_slice.seen}
    out = []
    for mark, groups in (("merged", dream.repeats), ("clashing", dream.clashes)):
        for g in groups:
            notes = [by_n[n] for n in g.notes]
            top = newest(notes)
            out += [Marked(n.id, mark, top.id) for n in sorted(notes, key=lambda n: n.id) if n is not top]
    out += [Marked(by_n[n].id, "old") for n in sorted(dream.old)]
    return out


def retire(kept: Sequence[Note], now: datetime, most: int = KEEP_MAX) -> list[Marked]:
    """Past `most` kept notes, her own lessons that look old, oldest first, until it is `most` again or none is
    left. The owner's notes are never retired here."""
    over = len(kept) - most
    if over <= 0:
        return []
    old = sorted(
        (n for n in kept if n.namespace == "fleur" and n.state == "kept" and looks_old(n, now)),
        key=lambda n: (n.made_at, n.id),
    )
    return [Marked(n.id, "retired") for n in old[:over]]


# The slice as it travels: what the opening holds and no ID of ours. The rehearsal reads her answer by number


def to_json(the_slice: Slice) -> str:
    return json.dumps(
        {
            "on": the_slice.on.isoformat(),
            "notes": [
                {"n": s.n, "namespace": s.note.namespace, "kind": s.note.kind, "subject": s.note.subject,
                 "value": s.note.value, "source": s.note.source, "made": s.note.made_at.isoformat(),
                 "used": None if s.note.used_at is None else s.note.used_at.isoformat(), "new": s.new,
                 "may_be_old": s.may_be_old}
                for s in the_slice.seen
            ],
        },
        ensure_ascii=False,
    )  # fmt: skip


def from_json(text: str) -> Slice:
    data = json.loads(text)
    seen = tuple(
        Seen(
            s["n"],
            Note(
                f"s{s['n']}", s["namespace"], s["kind"], plain(s["subject"], SUBJECT_MAX), read_value(s["kind"], s["value"]),
                s["source"], "", datetime.fromisoformat(s["made"]),
                None if s["used"] is None else datetime.fromisoformat(s["used"]),
            ),
            bool(s["new"]),
            bool(s["may_be_old"]),
        )
        for s in data["notes"]
    )  # fmt: skip
    return Slice(date.fromisoformat(data["on"]), seen, None)
