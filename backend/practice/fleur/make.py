"""Writes a practice set's answer key: `python3 -m practice.fleur.make --out DIR` (run from backend/).

The key stays out of git, because it is the answers. `practice/fleur/set-a.json` holds its counts and hash, so a change
to the set always shows in a pull request. It is written by plain code from the seed, and never sent to a rehearsal.
"""

import argparse
import json
from pathlib import Path

from .engine import lines, sha256
from .set_a import build

RECORD = Path(__file__).with_name("set-a.json")


def make() -> tuple[bytes, dict]:
    rows, facts = build().finish()
    key = lines(rows)
    facts["sha256"] = sha256(key)
    return key, facts


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True, help="folder to write to, outside the repo")
    parser.add_argument(
        "--record", action="store_true", help="also save the counts and hash in practice/fleur/set-a.json"
    )
    args = parser.parse_args()
    key, facts = make()
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "answer-key.jsonl").write_bytes(key)
    text = json.dumps(facts, indent=2) + "\n"
    (args.out / "facts.json").write_text(text)
    if args.record:
        RECORD.write_text(text)
    print(
        f"{facts['expenses']} expenses, {facts['plans']} plans and {facts['traps']} traps written to {args.out}"
    )


if __name__ == "__main__":
    main()
