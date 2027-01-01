"""The waitlist, for Pim alone, on the main Sprite as the public site's own user or root: how many joined, who, and
taking someone off when they ask. Nothing here sends anything: Pim invites people by hand.

    python -m hindsent.services.waitlist --data-dir /srv/fleur-public/data count
    python -m hindsent.services.waitlist --data-dir DIR list
    python -m hindsent.services.waitlist --data-dir DIR remove EMAIL
"""

import argparse
from pathlib import Path

from hindsent.core.settings import settings
from hindsent.infrastructure.db.waitlist import Waitlist, open_waitlist, shaped, waitlist_db


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m hindsent.services.waitlist", description=__doc__)
    parser.add_argument("--data-dir", type=Path, default=None, help="the public site's data folder")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("count", help="how many emails the list holds")
    sub.add_parser("list", help="each email and when it joined, oldest first")
    r = sub.add_parser("remove", help="take one email off the list")
    r.add_argument("email")
    args = parser.parse_args(argv)
    book = Waitlist(open_waitlist(waitlist_db(args.data_dir or settings().data_dir)))
    if args.command == "count":
        print(book.count())
    elif args.command == "list":
        for email, joined in book.everyone():
            print(f"{joined:%Y-%m-%d %H:%M} UTC  {email}")
    else:
        email = shaped(args.email)
        print("removed" if email is not None and book.remove(email) else "not on the list")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
