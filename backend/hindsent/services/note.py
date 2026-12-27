"""The 8 AM note's sender (docs/architecture.md, Overnight, then the 8 AM note; build plan, Phase 4, task 5). On the
main Sprite only.

`python -m hindsent.services.note send` is what the 8:00 Manila automation starts, as root, because only root can read
the push signing key. It reads the key first, then gives up root for the user that owns `owner.db`, and only then
opens it. It sends the day's note once, to each phone signed up, whatever runs again: the note is taken for sending
in one statement (`Briefs.claim`), and a note already taken is never sent again. When no run made a note today, it
writes and sends one that says so, because a missing note says nothing.

The add-on fetches the note itself at 8:00 (`services/owner.py`); this only pushes it to iPhones. One diary line a
send, counts only: never the note, a phone's address or the key.
"""

import argparse
import json
import os
import sys
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import Engine

from hindsent.core.settings import Settings
from hindsent.domain import brief as brief_
from hindsent.domain import fleur
from hindsent.domain.brief import Brief
from hindsent.domain.checkins import NUDGE
from hindsent.domain.receipts import MANILA
from hindsent.infrastructure.db.engine import open_db
from hindsent.infrastructure.db.owner.migrate import owner_db, upgrade_owner
from hindsent.infrastructure.db.owner.repository import Briefs, Checkins, Diary, DiaryLine, PushSubscriptions
from hindsent.infrastructure.push import Pusher, PushError, load_key

KEY = Path("/etc/fleur-push/vapid-private.pem")
EMPTY = {"logged": 0, "logged_pesos": 0, "not_logged": 0, "looked_ahead": 0, "coming": 0, "asks": 0,
         "nudge_days": None, "items": {}}  # fmt: skip


def todays(engine: Engine, now: datetime) -> Brief:
    """The day's note, or, when no run made one, one that says so, kept as the day's note."""
    day, notes = now.astimezone(MANILA).date(), Briefs(engine)
    if notes.get(day) is None:
        notes.keep(day, now, job_id=None, outcome="nothing_to_do", trouble="no_run", **EMPTY)
    return Brief.from_row(notes.get(day))


def as_it_stands(engine: Engine, brief: Brief, now: datetime) -> Brief:
    """The note with its questions and nudge counted again from the check-ins (brief.as_now; Phase 6, task 5), as her
    site shows it."""
    quiet = Checkins(engine)
    waiting = {checkin for checkin, kind, _, _ in quiet.waiting(now) if kind != NUDGE}
    return brief_.as_now(brief, waiting, quiet.waiting_nudge())


def send(engine: Engine, pusher: Pusher, now: datetime) -> tuple[str, dict[str, int]]:
    """Sends the day's note to each phone, once. The outcome, as the diary's word, and counts."""
    if now.tzinfo is None:
        raise ValueError("a time without a time zone")
    brief, notes, phones = todays(engine, now), Briefs(engine), PushSubscriptions(engine)
    brief = as_it_stands(engine, brief, now)  # a question answered since 7:00, anywhere, isn't sent at 8:00
    if not notes.claim(brief.day):
        return "refused", {"already_sent": 1}
    title, text = fleur.note(brief)
    url = brief_.tap(brief)
    counts = {"phones": 0, "pushed": 0, "push_failed": 0, "phones_gone": 0, "no_answer": 0, "no_run": 0}
    counts["no_run"] = int(brief.trouble == "no_run")
    for phone in phones.active():
        counts["phones"] += 1
        try:
            status = pusher.send(phone.endpoint, phone.p256dh, phone.auth, title, text, url)
        except PushError:
            status = 0
        phones.answered(phone.id, status, now)
        if 200 <= status < 300:
            counts["pushed"] += 1
            continue
        counts["push_failed"] += 1
        counts["phones_gone"] += status in (404, 410)
        counts["no_answer"] += status == 0
    notes.sent(brief.day, counts["pushed"], counts["push_failed"], now)
    outcome = "couldnt_finish" if counts["push_failed"] else "done" if counts["phones"] else "nothing_to_do"
    return outcome, counts


def drop_root(path: Path) -> None:
    """When run as root, become the user and group that own `path`, for good, before anything else is opened."""
    if os.geteuid() != 0:
        return
    owner = path.stat()
    if owner.st_uid == 0:
        raise PermissionError("the data folder belongs to root, so the sender won't open it as root")
    os.setgroups([])
    os.setgid(owner.st_gid)
    os.setuid(owner.st_uid)
    if os.geteuid() == 0 or os.getegid() == 0:
        raise PermissionError("couldn't give up root")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m hindsent.services.note", description="Fleur's 8 AM note."
    )
    commands = parser.add_subparsers(dest="command", required=True)
    go = commands.add_parser("send", help="push the day's note to each phone, once")
    go.add_argument("--key", type=Path, default=KEY)
    commands.add_parser("show", help="the day's note as the phones would get it, sending nothing")
    phone = commands.add_parser(
        "add-phone", help="sign up one phone from a push address file, as a browser gave it"
    )
    phone.add_argument("file", type=Path)
    args = parser.parse_args(argv)

    key = load_key(args.key) if args.command == "send" else None
    given = json.loads(args.file.read_text()) if args.command == "add-phone" else None
    path = owner_db(Settings().data_dir)
    drop_root(path.parent)
    upgrade_owner(path)
    engine = open_db(path)
    now = datetime.now(UTC)
    if args.command == "show":
        brief = Briefs(engine).get(now.astimezone(MANILA).date())
        shown = as_it_stands(engine, Brief.from_row(brief), now) if brief else None
        print(*fleur.note(shown) if shown else ("no note yet today",), sep="\n")
        return 0
    if args.command == "add-phone":
        PushSubscriptions(engine).add(given["endpoint"], given["keys"]["p256dh"], given["keys"]["auth"], now)
        print("added 1 phone")
        return 0
    outcome, counts = send(engine, Pusher(key), now)
    Diary(engine).write(
        DiaryLine(at=datetime.now(UTC), event="note", started_by="automation", counts={k: v for k, v in counts.items() if v},
                  outcome=outcome)
    )  # fmt: skip
    print(outcome, json.dumps(counts, sort_keys=True))
    return 0 if outcome in ("done", "nothing_to_do", "refused") else 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as fault:  # noqa: BLE001 - only its kind is printed: a traceback can hold a phone's address
        print(f"stopped: {type(fault).__name__}", file=sys.stderr)
        sys.exit(1)
