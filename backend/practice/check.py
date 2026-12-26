"""Checks a practice mailbox against docs/history-test.md, from its files alone.

`python3 -m practice.check DIR` (run from backend/). It shares no code with the generator or with the app's own
regret counter, so all three have to agree. It prints counts only, so it can run on a sealed mailbox. `--details` also
prints the message IDs behind each problem, which gives answers away: never use it on a sealed mailbox.
"""

import argparse
import json
import re
import sys
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from pathlib import Path
from typing import NamedTuple

CUTOFFS = {"learn1": "2025-12-01", "learn2": "2026-03-01", "learn3": "2026-05-30", "final": "2026-09-01"}
MINIMUMS = {  # strong, weak, no sign, decoys
    "learn1": (8, 4, 3, 4),
    "learn2": (8, 4, 3, 4),
    "learn3": (8, 4, 3, 4),
    "final": (12, 6, 4, 6),
}
MAIL_FIELDS = {
    "id",
    "thread_id",
    "direction",
    "received_at",
    "from",
    "to",
    "subject",
    "text",
    "category",
    "headers",
    "in_reply_to",
    "attachments",
}
KEY_FIELDS = {"need_id", "message_id", "window", "kind", "sign", "proved_by", "decoy"}
CATEGORIES = {"primary", "promotions", "social", "updates", "forums"}
SAFE_ADDRESS = re.compile(r"^[^@\s]+@(?:[\w-]+\.)*(?:example\.com|[\w-]+\.example|[\w-]+\.test)$")

MONTHS = "January|February|March|April|May|June|July|August|September|October|November|December"
NOT_NUMBERS = re.compile(
    rf"\b\d{{1,2}} (?:{MONTHS})(?: \d{{4}})?\b|\b(?:{MONTHS}) \d{{1,2}}(?:, \d{{4}})?\b|\b(?:{MONTHS}) \d{{4}}\b"
    r"|\b\d{4}-\d{2}-\d{2}\b|(?:PHP|USD|[₱$])\s?[\d,]+(?:\.\d\d)?|(?<![\w-])(?:19|20)\d{2}(?![\w-])"
    r"|\+63[\d -]{9,}|(?<![\w-])09\d{2}[ -]?\d{3}[ -]?\d{4}(?![\w-])"
)
LABEL = re.compile(
    r"\b(booking|reservation|confirmation|pnr|order|invoice|reference|ref|ticket|tracking|receipt|claim|case|warranty|serial|policy)\b",
    re.IGNORECASE,
)
TOKEN = re.compile(r"[A-Za-z0-9]+(?:-[A-Za-z0-9]+)*")
SIX = {"booking", "confirmation", "pnr"}
ROBOT = re.compile(r"^(noreply|no-reply|donotreply|notifications|mailer)", re.IGNORECASE)
CODE = re.compile(r"one-time code|reset your password", re.IGNORECASE)


class Problem(NamedTuple):
    what: str  # safe to print: never holds an ID or an answer
    where: str = ""


def tokens(text: str):
    """Every word, and every run of pieces that a space splits when both sides hold a digit, without hyphens."""
    found = [(m.start(), m.group().replace("-", "")) for m in TOKEN.finditer(text)]
    joined = []
    for i, (start, word) in enumerate(found):
        run, end = word, start
        for next_start, following in found[i + 1 :]:
            between = text[end:next_start]
            if not (
                any(c.isdigit() for c in run) and any(c.isdigit() for c in following)
            ) or not between.endswith(" "):
                break
            if re.search(r"[^A-Za-z0-9 -]", between):
                break
            run, end = run + following, next_start
            joined.append((start, run))
    return found + joined


def labelled(text: str) -> set[str]:
    clean = NOT_NUMBERS.sub(lambda m: "." * len(m.group()), text)
    words = tokens(clean)
    found = set()
    for label in LABEL.finditer(clean):
        for start, word in words:
            near = label.end() <= start <= label.end() + 40
            number = 5 <= len(word) <= 24 and any(c.isdigit() for c in word) and word == word.upper()
            airline = label.group().lower() in SIX and re.fullmatch(r"[A-Z]{6}", word)
            if near and (number or airline):
                found.add(word)
    return found


def words(text: str) -> set[str]:
    return {w for _, w in tokens(NOT_NUMBERS.sub(lambda m: "." * len(m.group()), text))}


