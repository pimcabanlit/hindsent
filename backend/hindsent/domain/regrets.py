"""Counts regrets: cleared messages that the owner went on to need (docs/history-test.md, Signs of a need).

It reads the mail that came after the cutoff, so it runs on the main Sprite only. `practice/check.py` finds the same
signs in its own way, and a test compares the two on a whole mailbox.
"""

import re
from bisect import bisect_left
from collections import defaultdict
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from .cutcopy import Copy, Cut, is_bulk
from .mailbox import Message
from .numbers import reference_numbers, whole_words
from .rules import Outcome
from .threads import threads

TOO_COMMON = 12  # a number already seen in more messages than this is an account or loyalty number
Sign = Literal["owner_replied", "number_used_by_person", "number_used_by_machine"]
_ROBOT = re.compile(
    r"(?<![a-z])(?:no[-_.]?reply|do[-_.]?not[-_.]?reply|notifications?|mailer(?:[-_.]?daemon)?)(?![a-z])",
    re.IGNORECASE,
)


class CannotCount(ValueError):
    """The count can't be trusted, so there is no result."""


@dataclass(frozen=True)
class Seen:
    """What the count needs to know about one message."""

    id: str
    thread: int
    at: datetime
    sent: bool
    automatic: bool
    subject: str
    text: str


@dataclass(frozen=True)
class Need:
    sign: Sign
    proof: str  # the later message
    proved_at: datetime
    group: frozenset  # its conversation and the numbers that were repeated: needs that share one are the same need

    @property
    def strong(self) -> bool:
        return self.sign != "number_used_by_machine"


@dataclass(frozen=True)
class Signs:
    needs: dict[str, Need]
    ignored: frozenset[str]  # numbers that were repeated, but are too common to mean anything
    wanted: frozenset[str]  # the messages that were looked at, with a sign or without


@dataclass(frozen=True)
class Regret:
    message: str  # its ID in the copy
    original: str  # its ID in the mailbox
    rule: str  # the rule that cleared it
    sign: Sign
    proof: str  # the later message's ID in the mailbox
    days_later: int  # whole days from the cutoff to that message


@dataclass(frozen=True)
class Count:
    candidates: int
    cleared: int
    strong: tuple[Regret, ...]
    weak: tuple[Regret, ...]
    separate_needs: int  # how many needs all those regrets belong to
    candidates_strong: int  # candidates with a sign, whether or not they were cleared
    candidates_weak: int
    ignored_numbers: int


def is_automatic(headers_say_bulk: bool, address: str) -> bool:
    return headers_say_bulk or bool(_ROBOT.search(address.partition("@")[0]))


def find_signs(mail: Iterable[Seen], wanted: Callable[[Seen], bool], start: datetime, end: datetime) -> Signs:
    """For each wanted message, the later one between `start` and `end` that shows it was needed, if any."""
    mail = sorted((m for m in mail if m.at < end), key=lambda m: (m.at, m.id))
    replies: dict[int, list[Seen]] = defaultdict(list)
    numbers = {m.id: reference_numbers(m.subject, m.text) for m in mail if wanted(m)}
    asked = frozenset().union(*numbers.values())
    holders: dict[str, list[Seen]] = defaultdict(list)
    for m in mail:
        if m.sent and m.at >= start:
            replies[m.thread].append(m)
        for word in whole_words(m.subject, m.text) & asked:
            holders[word].append(m)
    dates = {number: [m.at for m in found] for number, found in holders.items()}

    needs, ignored, used = {}, set(), set()
    for m in mail:
        if m.id not in numbers:
            continue
        reply = next((r for r in replies[m.thread] if r.at > m.at), None)
        repeats: list[tuple[Seen, str]] = []
        for number in numbers[m.id]:
            for later in holders[number]:
                if later.at < start or later.at <= m.at:
                    continue
                if bisect_left(dates[number], later.at) > TOO_COMMON:
                    ignored.add(number)
                else:
                    repeats.append((later, number))
                    used.add(number)
        repeats.sort(key=lambda r: (r[0].at, r[0].id, r[1]))
        person = next((later for later, _ in repeats if later.sent or not later.automatic), None)
        if reply:
            sign, proof = "owner_replied", reply
        elif person:
            sign, proof = "number_used_by_person", person
        elif repeats:
            sign, proof = "number_used_by_machine", repeats[0][0]
        else:
            continue
        group = frozenset({("thread", m.thread), *(("number", number) for _, number in repeats)})
        needs[m.id] = Need(sign, proof.id, proof.at, group)
    return Signs(needs, frozenset(ignored - used), frozenset(numbers))


