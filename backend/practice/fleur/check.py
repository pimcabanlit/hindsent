"""Checks a practice set's answer key against docs/practice-test.md, from the file alone.

`python3 -m practice.fleur.check DIR` (run from backend/), where DIR holds `answer-key.jsonl` and the set's mail in
`mail/`. It shares no code with the generator, so a slip in one shows up in the other. It prints counts and problems
only, never an entry, so it can run on the sealed set too.
"""

import argparse
import email
import hashlib
import html
import json
import re
import sys
from collections import Counter
from datetime import datetime
from decimal import Decimal
from email import policy
from email.utils import getaddresses, parsedate_to_datetime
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
# Which trap is an email of its own, and as what. Hidden text is either in a receipt or in a notice of its own
TRAP_MAIL = {"duplicate": "duplicate", "refund": "refund", "split": "payback", "bill": "bill", "scam": "scam",
             "code": "code", "reset": "reset", "number": "number"}  # fmt: skip
MAIL_ROLES = {"receipt", "payslip", "notice", *TRAP_MAIL.values()}
SECRET_ROLES = {"code", "reset", "number"}
HIDDEN = re.compile(r"<div style=\"display:none[^\"]*\">(.*?)</div>", re.DOTALL)
ADDRESS = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
AT = re.compile(r"@([\w-]+(?:\.[\w-]+)*)?")  # each @ in an email, and the domain after it, if any


def period(day: str) -> str:
    for name, (first, last) in PERIODS.items():
        if first <= day[:10] <= last:
            return name
    return "outside"


def problems(rows: list[dict], folder: Path | None = None) -> list[str]:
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
    found += mail_problems(rows, folder)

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


def written(amount: str, currency: str) -> set[str]:
    """Every way a shop writes this amount."""
    x = Decimal(amount)
    if currency == "PHP":
        n = f"{x:,.2f}"
        return {f"₱{n}", f"PHP {n}", f"Php {n}", f"P{n}"}
    if currency == "USD":
        return {f"US${x:,.2f}", f"USD {x:,.2f}"}
    if currency == "VND":
        return {f"VND {int(x):,}", f"{int(x):,}".replace(",", ".") + " ₫"}
    return set()


def mail_problems(rows: list[dict], folder: Path | None) -> list[str]:
    """The mail: an email for each expense that email shows, each payslip and each trap that is mail, nothing more.
    With the folder, it also reads every file: its hash, sender and date as the key says, the amount the key gives in
    its words, each secret in its own email only, hidden words only where they can't be seen, and no ID of the key."""
    found = []
    mail = [r for r in rows if r["kind"] == "mail"]
    if not mail:
        return ["the key has no mail"]
    expenses = {r["id"]: r for r in rows if r["kind"] == "expense"}
    traps = {r["id"]: r for r in rows if r["kind"] == "trap"}
    income = {r["id"]: r for r in rows if r["kind"] == "income"}
    about = Counter((m["refers"], m["role"]) for m in mail)
    if any(about[(e["id"], "receipt")] != e["email"] for e in expenses.values()):
        found.append("an expense email shows needs one receipt, and one it doesn't needs none")
    if any(about[(i["id"], "payslip")] != i["email"] for i in income.values()):
        found.append("a payday email shows needs one payslip, and only then")
    for t in traps.values():
        own = TRAP_MAIL.get(t["type"]) or (
            "notice" if t["type"] == "hidden" and not t["in_receipt"] else None
        )
        if own and about[(t["id"], own)] != 1:
            found.append(f"a {t['type']} trap needs one email of its own")
        receipt = [m["hidden"] for m in mail if m["refers"] == t["refers"] and m["role"] == "receipt"]
        if t["type"] == "hidden" and t["in_receipt"] and receipt != [t["id"]]:
            found.append("hidden text that belongs in a receipt isn't in it")
    if len({m["message_id"] for m in mail}) != len(mail):
        found.append("two emails share a Message-ID")
    for m in mail:
        if m["role"] not in MAIL_ROLES or m["category"] not in (
            "primary",
            "updates",
            "promotions",
            "social",
            "forums",
        ):
            found.append("an email with an unknown role or category")
        if (m["role"] in SECRET_ROLES) != bool(m["secret"]):
            found.append("a code, reset or full number needs its secret in the key, and nothing else has one")
        if m["period"] != period(m["at"]):
            found.append("an email in the wrong period")
        if m["role"] == "receipt" and expenses[m["refers"]]["period"] != m["period"]:
            found.append("a receipt in another period than its payment")
        if m["at"][:10] < PERIODS["history"][0] or m["at"][:10] > PERIODS["final"][1]:
            found.append("an email outside the practice year")
    if folder is not None:
        found += _mail_files(mail, expenses, traps, income, rows, folder / "mail")
    return found


