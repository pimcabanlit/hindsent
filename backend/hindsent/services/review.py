"""Her weekly self-review (build plan, Phase 7, task 4; the rules in domain/review.py; docs/architecture.md, Her weekly
self-review). On the main Sprite only.

- **The review** (`step`, in the daily run after how a month ended, on the first run on or after a Monday in Manila):
  the week before is read from owner.db only, her trace's lines (names, whole numbers and IDs) and the owner's
  corrections of her rows' lines, and plain code groups what repeats into issues of fixed kinds, each with one fix.
  The week is kept once, with its issues, their links by ID and the fingerprint of each, all at once. A week with more
  lines than one review reads is kept as `couldnt_finish`, with no issue. Owner.db refusing it leaves the week for the
  next run, and the run goes on (S23).
- **The owner's answer** (`accept`, `decline`, `undo`, from this command): a yes names the issue's fingerprint, and
  plain code checks that what owner.db holds still gives it. Only a shop's fix changes what she does, as a shop rule;
  the others record that the owner took them on. A rule is taken back with `undo`.
- **A rule at work** (`on_rules`, in the daily run before her notes): each expense from a shop with a rule, its name
  squashed, goes on the rule's line, if the plan still has it. Only the line changes, and plain code still checks the
  rest against the email.

Nothing here reads an email, a sheet or calls the model; what it gives the run is counts and IDs, and each week
reviewed gets a `self_review` diary line of its own.

    python -m hindsent.services.review weeks                     the weeks reviewed, with their counts
    python -m hindsent.services.review show [WEEK]               a week's issues, each with its fix and fingerprint
    python -m hindsent.services.review accept ID FINGERPRINT     the owner's yes to one issue's fix
    python -m hindsent.services.review decline ID                the owner's no
    python -m hindsent.services.review undo ID                   takes back a shop rule the owner accepted
    python -m hindsent.services.review rules                     the shop rules at work
"""

import argparse
import sys
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime

from sqlalchemy import Engine
from sqlalchemy.exc import SQLAlchemyError

from hindsent.core.settings import Settings
from hindsent.domain import fleur, review
from hindsent.domain.corrections import plan_line
from hindsent.domain.receipts import MANILA, Readings
from hindsent.infrastructure.db.engine import open_db
from hindsent.infrastructure.db.owner.migrate import owner_db, upgrade_owner
from hindsent.infrastructure.db.owner.repository import Diary, DiaryLine, KeptIssue, NotAnAnswer, Reviews


@dataclass
class Looked:
    """What the step did, for the daily run's diary: counts, and the week and its issues by ID."""

    counts: Counter = field(default_factory=Counter)
    ids: list[str] = field(default_factory=list)


def _week(book: Reviews, now: datetime) -> date | None:
    """The week due, if she had run by its end: a week before her first run isn't hers to review."""
    week = review.due(book.weeks(), now)
    return week if week is not None and book.ran_before(review.bounds(week)[1]) else None


def due(engine: Engine, now: datetime) -> bool:
    return _week(Reviews(engine), now) is not None


def step(engine: Engine, now: datetime, job_id: str | None, started_by: str) -> Looked:
    """Reviews the week before this one, once."""
    done = Looked()
    book = Reviews(engine)
    try:
        week = _week(book, now)
        if week is None:
            return done
        start, end = review.bounds(week)
        lines = book.lines(start, end, review.LINES_MAX + 1)
        fixed = book.fixed(start - review.LOOK_BACK, end, review.FIXED_MAX)
        if len(lines) > review.LINES_MAX:
            outcome, issues, cut, skipped, lines = "couldnt_finish", [], 0, 0, lines[: review.LINES_MAX]
            done.counts["review_too_big"] = 1
        else:
            outcome = "done"
            issues, cut, skipped = review.group(week, lines, fixed, book.answered(end - review.AGAIN))
        kept = book.keep(week, outcome, len(lines), len(fixed), issues, cut, skipped, job_id, now)
    except SQLAlchemyError:
        done.counts["review_unkept"] = 1
        return done
    if kept is None:
        return done
    done.counts["weeks_reviewed"] = 1
    done.counts["review_issues"] = len(kept)
    done.ids += [f"{week:%Y-%m-%d}", *kept]
    counts = Counter(i.kind for i in issues)
    counts.update({"lines": len(lines), "corrections": len(fixed), "issues": len(issues), "issues_cut": cut,
                   "answered": skipped, "too_big": int(outcome != "done")})  # fmt: skip
    Diary(engine).write(
        DiaryLine(at=now, event="self_review", started_by=started_by, job_id=job_id,
                  counts={k: v for k, v in counts.items() if v}, ids=[f"{week:%Y-%m-%d}", *kept][:100],
                  outcome=outcome if outcome != "done" or issues else "nothing_to_do")
    )  # fmt: skip
    return done


