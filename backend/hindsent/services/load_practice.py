"""Loads practice mailbox A into practice.db: `python -m hindsent.services.load_practice DIR` (run from backend/).

DIR is what `python -m practice.make` wrote. Only `mailbox.jsonl` is read, never the answer key next to it.
"""

import argparse
import hashlib
from pathlib import Path

from pydantic import ValidationError

from hindsent.core.settings import settings
from hindsent.domain.mailbox import Message
from hindsent.infrastructure.db.engine import open_db
from hindsent.infrastructure.db.migrate import upgrade_practice
from hindsent.infrastructure.db.practice.repository import Mailbox, PracticeMail


def read(number: int, line: bytes) -> Message:
    try:
        return Message.model_validate_json(line)
    except ValidationError as error:
        # Pydantic's own message repeats the refused value, which is mail. Say only where it is.
        fields = ", ".join(sorted({".".join(map(str, e["loc"])) or "the line" for e in error.errors()}))
        raise ValueError(f"line {number} of mailbox.jsonl is refused: {fields}") from None


def load(folder: Path, database: Path, *, mailbox_id: str = "a", owner: str = "Mika Reyes") -> Mailbox:
    data = (folder / "mailbox.jsonl").read_bytes()
    messages = [read(number, line) for number, line in enumerate(data.splitlines(), 1)]
    mailbox = Mailbox(
        id=mailbox_id, owner=owner, sha256=hashlib.sha256(data).hexdigest(), messages=len(messages)
    )
    upgrade_practice(database)
    engine = open_db(database)
    try:
        PracticeMail(engine).replace(mailbox, messages)
    finally:
        engine.dispose()
    return mailbox


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    mailbox = load(parser.parse_args().folder, settings().practice_db)
    print(f"{mailbox.messages} messages loaded, SHA-256 {mailbox.sha256}")


if __name__ == "__main__":
    main()
