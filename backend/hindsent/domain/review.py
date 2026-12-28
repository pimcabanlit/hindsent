"""Her weekly self-review, as plain code works it out (build plan, Phase 7, task 4; docs/architecture.md, Her weekly
self-review). No network, no database, no model.

Once a week, on the first run on or after Monday in Manila, the week before (Monday to Sunday, Manila) is read: her
trace's lines, which hold names, whole numbers and IDs only, and the owner's corrections of her rows. A failure that
repeats becomes one issue, of a fixed kind, with the IDs of every line and correction behind it:

- **shop_line**: the owner moved receipts from one shop onto the same line more than once, and at least once she had
  logged it after the owner's earlier correction was seen. A shop is known by its name squashed: letters and digits
  only, in any case, so "Grab Mart", "GRAB-MART" and "GrabMart" are one shop, while her notes match a shop word for
  word (services/corrections.py, on_lines).
- **tool_refused**: the same call to Gmail, Sheets, Pinecone or a fork refused or unfinished TOOL_TIMES times or more,
  in two runs or more.
- **task_fault**: a task on a fork of the same kind that stopped for the same reason in two runs or more.
- **run_fault**: her daily run that couldn't finish for the same fault on two mornings or more, when no task of the
  same run stopped: a task that stops is its own issue, and the run it stopped isn't counted again.

Each kind has one fix (FIX). Only `shop_rule` changes what she does: accepted, it puts every receipt from that shop,
however its name is written, on that line. The others say what to look at, and accepting one records only that the
owner took it on. An issue the owner answered isn't raised again for AGAIN. Each issue's fingerprint covers what the
owner is shown and every link, so a yes applies that issue and nothing else (`fingerprint`)."""

import hashlib
import json
import unicodedata
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

from .receipts import MANILA

REVIEW_WEEKDAY = 0  # Monday, in Manila: the week reviewed is the one that ended at its midnight
LOOK_BACK = timedelta(days=28)  # how far back an earlier correction counts as having told her
AGAIN = timedelta(days=28)  # an issue the owner answered isn't raised again for this long
LINES_MAX = (
    50_000  # trace lines one review reads; a week with more isn't reviewed (about 7 runs of 300 lines)
)
FIXED_MAX = 2_000  # corrections one review reads
LINKS_MAX = 100  # links one issue keeps; the rest are counted
ISSUES_MAX = 20  # issues one week raises; the rest are counted
TOOL_TIMES = 3  # a call failing fewer times than this in a week is weather, not an issue
KEY_MAX = 80
KINDS = ("shop_line", "tool_refused", "task_fault", "run_fault")
FIX = {"shop_line": "shop_rule", "tool_refused": "check_connector", "task_fault": "check_task",
       "run_fault": "check_step"}  # fmt: skip
LINK_KINDS = ("correction", "expense", "diary")
TASKS = ("receipts", "entries", "notes", "tabs")  # what a task line counts (services/wake.py, _task)
FAILED = ("refused", "couldnt_finish")


@dataclass(frozen=True)
class Line:
    """A line of her trace, as owner.db holds it: names, whole numbers and IDs."""

    id: int
    at: datetime
    event: str
    job_id: str | None
    counts: Mapping[str, int]
    outcome: str


@dataclass(frozen=True)
class Fixed:
    """The owner's correction of a row's line: the expense, the shop she logged, her line and the owner's."""

    id: str
    expense_id: str
    shop: str
    was: str | None
    line: str
    logged_at: datetime
    seen_at: datetime


@dataclass(frozen=True)
class Issue:
    """A repeated failure. `times` is how often it happened, `runs` in how many runs (for a shop, on how many days the
    corrections were seen), `again` for a shop how many times she got it wrong after being told. `links` are
    (kind, ID), `cut` the links left out past LINKS_MAX."""

    kind: str
    key: str
    times: int
    runs: int
    first_at: datetime
    last_at: datetime
    links: tuple[tuple[str, str], ...]
    cut: int = 0
    again: int = 0
    shop: str | None = None
    line: str | None = None
    was: str | None = None

    @property
    def fix(self) -> str:
        return FIX[self.kind]

    def id(self, week: date) -> str:
        return issue_id(week, self.kind, self.key, self.line)


def issue_id(week: date, kind: str, key: str, line: str | None) -> str:
    seed = f"{week.isoformat()}\0{kind}\0{key}\0{(line or '').casefold()}"
    return f"ri_{hashlib.sha256(seed.encode()).hexdigest()[:20]}"


