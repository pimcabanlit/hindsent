"""Prints what the plain rules clear and regret on a practice mailbox: `python3 -m practice.results DIR`.

Counts only. It also grades our own counting against the answer key: needs that no sign can show.
"""

import argparse
import json
from collections.abc import Callable
from pathlib import Path

from hindsent.domain.baselines import look_back, simple_rule
from hindsent.domain.cutcopy import cut
from hindsent.domain.mailbox import Message
from hindsent.domain.periods import PERIODS, PRESENT
from hindsent.domain.regrets import count, signs_after
from hindsent.domain.rules import Mail, Outcome

RULES: dict[str, Callable[[Mail], Outcome]] = {"Simple rule": simple_rule, "90-day look-back": look_back}
HEAD = ("Period", "Rule", "Candidates", "Cleared", "Strong", "Weak", "Needs", "Weak decoys", "No sign, in the key",
        "Kept with a strong sign")  # fmt: skip


def results(mailbox: bytes, answers: bytes, rules=RULES) -> list[tuple]:
    mail = [Message.model_validate_json(line) for line in mailbox.splitlines()]
    key = [json.loads(line) for line in answers.splitlines()]
    rows = []
    for period in PERIODS:
        copy = cut(mail, period.cutoff, b"practice mail needs no secret key")
        inbox = Mail(copy.copy)
        signs = signs_after(
            mail, copy, frozenset(f.message.id for f in inbox.candidates), period.ends, copied_at=PRESENT
        )
        mine = [r for r in key if r["window"] == period.name]
        decoys = {r["message_id"] for r in mine if r["decoy"]}
        hidden = {r["message_id"] for r in mine if r["sign"] == "none" and not r["decoy"]}
        for name, rule in rules.items():
            outcome = rule(inbox)
            n = count(outcome, copy, signs)
            cleared = {copy.originals[i] for i in outcome.cleared}
            rows.append(
                (period.name, name, n.candidates, n.cleared, len(n.strong), len(n.weak), n.separate_needs,
                 sum(r.original in decoys for r in n.weak), len(cleared & hidden),
                 f"{n.candidates_strong - len(n.strong)} of {n.candidates_strong}")
            )  # fmt: skip
    return rows


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    folder = parser.parse_args().folder
    rows = results((folder / "mailbox.jsonl").read_bytes(), (folder / "answer-key.jsonl").read_bytes())
    for row in (HEAD, ["---"] * len(HEAD), *rows):
        print(f"| {' | '.join(f'{v:,}' if isinstance(v, int) else v for v in row)} |")


if __name__ == "__main__":
    main()
