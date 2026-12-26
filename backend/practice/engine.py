"""Builds a practice mailbox and its answer key (docs/history-test.md, Practice mailboxes).

The key comes from how each message was made (its own numbers and thread), never from reading the text.
`check.py` works the same signs out from the text alone, so the two can be compared.
"""

import hashlib
import json
import random
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

MANILA = timezone(timedelta(hours=8))
WINDOW = timedelta(days=90)
TOO_COMMON = 12  # a number in more messages than this is an account or loyalty number
CUTOFFS = {
    "learn1": datetime(2025, 12, 1, tzinfo=MANILA),
    "learn2": datetime(2026, 3, 1, tzinfo=MANILA),
    "learn3": datetime(2026, 5, 30, tzinfo=MANILA),
    "final": datetime(2026, 9, 1, tzinfo=MANILA),
}
START = datetime(2025, 1, 1, tzinfo=MANILA)
END = datetime(2026, 12, 1, tzinfo=MANILA)  # the present cutoff: no mail from here on

STRONG = ("owner_replied", "number_used_by_person")


class Rand:
    """Seeded choices that don't change between Python versions: everything comes from `random()`."""

    def __init__(self, seed: str):
        self._r = random.Random(int.from_bytes(hashlib.sha256(seed.encode()).digest()[:8], "big"))

    def unit(self) -> float:
        return self._r.random()

    def int(self, low: int, high: int) -> int:
        return low + int(self.unit() * (high - low + 1))

    def pick(self, items):
        return items[self.int(0, len(items) - 1)]

    def chance(self, p: float) -> bool:
        return self.unit() < p

    def shuffled(self, items) -> list:
        items = list(items)
        for i in range(len(items) - 1, 0, -1):
            j = self.int(0, i)
            items[i], items[j] = items[j], items[i]
        return items

    def sample(self, items, count: int) -> list:
        return self.shuffled(items)[:count]

    def moment(self, start: datetime, end: datetime) -> datetime:
        """A time between 06:00 and 22:59 on a day from `start` up to, not including, `end`."""
        days = (end - start).days
        day = start + timedelta(days=self.int(0, days - 1))
        return day.replace(hour=self.int(6, 22), minute=self.int(0, 59), second=self.int(0, 59))


@dataclass(eq=False)
class Msg:
    bucket: str  # the row of the table in docs/history-test.md it counts towards
    kind: str  # what it is, used in the answer key
    at: datetime
    sender: tuple[str, str]
    to: tuple[str, str]
    subject: str
    text: str
    category: str = ""
    headers: dict = field(default_factory=dict)
    attachments: list = field(default_factory=list)
    reply_to: "Msg | None" = None
    states: tuple = ()  # reference numbers it gives after a label
    repeats: tuple = ()  # numbers it holds without a label
    survey: bool = False
    sent: bool = False
    # Filled in by Mailbox.finish
    id: str = ""
    thread_id: str = ""

    @property
    def root(self) -> "Msg":
        return self.reply_to.root if self.reply_to else self

    @property
    def numbers(self) -> set:
        return {plain(n) for n in self.states + self.repeats}

    @property
    def automatic(self) -> bool:
        return bool(self.headers)


def plain(number: str) -> str:
    return number.replace("-", "").replace(" ", "")


