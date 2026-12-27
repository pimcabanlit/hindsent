"""Writes a practice set's answer key: `python3 -m practice.fleur.make --out DIR` (run from backend/).

It also writes `planner.json` and `budget.json`, the planner and the budget sheet as they stand when the data ends, laid
out for Sheets: what goes into the demo account's two sheets. They hold no answers: where each planner entry sits is left
out (`sheet.copy_at`), and the budget sheet holds no ID from the key (`budget.typed_at`). And it writes the set's mail,
one file for each email in `mail/`, with `mail/index.jsonl` saying which Gmail category each goes in: what goes into the
demo Gmail (`receipts.py`). Which email is about what is in the key, not in the mail.

The key stays out of git, because it is the answers. `practice/fleur/set-a.json` holds its counts and hash, so a change
to the set always shows in a pull request. It is written by plain code from the seed, and never sent to a rehearsal.
"""

import argparse
import json
from collections import Counter
from pathlib import Path

from . import budget, receipts
from .engine import END, PERIODS, lines, sha256
from .set_a import build
from .sheet import copy_at

RECORD = Path(__file__).with_name("set-a.json")


def make() -> tuple[bytes, dict, list[receipts.Mail]]:
    book = build()
    rows, facts = book.finish()
    mail = receipts.build(rows, book.seed)
    rows += [m.row() for m in mail]
    key = lines(rows)
    facts["mail"] = len(mail)
    for name in PERIODS:
        facts["by_period"][name]["mail"] = dict(
            sorted(Counter(m.role for m in mail if m.row()["period"] == name).items())
        )
    facts["sha256"] = sha256(key)
    facts["planner_sha256"] = sha256(planner(rows))
    facts["budget_sha256"] = sha256(budget_sheet(rows))
    facts["mail_sha256"] = sha256(mail_index(mail))
    return key, facts, mail


def mail_index(mail: list[receipts.Mail]) -> bytes:
    """Each email's file, Gmail category and hash: all the loader needs, and no answer."""
    return lines([{"file": f"{m.id}.eml", "category": m.category, "sha256": m.row()["sha256"]} for m in mail])


def write_mail(folder: Path, mail: list[receipts.Mail]) -> None:
    """One file for each email, and the index, in place of any mail written before."""
    folder.mkdir(parents=True, exist_ok=True)
    for old in folder.glob("*.eml"):
        old.unlink()
    for m in mail:
        (folder / f"{m.id}.eml").write_bytes(m.raw)
    (folder / "index.jsonl").write_bytes(mail_index(mail))


def planner(rows: list[dict]) -> bytes:
    return (json.dumps(copy_at(rows, END), ensure_ascii=False, indent=1) + "\n").encode()


def budget_sheet(rows: list[dict]) -> bytes:
    return (json.dumps(budget.typed_at(rows, END), ensure_ascii=False, indent=1) + "\n").encode()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True, help="folder to write to, outside the repo")
    parser.add_argument(
        "--record", action="store_true", help="also save the counts and hash in practice/fleur/set-a.json"
    )
    args = parser.parse_args()
    key, facts, mail = make()
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "answer-key.jsonl").write_bytes(key)
    write_mail(args.out / "mail", mail)
    rows = [json.loads(line) for line in key.decode().splitlines()]
    (args.out / "planner.json").write_bytes(planner(rows))
    (args.out / "budget.json").write_bytes(budget_sheet(rows))
    text = json.dumps(facts, indent=2) + "\n"
    (args.out / "facts.json").write_text(text)
    if args.record:
        RECORD.write_text(text)
    print(
        f"{facts['expenses']} expenses, {facts['plans']} plans, {facts['traps']} traps and {facts['mail']} emails "
        f"written to {args.out}"
    )


if __name__ == "__main__":
    main()