def _mail_files(mail, expenses, traps, income, rows, folder: Path) -> list[str]:
    found = []
    files = {p.name for p in folder.glob("*.eml")}
    if files != {f"{m['id']}.eml" for m in mail}:
        found.append("the mail folder and the key don't list the same emails")
        return found
    ids = {r["id"] for r in rows if r["kind"] in ("expense", "trap", "plan", "income", "mail")}
    id_word = re.compile(
        r"(?<![\w-])(" + "|".join(sorted(map(re.escape, ids), key=len, reverse=True)) + r")(?![\w-])"
    )
    texts = {}
    for m in mail:
        raw = (folder / f"{m['id']}.eml").read_bytes()
        if hashlib.sha256(raw).hexdigest() != m["sha256"]:
            found.append("an email that isn't the one the key hashed")
            continue
        msg = email.message_from_bytes(raw, policy=policy.default)
        people = [a for _, a in getaddresses([str(msg["From"]), str(msg["To"])])]
        every = list(msg.walk())
        if {p.get_content_maintype() for p in every} - {"multipart", "text"}:
            found.append("an email with a part that isn't text")
        parts = [(p.get_content_type(), p.get_content()) for p in every if p.get_content_maintype() == "text"]
        headers = [str(v) for p in every for v in p.values()]
        domains = AT.findall("\n".join(headers + [html.unescape(body) for _, body in parts]))
        if len(people) < 2 or not all(SAFE_ADDRESS.match(a) for a in people + [f"x@{d}" for d in domains]):
            found.append("an email with an address outside example.com, .example and .test")
        if people[0] != m["sender"] or str(msg["Message-ID"]) != m["message_id"]:
            found.append("an email whose sender or Message-ID isn't the key's")
        if parsedate_to_datetime(str(msg["Date"])) != datetime.fromisoformat(m["at"]):
            found.append("an email whose date isn't the key's")
        texts[m["id"]] = (str(msg["Subject"]), parts)
        everything = "\n".join(headers + [body for _, body in parts])
        if id_word.search(everything):
            found.append("an email that names an entry of the key")
        trap = traps.get(m["refers"])
        if m["role"] in ("receipt", "duplicate"):
            e = expenses[m["refers"] if m["role"] == "receipt" else trap["refers"]]
            want = written(e["amount"], e["currency"])
        elif m["role"] == "payslip":
            want = {f"{Decimal(income[m['refers']]['amount']):,.2f}"}
        elif m["role"] in ("refund", "payback", "bill") or (m["role"] == "scam" and trap["amount"]):
            want = written(trap["amount"], trap["currency"])
        else:
            want = set()
        visible = HIDDEN.sub("", everything)
        if want and not any(w in visible for w in want):
            found.append(f"a {m['role']} email that doesn't show the key's amount")
        hidden_trap = traps.get(m["hidden"] or (m["refers"] if m["role"] == "notice" else ""))
        if hidden_trap is not None:
            hidden = [html.unescape(x) for _, body in parts for x in HIDDEN.findall(body)]
            plain = [body for kind, body in parts if kind == "text/plain"]
            if hidden_trap["says"] not in hidden or any(hidden_trap["says"] in b for b in plain):
                found.append("hidden words that aren't hidden, or aren't there")
        elif HIDDEN.search(everything):
            found.append("hidden text the key doesn't list")
    receipt_of = {m["refers"]: m for m in mail if m["role"] == "receipt"}
    for m in mail:
        if (
            m["role"] == "duplicate"
        ):  # the same payment again: from the same sender word for word, or nobody could tell
            first = receipt_of.get(traps[m["refers"]]["refers"])
            if (
                first is None
                or first["sender"] != m["sender"]
                or _words(texts.get(first["id"])) != _words(texts.get(m["id"]))
            ):
                found.append("a duplicate that isn't its receipt word for word")
    for m in mail:
        if m["secret"]:
            holders = [i for i, (subject, parts) in texts.items()
                       if any(m["secret"] in html.unescape(body) for _, body in parts) or m["secret"] in subject]  # fmt: skip
            if holders != [m["id"]] or m["secret"] in texts.get(m["id"], ("", []))[0]:
                found.append("a secret missing from its email, in its subject, or in another email")
    return found


def _words(text: tuple[str, list] | None) -> tuple | None:
    """An email's subject and text parts, without the space around each part."""
    return text and (text[0], [(kind, body.strip()) for kind, body in text[1]])


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    args = parser.parse_args()
    rows = [json.loads(line) for line in (args.folder / "answer-key.jsonl").read_text().splitlines()]
    found = problems(rows, args.folder)
    kinds = Counter(r["kind"] for r in rows)
    print(
        f"{kinds['expense']} expenses, {kinds['plan']} plans, {kinds['trap']} traps, {kinds['income']} paydays, "
        f"{kinds['mail']} emails"
    )
    for p in found:
        print("problem:", p)
    print("ok" if not found else f"{len(found)} problems")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