def fingerprint(
    issue_id: str, kind: str, key: str, shop: str | None, line: str | None, times: int,
    links: Sequence[tuple[str, str]],
) -> str:  # fmt: skip
    """What the owner says yes to: the issue as shown, its fix and every link. Any change gives another."""
    body = [issue_id, kind, key, shop, line, FIX[kind], times, sorted([list(x) for x in links])]
    return hashlib.sha256(json.dumps(body, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()


def squash(shop: str) -> str:
    """A shop's name as a rule knows it: its letters and digits, in small letters, at most KEY_MAX."""
    return "".join(c for c in unicodedata.normalize("NFKC", shop).casefold() if c.isalnum())[:KEY_MAX]


def week_of(now: datetime) -> date:
    """The Monday, in Manila, of the week `now` falls in."""
    day = now.astimezone(MANILA).date()
    return day - timedelta(days=(day.weekday() - REVIEW_WEEKDAY) % 7)


def due(reviewed: Sequence[date], now: datetime) -> date | None:
    """The week to review: the one before this, if it isn't reviewed. A week missed isn't made up later."""
    week = week_of(now) - timedelta(days=7)
    return None if week in set(reviewed) else week


def bounds(week: date) -> tuple[datetime, datetime]:
    """The week's first moment and the next week's, in Manila."""
    start = datetime.combine(week, time(), MANILA)
    return start, start + timedelta(days=7)


def group(
    week: date,
    lines: Sequence[Line],
    fixed: Sequence[Fixed],
    answered: Mapping[tuple[str, str, str], datetime],
) -> tuple[list[Issue], int, int]:
    """The week's issues, shops first, then the most frequent. `lines` are the week's; `fixed` may reach LOOK_BACK
    further back, so an earlier correction counts as having told her. `answered` holds the (kind, key, line in small
    letters) of each issue the owner answered, with when. Gives the issues kept,
    those left out past ISSUES_MAX, and those left out as answered."""
    start, end = bounds(week)
    found = [*_shops(fixed, start, end), *_failures(lines, start, end)]
    fresh = [i for i in found if not _answered(i, answered, end)]
    fresh.sort(key=lambda i: (KINDS.index(i.kind) != 0, -i.times, i.kind, i.key, i.line or ""))
    return fresh[:ISSUES_MAX], max(0, len(fresh) - ISSUES_MAX), len(found) - len(fresh)


def _answered(issue: Issue, answered: Mapping[tuple[str, str, str], datetime], end: datetime) -> bool:
    at = answered.get((issue.kind, issue.key, (issue.line or "").casefold()))
    return at is not None and end - at < AGAIN


def _links(pairs: Sequence[tuple[str, str]]) -> tuple[tuple[tuple[str, str], ...], int]:
    unique = list(dict.fromkeys(pairs))
    return tuple(unique[:LINKS_MAX]), max(0, len(unique) - LINKS_MAX)


def _shops(fixed: Sequence[Fixed], start: datetime, end: datetime) -> list[Issue]:
    groups: dict[tuple[str, str], list[Fixed]] = defaultdict(list)
    for f in sorted(fixed, key=lambda f: (f.seen_at, f.id)):
        key = squash(f.shop)
        if key and f.seen_at < end:
            groups[(key, f.line.casefold())].append(f)
    out = []
    for (key, _), fs in groups.items():
        if len(fs) < 2 or not any(start <= f.seen_at for f in fs):
            continue
        again = sum(1 for i, f in enumerate(fs) if any(e.seen_at <= f.logged_at for e in fs[:i]))
        if not again:
            continue
        links, cut = _links([p for f in fs for p in (("correction", f.id), ("expense", f.expense_id))])
        last = fs[-1]
        out.append(
            Issue("shop_line", key, len(fs), len({f.seen_at.astimezone(MANILA).date() for f in fs}),
                  fs[0].seen_at, last.seen_at, links, cut, again, last.shop, last.line, last.was)
        )  # fmt: skip
    return out


def _failures(lines: Sequence[Line], start: datetime, end: datetime) -> list[Issue]:
    groups: dict[tuple[str, str], list[Line]] = defaultdict(list)
    week = [x for x in sorted(lines, key=lambda x: x.id) if start <= x.at < end]
    tasks_stopped = {x.job_id for x in week if x.event == "task" and x.outcome != "done" and x.job_id}
    for line in week:
        if line.event == "wake_up" and line.job_id in tasks_stopped:
            continue
        found = _failure(line)
        if found is not None:
            groups[found].append(line)
    out = []
    for (kind, key), ls in groups.items():
        runs = len({x.job_id or f"line_{x.id}" for x in ls})
        if runs < 2 or kind == "tool_refused" and len(ls) < TOOL_TIMES:
            continue
        links, cut = _links([("diary", f"dl_{x.id}") for x in ls])
        out.append(Issue(kind, key, len(ls), runs, ls[0].at, ls[-1].at, links, cut))
    return out


def _fault(name: str) -> bool:
    """A count that names what stopped a run (services/wake.py, _name)."""
    return (
        name.startswith("fault_")
        or name.endswith("_error")
        or name in ("crashed", "stuck", "not_a_row", "not_forked")
    )


def _failure(line: Line) -> tuple[str, str] | None:
    names = list(line.counts)
    if line.event == "tool_call" and line.outcome in FAILED:
        tool = next((n for n in names if n.startswith("tool_")), None)
        return None if tool is None else ("tool_refused", tool.removeprefix("tool_")[:KEY_MAX])
    if line.event == "task" and line.outcome != "done":
        task = next((n for n in names if n in TASKS), None)
        why = next((n for n in names if n not in TASKS and n != "cost_unknown"), "unknown")
        return None if task is None else ("task_fault", f"{task}:{why}"[:KEY_MAX])
    if line.event == "wake_up" and line.outcome == "couldnt_finish":
        return "run_fault", next((n for n in sorted(names) if _fault(n)), "unknown")
    return None
