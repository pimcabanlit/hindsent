"""Writes a practice mailbox: `python3 -m practice.make --out DIR` (run from backend/).

The files stay out of git. `practice/mailbox-a.json` holds their hashes, so a change to the mailbox is always visible.
"""

import argparse
import json
from pathlib import Path

from .engine import lines, sha256
from .mailbox_a import MailboxA

RECORD = Path(__file__).with_name("mailbox-a.json")


def make() -> tuple[bytes, bytes, dict]:
    mailbox, key, facts = MailboxA().build()
    mail, answers = lines(mailbox), lines(key)
    facts["sha256"] = {"mailbox": sha256(mail), "answers": sha256(answers)}
    return mail, answers, facts


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True, help="folder to write to, outside the repo")
    parser.add_argument(
        "--record", action="store_true", help="also save the hashes in practice/mailbox-a.json"
    )
    args = parser.parse_args()
    mail, answers, facts = make()
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "mailbox.jsonl").write_bytes(mail)
    (args.out / "answer-key.jsonl").write_bytes(answers)
    text = json.dumps(facts, indent=2) + "\n"
    (args.out / "facts.json").write_text(text)
    if args.record:
        RECORD.write_text(text)
    print(f"{facts['messages']} messages written to {args.out}")


if __name__ == "__main__":
    main()