def signs_after(
    messages: Iterable[Message], cut: Cut, wanted: frozenset[str], ends: datetime, copied_at: datetime
) -> Signs:
    """The signs between the cutoff and `ends`, for messages of the copy. IDs in the answer are the mailbox's own."""
    if copied_at < ends:
        raise CannotCount("the 90 days after the cutoff aren't over yet")
    messages = [m for m in messages if m.received_at < ends]
    if not {cut.originals[i] for i in wanted} <= {m.id for m in messages}:
        raise CannotCount("the copy and the mailbox don't belong together")
    thread = threads(messages)
    mail = (
        Seen(
            m.id, thread[m.id], m.received_at, m.direction == "sent",
            is_automatic(is_bulk(m.headers), m.sender.address), m.subject, m.text,
        )
        for m in messages
    )  # fmt: skip
    originals = {cut.originals[i] for i in wanted}
    return find_signs(mail, lambda m: m.id in originals, cut.copy.cutoff, ends)


def signs_before(copy: Copy, wanted: frozenset[str], start: datetime) -> Signs:
    """The signs between `start` and the cutoff, seen from inside a copy. It can't look any later."""
    mail = (
        Seen(m.id, m.thread, m.received_at, m.direction == "sent", is_automatic(m.is_bulk, m.sender.address),
             m.subject, m.text)
        for m in copy.messages
    )  # fmt: skip
    return find_signs(mail, lambda m: m.id in wanted, start, copy.cutoff)


def count(outcome: Outcome, cut: Cut, signs: Signs) -> Count:
    """`signs` must come from `signs_after` for every candidate, so the same signs serve any number of rule sets."""
    if (
        len(signs.wanted) != outcome.candidates
        or not {cut.originals[i] for i in outcome.cleared} <= signs.wanted
    ):
        raise CannotCount("some messages were never checked for signs")
    regrets, groups = [], []
    for message_id, rule in outcome.cleared.items():
        original = cut.originals[message_id]
        if need := signs.needs.get(original):
            days = (need.proved_at - cut.copy.cutoff).days
            regrets.append((need, Regret(message_id, original, rule, need.sign, need.proof, days)))
            groups.append(need.group)
    regrets.sort(key=lambda r: (r[0].proved_at, r[1].message))
    strong = sum(need.strong for need in signs.needs.values())
    return Count(
        candidates=outcome.candidates,
        cleared=len(outcome.cleared),
        strong=tuple(r for need, r in regrets if need.strong),
        weak=tuple(r for need, r in regrets if not need.strong),
        separate_needs=_separate(groups),
        candidates_strong=strong,
        candidates_weak=len(signs.needs) - strong,
        ignored_numbers=len(signs.ignored),
    )


def _separate(groups: list[frozenset]) -> int:
    apart: list[set] = []
    for group in groups:
        touching = [g for g in apart if g & group]
        apart = [g for g in apart if not g & group] + [set(group).union(*touching)]
    return len(apart)


# The final result

LEAST_TO_TEST = 5
Verdict = Literal["passed", "failed", "not_enough_to_test"]


@dataclass(frozen=True)
class Limits:
    """What the owner sets before the run."""

    strong_regrets: int = 0
    share_of_simple_rule: float = 0.5


def verdict(result: Count, simple_rule: Count, limits: Limits) -> Verdict:
    if len(result.strong) > limits.strong_regrets:
        return "failed"
    if result.candidates_strong < LEAST_TO_TEST:
        return "not_enough_to_test"
    if result.cleared == 0 or result.cleared < simple_rule.cleared * limits.share_of_simple_rule:
        return "failed"
    return "passed"