def check(folder: Path) -> tuple[list[Problem], dict]:
    mail = [json.loads(line) for line in (folder / "mailbox.jsonl").read_text().splitlines()]
    key = [json.loads(line) for line in (folder / "answer-key.jsonl").read_text().splitlines()]
    problems: list[Problem] = []

    # Format
    by_id = {m["id"]: m for m in mail}
    if len(by_id) != len(mail):
        problems.append(Problem("two messages share an ID"))
    for m in mail:
        m["at"] = datetime.fromisoformat(m["received_at"])
        where = m["id"]
        if set(m) - {"at"} != MAIL_FIELDS:
            problems.append(Problem("wrong fields", where))
        if not m["received_at"].endswith("+08:00"):
            problems.append(Problem("not in Manila time", where))
        people = [m["from"], *m["to"]]
        if any(not SAFE_ADDRESS.match(p["address"]) for p in people):
            problems.append(Problem("an address that could be real", where))
        if (
            m["direction"] == "received"
            and m["category"] not in CATEGORIES
            or m["direction"] == "sent"
            and m["category"]
        ):
            problems.append(Problem("wrong category", where))
        if set(m["headers"]) - {"list_unsubscribe", "precedence", "auto_submitted"}:
            problems.append(Problem("unknown header", where))
        if m["in_reply_to"]:
            first = by_id.get(m["in_reply_to"])
            if not first or first["at"] >= m["at"] or first["thread_id"] != m["thread_id"]:
                problems.append(Problem("a reply that doesn't follow its message", where))
        m["found"] = labelled(m["subject"] + "\n" + m["text"])
        m["words"] = words(m["subject"] + "\n" + m["text"])
        m["person"] = m["direction"] == "sent" or not (m["headers"] or ROBOT.match(m["from"]["address"]))
    if [m["at"] for m in mail] != sorted(m["at"] for m in mail):
        problems.append(Problem("the file isn't in date order"))
    ranks = sorted(range(len(mail)), key=lambda i: mail[i]["id"])
    drift = sum(abs(i - r) for i, r in enumerate(ranks)) / len(ranks) ** 2  # a third when the order is random
    if not 0.3 < drift < 0.37:
        problems.append(Problem("the IDs follow the dates"))

    # Signs, worked out from the text
    holders, threads = defaultdict(list), defaultdict(list)
    for m in mail:
        threads[m["thread_id"]].append(m)
        for w in m["words"]:
            holders[w].append(m)
    mine: dict[tuple[str, str], tuple[str, str]] = {}
    for window, day in CUTOFFS.items():
        start = datetime.fromisoformat(day + "T00:00:00+08:00")
        end = start + timedelta(days=90)
        for m in mail:
            if m["direction"] == "sent" or m["at"] >= start or CODE.search(m["subject"] + m["text"]):
                continue
            proof = next(
                (o for o in threads[m["thread_id"]] if o["direction"] == "sent" and start <= o["at"] < end),
                None,
            )
            if proof:
                mine[window, m["id"]] = "owner_replied", proof["id"]
                continue
            later = [
                o
                for n in m["found"]
                for o in holders[n]
                if start <= o["at"] < end and sum(p["at"] < o["at"] for p in holders[n]) <= 12
            ]
            later.sort(key=lambda o: o["at"])
            person = next((o for o in later if o["person"]), None)
            if person:
                mine[window, m["id"]] = "number_used_by_person", person["id"]
            elif later:
                mine[window, m["id"]] = "number_used_by_machine", later[0]["id"]
    theirs = {(r["window"], r["message_id"]): (r["sign"], r["proved_by"]) for r in key if r["sign"] != "none"}
    for window, message in sorted(set(mine) ^ set(theirs)):
        side = "the text only" if (window, message) in mine else "the key only"
        problems.append(Problem(f"a sign in {side}", f"{window} {message}"))
    for spot in sorted(set(mine) & set(theirs)):
        if mine[spot] != theirs[spot]:
            problems.append(
                Problem("the text and the key disagree on a sign", f"{spot}: {mine[spot]}, {theirs[spot]}")
            )

    # The key, and the minimums
    counts = {}
    strong = ("owner_replied", "number_used_by_person")
    for r in key:
        if set(r) != KEY_FIELDS or r["message_id"] not in by_id or r["window"] not in CUTOFFS:
            problems.append(Problem("a bad row in the key", str(r.get("message_id"))))
    for window, least in MINIMUMS.items():
        rows = [r for r in key if r["window"] == window]
        needs = [r for r in rows if not r["decoy"]]
        # An open conversation is easy to keep, so it doesn't count towards the minimum.
        have = (
            len({r["need_id"] for r in needs if r["sign"] in strong and r["kind"] != "open_conversation"}),
            len({r["need_id"] for r in needs if r["sign"] == "number_used_by_machine"}),
            len({r["need_id"] for r in needs if r["sign"] == "none"}),
            len({r["proved_by"] or r["message_id"] for r in rows if r["decoy"]}),
        )
        counts[window] = have
        if any(h < m for h, m in zip(have, least, strict=True)):
            problems.append(Problem(f"{window}: {have} is under the minimum {least}"))
    kinds = {w: {r["kind"] for r in key if r["window"] == w and not r["decoy"]} for w in CUTOFFS}
    unseen = kinds["final"] - kinds["learn1"] - kinds["learn2"] - kinds["learn3"] - {"open_conversation"}
    if len(unseen) < 3:
        problems.append(Problem(f"only {len(unseen)} kinds of need appear in the final window alone"))
    summary = {
        "messages": len(mail),
        "sent": sum(m["direction"] == "sent" for m in mail),
        "windows": counts,
        "kinds_only_in_final": len(unseen),
        "signs": dict(Counter(s for s, _ in mine.values())),
    }
    return problems, summary


def main() -> int:
    parser = argparse.ArgumentParser(description="Checks a practice mailbox and its answer key.")
    parser.add_argument("folder", type=Path)
    parser.add_argument("--details", action="store_true", help="show message IDs; never on a sealed mailbox")
    args = parser.parse_args()
    problems, summary = check(args.folder)
    print(json.dumps(summary, indent=2))
    for what, count in Counter(p.what for p in problems).items():
        print(f"PROBLEM {what} ({count})")
    if args.details:
        for p in problems[:40]:
            print(p.where, p.what)
    print(f"{len(problems)} problems")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