def on_rules(engine: Engine, readings: Readings, lines: Sequence[str]) -> tuple[Readings, int]:
    """Her readings with the owner's shop rules applied: an expense whose shop, squashed, has a rule goes on its line,
    when the plan has that line. Returns the readings and how many moved."""
    rules = Reviews(engine).rules()
    if not rules:
        return readings, 0
    out, moved = [], 0
    for r in readings.readings:
        rule = rules.get(review.squash(r.shop or "")) if r.kind == "expense" else None
        line = plan_line(rule, lines) if rule is not None else None
        if line is not None and r.line != line:
            r, moved = r.model_copy(update={"line": line}), moved + 1
        out.append(r)
    return Readings(readings=out), moved


# The command


def _when(at: datetime) -> str:
    return f"{at.astimezone(MANILA):%Y-%m-%d %H:%M}"


def show(engine: Engine, week: date | None = None) -> list[str]:
    book = Reviews(engine)
    weeks = book.weeks()
    week = week or (weeks[-1] if weeks else None)
    kept = None if week is None else book.week(week)
    if kept is None:
        return ["no week reviewed yet" if week is None else f"{week} wasn't reviewed"]
    said = [
        (
            f"week of {kept.week} {kept.outcome}, reviewed {_when(kept.reviewed_at)}: {kept.lines} lines of my trace, "
            f"{kept.corrections} corrections, {kept.issues} issues ({kept.issues_cut} left out, "
            f"{kept.answered} answered lately)"
        )
    ]
    for i in book.issues(week):
        said += _issue(i)
    return said


def _issue(i: KeptIssue) -> list[str]:
    said = [
        f"  {i.id} {i.state}" + (f" {_when(i.answered_at)}" if i.answered_at else ""),
        f"    {fleur.review_issue(i.kind, i.key, i.times, i.runs, i.again, i.shop, i.line, i.was)}",
        f"    Fix: {fleur.review_fix(i.fix, i.key, i.shop, i.line)}",
        f"    fingerprint {i.fingerprint}",
    ]
    by_kind: dict[str, list[str]] = {}
    for kind, ref in i.links:
        by_kind.setdefault(kind, []).append(ref)
    said += [f"    {kind}: {' '.join(refs)}" for kind, refs in by_kind.items()]
    if i.links_cut:
        said.append(f"    and {i.links_cut} more")
    return said


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m hindsent.services.review",
        description="Her weekly self-review, and the owner's answers.",
    )
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("weeks", help="the weeks reviewed")
    one = commands.add_parser("show", help="a week's issues, the latest by default")
    one.add_argument("week", nargs="?", type=date.fromisoformat, help="its Monday, such as 2026-12-21")
    yes = commands.add_parser("accept", help="the owner's yes to one issue's fix")
    yes.add_argument("issue_id")
    yes.add_argument("fingerprint")
    no = commands.add_parser("decline", help="the owner's no")
    no.add_argument("issue_id")
    back = commands.add_parser("undo", help="takes back a shop rule the owner accepted")
    back.add_argument("issue_id")
    commands.add_parser("rules", help="the shop rules at work")
    args = parser.parse_args(argv)
    path = owner_db(Settings().data_dir)
    upgrade_owner(path)
    engine = open_db(path)
    book, now = Reviews(engine), datetime.now(UTC)
    if args.command == "weeks":
        weeks = [book.week(w) for w in book.weeks()]
        for w in weeks:
            print(w.week, w.outcome, f"{w.lines} lines", f"{w.corrections} corrections", f"{w.issues} issues")
        if not weeks:
            print("no week reviewed yet")
    elif args.command == "show":
        print("\n".join(show(engine, args.week)))
    elif args.command in ("accept", "decline"):
        try:
            issue = book.answer(
                args.issue_id, args.command == "accept", now, getattr(args, "fingerprint", None)
            )
        except NotAnAnswer as refused:
            print(f"refused: {refused}")
            return 1
        print(fleur.review_answered(issue.state, issue.fix))
    elif args.command == "undo":
        print(fleur.review_undone(book.undo(args.issue_id, now)))
    else:
        for key, line in sorted(book.rules().items()):
            print(f"{key} -> {line}")
        if not book.rules():
            print("no shop rule yet")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as fault:  # noqa: BLE001 - only its kind is printed
        print(f"stopped: {type(fault).__name__}", file=sys.stderr)
        sys.exit(1)
