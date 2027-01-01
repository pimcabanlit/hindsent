"""The waitlist from its public copy (services/public_copy.py): an email and when it joined, and nothing else.

It lives in `waitlist.db`, a file of the public site's own, beside nothing of the owner's. Its one table is made here
by its own definition, not by a migration, since the public site may not load the migrations (tests/test_layers.py).
Only its folder's user can open it. Emails are never logged, and the site gives the same answer for an email it has
and one it hasn't, so nobody can learn from it who is on the list.
"""

import re
from datetime import datetime
from pathlib import Path
from typing import Literal

from sqlalchemy import CheckConstraint, Engine, delete, func, insert, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from .engine import UtcTime, open_db

FOLDER, FILE = "waitlist", "waitlist.db"
EMAIL_MAX = 254
# A plain address: a name, one @, and a domain with a dot. No spaces, quotes, angle brackets or control characters
EMAIL = re.compile(
    r"[^\s@<>\"'(),;:\\\[\]\x00-\x1f\x7f]{1,64}@[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?)+"
)


class Base(DeclarativeBase):
    pass


class WaitRow(Base):
    __tablename__ = "waitlist"
    __table_args__ = (
        CheckConstraint(
            f"typeof(email) = 'text' AND length(email) BETWEEN 3 AND {EMAIL_MAX} AND instr(email, char(0)) = 0"
            " AND email = lower(email)",
            name="email_shaped",
        ),
    )

    email: Mapped[str] = mapped_column(primary_key=True)  # as given, in lower case
    joined_at: Mapped[datetime] = mapped_column(UtcTime)


def waitlist_db(data_dir: Path) -> Path:
    return data_dir / FOLDER / FILE


def shaped(text: str) -> str | None:
    """An email as the list keeps it, or None for text that isn't a plain address."""
    email = text.strip().lower()
    return email if len(email) <= EMAIL_MAX and EMAIL.fullmatch(email) else None


def open_waitlist(path: Path) -> Engine:
    """Only the user that runs this can open the folder or the file."""
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    path.parent.chmod(0o700)
    engine = open_db(path)
    Base.metadata.create_all(engine)
    path.chmod(0o600)
    return engine


class Waitlist:
    def __init__(self, engine: Engine):
        self.engine = engine

    def join(self, email: str, now: datetime, most: int) -> Literal["joined", "already", "full"]:
        """Keeps an email once. `most` is how many the list holds at most."""
        with self.engine.begin() as db:
            if db.execute(select(WaitRow.email).where(WaitRow.email == email)).first():
                return "already"
            if db.execute(select(func.count()).select_from(WaitRow)).scalar_one() >= most:
                return "full"
            try:
                db.execute(insert(WaitRow).values(email=email, joined_at=now))
            except IntegrityError:
                return "already"
        return "joined"

    def count(self) -> int:
        with self.engine.connect() as db:
            return db.execute(select(func.count()).select_from(WaitRow)).scalar_one()

    def everyone(self) -> list[tuple[str, datetime]]:
        with self.engine.connect() as db:
            return [
                (r.email, r.joined_at)
                for r in db.execute(select(WaitRow.email, WaitRow.joined_at).order_by(WaitRow.joined_at))
            ]

    def remove(self, email: str) -> bool:
        with self.engine.begin() as db:
            return db.execute(delete(WaitRow).where(WaitRow.email == email)).rowcount > 0