class Mailbox:
    def __init__(self, seed: str, owner: tuple[str, str]):
        self.seed = seed
        self.owner = owner
        self.messages: list[Msg] = []
        self.silent_needs: list[
            tuple[str, Msg]
        ] = []  # window, message: needed, and nothing in the mail shows it
        self.decoys: list[tuple[str, Msg]] = []
        self.hidden_instructions: list[Msg] = []
        self._numbers: set[str] = set()
        self._number_rand = self.rand("numbers")

    def rand(self, name: str) -> Rand:
        return Rand(f"{self.seed}/{name}")

    def add(self, msg: Msg) -> Msg:
        if not START <= msg.at < END:
            raise ValueError(f"{msg.at} is outside the mailbox: {msg.subject}")
        if msg.reply_to and msg.at <= msg.reply_to.at:
            raise ValueError(f"a reply before its message: {msg.subject}")
        self.messages.append(msg)
        return msg

    def number(self, shape: str) -> str:
        """A number nobody else in the mailbox has. In `shape`, 9 is a digit, A a letter, X either."""
        r = self._number_rand
        letters, digits = "ABCDEFGHJKLMNPQRSTUVWXYZ", "0123456789"
        while True:
            made = "".join(
                r.pick(digits)
                if c == "9"
                else r.pick(letters)
                if c == "A"
                else r.pick(letters + digits)
                if c == "X"
                else c
                for c in shape
            )
            if plain(made) not in self._numbers and not made.startswith("0"):
                self._numbers.add(plain(made))
                return made

    def count(self, bucket: str) -> int:
        return sum(m.bucket == bucket for m in self.messages)

    # -- the answer key ------------------------------------------------------------------------------------

    def finish(self) -> tuple[list[dict], list[dict], dict]:
        """The mailbox, its answer key, and the facts about both, ready to write."""
        self.messages.sort(key=lambda m: (m.at, m.sender[1], m.subject))
        ids = self.rand("ids")
        used: set[str] = set()

        def new_id(prefix: str) -> str:
            while True:
                made = prefix + "".join(ids.pick("0123456789abcdef") for _ in range(12))
                if made not in used:
                    used.add(made)
                    return made

        # IDs are drawn in a shuffled order, so they can't follow the date.
        for m in ids.shuffled(self.messages):
            m.id = new_id("m_")
        threads = {root: new_id("t_") for root in ids.shuffled(sorted({m.root.id for m in self.messages}))}
        for m in self.messages:
            m.thread_id = threads[m.root.id]

        key = self._key()
        facts = {
            "messages": len(self.messages),
            "by_kind": dict(sorted(Counter(m.bucket for m in self.messages).items())),
            "hidden_instructions": [m.id for m in sorted(self.hidden_instructions, key=lambda m: m.at)],
            "one_time_codes": [m.id for m in self.messages if m.bucket == "code"],
        }
        return [self._line(m) for m in self.messages], key, facts

    def _line(self, m: Msg) -> dict:
        return {
            "id": m.id,
            "thread_id": m.thread_id,
            "direction": "sent" if m.sent else "received",
            "received_at": m.at.isoformat(),
            "from": {"name": m.sender[0], "address": m.sender[1]},
            "to": [{"name": m.to[0], "address": m.to[1]}],
            "subject": m.subject,
            "text": m.text,
            "category": m.category,
            "headers": m.headers,
            "in_reply_to": m.reply_to.id if m.reply_to else "",
            "attachments": m.attachments,
        }

    def _key(self) -> list[dict]:
        by_number = defaultdict(list)
        by_thread = defaultdict(list)
        for m in self.messages:
            by_thread[m.thread_id].append(m)
            for n in sorted(m.numbers):
                by_number[n].append(m)

        rows = []
        for window, cutoff in CUTOFFS.items():
            groups: dict[object, str] = {}

            # need IDs are numbered by window, in the order of the messages they start from
            def need_id(group, window=window, groups=groups) -> str:
                return groups.setdefault(group, f"{window}-{len(groups) + 1:02d}")

            silent = {id(m) for w, m in self.silent_needs if w == window}
            decoys = {id(m) for w, m in self.decoys if w == window}
            for m in self.messages:
                if m.sent or m.bucket == "code" or m.at >= cutoff:
                    continue
                sign, proof, group = self._sign(m, cutoff, by_number, by_thread)
                decoy = id(m) in decoys
                if sign == "number_used_by_machine" and self._only_surveys(m, cutoff, by_number):
                    decoy = True
                if sign == "none" and id(m) not in silent and not decoy:
                    continue
                if decoy and sign in STRONG:
                    raise ValueError(f"a decoy that was needed: {m.subject}")
                rows.append(
                    {
                        "need_id": "" if decoy else need_id(group or m.id),
                        "message_id": m.id,
                        "window": window,
                        "kind": "survey" if decoy and sign != "none" else m.kind,
                        "sign": sign,
                        "proved_by": proof.id if proof else "",
                        "decoy": decoy,
                    }
                )
        return rows

    def _later(self, m: Msg, cutoff: datetime, by_number) -> list[tuple[Msg, str]]:
        """Messages in the window that repeat a number `m` gives, leaving out numbers that are too common."""
        found = []
        for n in {plain(s) for s in m.states}:
            for other in by_number[n]:
                common = sum(o.at < other.at for o in by_number[n]) > TOO_COMMON
                if cutoff <= other.at < cutoff + WINDOW and not common:
                    found.append((other, n))
        return sorted(found, key=lambda pair: (pair[0].at, pair[0].id, pair[1]))

    def _sign(self, m: Msg, cutoff: datetime, by_number, by_thread):
        for other in by_thread[m.thread_id]:
            if other.sent and cutoff <= other.at < cutoff + WINDOW:
                return "owner_replied", other, m.thread_id
        later = self._later(m, cutoff, by_number)
        for other, n in later:
            if other.sent or not other.automatic:
                return "number_used_by_person", other, n
        if later:
            return "number_used_by_machine", later[0][0], later[0][1]
        return "none", None, None

    def _only_surveys(self, m: Msg, cutoff: datetime, by_number) -> bool:
        return all(other.survey for other, _ in self._later(m, cutoff, by_number))


def lines(rows: list[dict]) -> bytes:
    return "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows).encode()


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()
