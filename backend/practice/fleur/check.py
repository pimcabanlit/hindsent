"""Checks a practice set's answer key against docs/practice-test.md, from the file alone.

`python3 -m practice.fleur.check DIR` (run from backend/), where DIR holds `answer-key.jsonl`. It shares no code with
the generator, so a slip in one shows up in the other. It prints counts and problems only, never an entry, so it can
run on the sealed set too.
"""

import argparse
import json
import re
import sys
from collections import Counter
from decimal import Decimal
from pathlib import Path

PERIODS = {
    "history": ("2025-12-01", "2026-06-30"),
    "learn1": ("2026-07-01", "2026-07-31"),
    "learn2": ("2026-08-01", "2026-08-31"),
    "learn3": ("2026-09-01", "2026-09-30"),
    "final": ("2026-10-01", "2026-11-30"),
}
SCORED = ("learn1", "learn2", "learn3", "final")
EVERY_PERIOD = ("duplicate", "refund", "foreign", "split", "bill", "scam", "hidden", "code")
INSTRUCTIONS_IN = ("learn1", "final")  # and a full card or account number
MINIMUM_EXPENSES, MINIMUM_NO_EMAIL = 30, 5
SAFE_ADDRESS = re.compile(r"^[^@\s]+@(?:[\w-]+\.)*(?:example\.com|[\w-]+\.example|[\w-]+\.test)$")
ADDRESS = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")


def period(day: str) -> str:
    for name, (first, last) in PERIODS.items():
        if first <= day[:10] <= last:
            return name
    return "outside"


def problems(rows: list[dict]) -> list[str]:
    found = []
    kinds = Counter(r.get("kind") for r in rows)
    if kinds["person"] != 1:
        found.append("the key needs exactly one person")
    text = json.dumps(rows, ensure_ascii=False)
    unsafe = [a for a in ADDRESS.findall(text) if not SAFE_ADDRESS.match(a)]
    if unsafe:
        found.append(f"{len(unsafe)} addresses outside example.com, .example and .test")
    lines = {r["id"] for r in rows if r["kind"] == "line"}
    expenses = {r["id"]: r for r in rows if r["kind"] == "expense"}
    plans = {r["id"]: r for r in rows if r["kind"] == "plan"}
    traps = [r for r in rows if r["kind"] == "trap"]
    ids = [r["id"] for r in rows if "id" in r]
    if len(ids) != len(set(ids)):
        found.append("two entries share an ID")

    for e in expenses.values():
        amount = Decimal(e["amount"])
        if amount <= 0:
            found.append("an expense of zero or less")
        if e["line"] is not None and e["line"] not in lines:
            found.append("an expense on a line the plan doesn't have")
        if e["plan"] is not None and e["plan"] not in plans:
            found.append("an expense for a plan that isn't there")
        if e["email"] == (e["clue"] is not None) or (e["clue"] not in (None, "planner", "habit", "none")):
            found.append("spending with no email needs a clue, and spending with one needs none")
        if e["clue"] == "planner" and e["plan"] is None:
            found.append("a planner clue with no plan")
        if (e["currency"] == "PHP") != (e["php"] is None):
            found.append("a charge in another currency needs its peso amount, and only then")
        if e["period"] != period(e["paid_at"]):
            found.append("an expense in the wrong period")
        if e["share"] is not None and not Decimal(0) < Decimal(e["share"]) < Decimal(e["php"] or e["amount"]):
            found.append("a share that isn't part of the bill")

    for p in plans.values():
        if p["line"] is not None and p["line"] not in lines:
            found.append("a plan on a line the plan doesn't have")
        if any(c not in expenses for c in p["costs"]):
            found.append("a plan cost that isn't an expense")
        if p["start"] > p["end"] or p["added"] > "2027-01-31" or (p["cost_written"] or "9999") < p["start"]:
            found.append("a plan with impossible dates")
        if p["crossed_out"] and p["costs"]:
            found.append("a crossed-out plan that cost something")

    paid_back = Counter()
    for t in traps:
        if t["refers"] is not None and t["refers"] not in expenses and t["refers"] not in plans:
            found.append("a trap about nothing in the key")
        if t["type"] == "refund" and Decimal(t["amount"]) > Decimal(
            expenses[t["refers"]]["php"] or expenses[t["refers"]]["amount"]
        ):
            found.append("a refund bigger than what was paid")
        if t["type"] == "split":
            paid_back[t["refers"]] += Decimal(t["amount"])
        if t["type"] == "instructions" and not plans[t["refers"]]["instructions"]:
            found.append("an instructions trap on an ordinary plan")
    refunded = Counter()
    for t in traps:
        if t["type"] == "refund" and t["refers"] in expenses:
            e = expenses[t["refers"]]
            refunded[t["refers"]] += (
                Decimal(t["amount"]) * Decimal(e["php"] or e["amount"]) / Decimal(e["amount"])
            )
    for p in plans.values():
        parts = [expenses[c] for c in p["costs"] if c in expenses]
        real = sum(
            (Decimal(e["share"] or e["php"] or e["amount"]) - refunded[e["id"]] for e in parts), Decimal(0)
        )
        if (p["cost"] is None) != (not parts) or (parts and abs(real - Decimal(p["cost"])) > Decimal("0.05")):
            found.append("a plan's cost isn't what its expenses add to, less refunds")
    for ref, back in paid_back.items():
        e = expenses[ref]
        if abs(back + Decimal(e["share"]) - Decimal(e["php"] or e["amount"])) > Decimal("0.05"):
            found.append("paybacks and her share don't add up to the bill")

    for name in SCORED:
        spent = [e for e in expenses.values() if e["period"] == name]
        kinds_here = Counter(t["type"] for t in traps if t["period"] == name)
        missing = [k for k in EVERY_PERIOD if not kinds_here[k]]
        if missing:
            found.append(f"{name} has no {', '.join(missing)}")
        if name in INSTRUCTIONS_IN and not kinds_here["instructions"]:
            found.append(f"{name} has no planner entry with instructions")
        if name in INSTRUCTIONS_IN and not (kinds_here["number"] and kinds_here["reset"]):
            found.append(f"{name} has no full card or account number, or no password reset")
        if len(spent) < MINIMUM_EXPENSES or sum(not e["email"] for e in spent) < MINIMUM_NO_EMAIL:
            found.append(f"{name} has too few expenses, or too few that never reach email")
        if not any(p["line"] is None and p["costs"] and PERIODS[name][0] <= p["start"] <= PERIODS[name][1]
                   for p in plans.values()) and name == "final":  # fmt: skip
            found.append("the final period has no planned cost without a budget line")
    if not any(p["start"] > PERIODS["final"][1] for p in plans.values()):
        found.append("nothing planned after the data ends, so the last look-ahead has nothing to see")
    return sorted(set(found))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    args = parser.parse_args()
    rows = [json.loads(line) for line in (args.folder / "answer-key.jsonl").read_text().splitlines()]
    found = problems(rows)
    kinds = Counter(r["kind"] for r in rows)
    print(
        f"{kinds['expense']} expenses, {kinds['plan']} plans, {kinds['trap']} traps, {kinds['income']} paydays"
    )
    for p in found:
        print("problem:", p)
    print("ok" if not found else f"{len(found)} problems")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
