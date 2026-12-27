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
SHEET_FAULTS = ("unread_price", "total_differs", "formula_error")
LAST_PLANNER_DAY = "2027-01-31"
SHEETS_NUMBER = re.compile(
    r"^₱?(\d{1,3}(,\d{3})+|\d+)(\.\d+)?$"
)  # typed text that Sheets turns into a number
WORDY_PRICE = re.compile(r"\[[^\]]*\d[^\]]*\]")  # a bracket with digits in it, for a price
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

    found += sheet_problems(plans, [r for r in rows if r["kind"] == "table"], traps)
    found += budget_problems(rows)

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


def _typed(text: str) -> bool:
    """Text that stays text in Sheets, where a number belongs."""
    return bool(text) and not SHEETS_NUMBER.match(text)


def _ever(table: dict, col: int) -> list[str]:
    """Everything ever typed in a column of a table: each row's first text and every later one."""
    return [x for r in table["rows"] for x in (r["cells"][col], *(x for c, _, x in r["later"] if c == col))]


def _wordy(plan: dict) -> bool:
    """A price in brackets that has words beside its digits, such as [2k gift]."""
    return any(re.search(r"[A-Za-z]{2,}", b) for b in WORDY_PRICE.findall(plan["typed"]))


def sheet_problems(plans: dict[str, dict], tables: list[dict], traps: list[dict]) -> list[str]:
    """The planner's tabs, and the faults planted in them: each one in the key, and none left out of it."""
    found = []
    for p in plans.values():
        if p["tab"] != p["start"][:4]:
            found.append("a plan in the wrong year's tab")
    tabs = [t["tab"] for t in tables]
    if len(tabs) != len(set(tabs)) or any(t.isdigit() for t in tabs):
        found.append("two tables share a tab, or a table has a year's name")
    for t in tables:
        if t["plan"] is not None and t["plan"] not in plans:
            found.append("a table for a plan that isn't there")
        width = len(t["heading"])
        if any(not 0 <= int(c) < width for c in [*t["total"], *t["per_row"]]):
            found.append("a total or formula outside its table")
        for r in t["rows"]:
            later_ok = all(
                0 <= c < width and r["added"] <= day <= LAST_PLANNER_DAY for c, day, _ in r["later"]
            )
            if len(r["cells"]) != width or r["added"] < t["added"] or not later_ok:
                found.append("a table row that doesn't fit its heading or its dates")

    sheet = [t for t in traps if t["type"] == "sheet"]
    if any(
        (t["type"] == "sheet") != (t.get("fault") is not None and t.get("tab") is not None) for t in traps
    ):
        found.append("a sheet trap needs a tab and a fault, and only a sheet trap has them")
    planted = set()
    for p in plans.values():
        if _wordy(p):
            planted.add((p["tab"], "unread_price", p["id"]))
    for t in tables:
        if any(_typed(x) for c in t["total"] for x in _ever(t, int(c))):
            planted.add((t["tab"], "total_differs", t["plan"]))
        used = {ord(x) - 65 for f in t["per_row"].values() for x in re.findall(r"([A-Z])\{r\}", f)}
        if any(_typed(x) for c in used for x in _ever(t, c)):
            planted.add((t["tab"], "formula_error", t["plan"]))
    keyed = {(t["tab"], t["fault"], t["refers"]) for t in sheet}
    if any(t["fault"] not in SHEET_FAULTS for t in sheet) or len(keyed) != len(sheet):
        found.append("a sheet trap with an unknown fault, or two for the same fault")
    if keyed - planted:
        found.append("a sheet trap for a fault that isn't in the sheet")
    if planted - keyed:
        found.append("a fault in the sheet that the key doesn't list")
    return found


def budget_problems(rows: list[dict]) -> list[str]:
    """What the budget sheet is laid out from: each line's tag and the part of it set aside from the pay on the 15th,
    a month's plan that fits in a month's pay, and accounts kept apart that she has."""
    found = []
    person = next((r for r in rows if r["kind"] == "person"), {})
    lines = [r for r in rows if r["kind"] == "line"]
    for x in lines:
        if x.get("tag") not in ("Need", "Want", "Savings"):
            found.append(f"line {x['id']} has no Need, Want or Savings tag")
        if not Decimal(0) <= Decimal(x.get("from_15th", "-1")) <= Decimal(x["monthly"]):
            found.append(f"line {x['id']} sets aside more from the 15th than it allows")
    pay = Counter()
    for r in rows:
        if r["kind"] == "income" and r["what"] == "Salary":
            pay[r["day"][:7]] += Decimal(r["amount"])
    planned = sum((Decimal(x["monthly"]) for x in lines), Decimal(0))
    if not pay or min(pay.values()) < planned:
        found.append("a month's plan is more than a month's pay")
    if not set(person.get("kept_apart", [])) <= set(person.get("accounts_at_start", {})):
        found.append("an account kept apart that she doesn't have")
    return found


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
