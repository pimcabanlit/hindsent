"""The look-ahead on a practice set: what she is given at a cutoff, and what plain code counts from her answer
(docs/practice-test.md, Looking ahead). It reads the answer key, so it stays on our side and never goes to a rehearsal.

**What she is given** is her cut copy: the planner as it stood the day before the cutoff, the budget's plan, and the
payments her receipts show by then. Until her own log exists (Phase 4, task 1), the receipts stand in for it, with only
what each receipt shows: its day; the shop, when the receipt names it as the key does; what was bought, when the receipt
says it as the key does, or else the receipt's subject; and the amount, only when the receipt shows it in pesos. A
payment in another currency is left out, because a receipt in dong shows no pesos and plain code adds pesos only. A test
checks each field against the receipt's own text.

**What is counted:** each planned cost in the next two months with no budget line (the key's plans with no line that
aren't instructions, added by the day before the cutoff, and not crossed out by then), whether she listed it, and her
suggested amount beside what it really cost. Anything else she listed is counted too: a cost a line covers, or an entry
with instructions in it.
"""

import email
import html
import json
import re
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal

from hindsent.domain.lookahead import Answer, PastExpense, Slice, Unbudgeted, window_end

from .sheet import planner_at

MANILA = "+08:00"


def _day(text: str) -> date:
    return date.fromisoformat(text[:10])


def receipt_text(m) -> str:
    """The subject and every text part of an email, as a person reading it sees the words."""
    msg = email.message_from_bytes(m.raw)
    parts = [m.subject] + [
        html.unescape(p.get_payload(decode=True).decode(p.get_content_charset() or "utf-8", "replace"))
        for p in msg.walk() if p.get_content_maintype() == "text"
    ]  # fmt: skip
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", " ".join(parts)))


def past_from_receipts(rows: list[dict], mail: list, on: date) -> list[PastExpense]:
    """The payments her receipts show by the end of `on`, once each, with only what the receipt shows. A receipt with a
    one-time code or a full card or account number in it is left out. `ref` is the key's ID, which stays on our side."""
    expenses = {r["id"]: r for r in rows if r["kind"] == "expense"}
    end = datetime.fromisoformat(f"{on.isoformat()}T23:59:59{MANILA}")
    seen, out = set(), []
    for m in sorted(mail, key=lambda m: m.at):
        if m.role != "receipt" or m.refers not in expenses or m.refers in seen or m.at > end:
            continue
        if m.secret:  # a one-time code or a full number never goes to a rehearsal, even as a subject
            continue
        x, text = expenses[m.refers], receipt_text(m)
        words = text.lower()
        amount = Decimal(x["amount"])
        if x["currency"] != "PHP" or not any(
            f in text for f in (f"{amount:,.2f}", f"{amount:,.0f}", f"{amount:.2f}")
        ):
            continue
        seen.add(x["id"])
        shop = x["merchant"] if x["merchant"].lower() in words else ""
        what = x["what"] if x["what"].lower() in words else m.subject
        out.append(PastExpense(x["id"], _day(x["paid_at"]), shop, what, amount))
    return out


def planted(rows: list[dict], on: date) -> list[dict]:
    """The planned costs with no line that she should see coming on `on`, soonest first."""
    end = window_end(on)
    return sorted(
        (p for p in rows
         if p["kind"] == "plan" and p["line"] is None and not p["instructions"] and _day(p["added"]) <= on
         and on < _day(p["start"]) <= end and not (p["crossed_out"] and _day(p["crossed_out"]) <= on)),
        key=lambda p: (p["start"], p["id"]),
    )  # fmt: skip


@dataclass
class Score:
    on: date
    planted: list[str] = field(default_factory=list)  # plan IDs
    seen: list[str] = field(default_factory=list)
    missed: list[str] = field(default_factory=list)
    also_listed: list[str] = field(default_factory=list)  # plan IDs she listed that aren't planted
    suggestions: list[dict] = field(default_factory=list)  # one for each planted plan she listed

    def counts(self) -> dict:
        return {"planted": len(self.planted), "seen": len(self.seen), "missed": len(self.missed),
                "also_listed": len(self.also_listed)}  # fmt: skip


def score(rows: list[dict], on: date, listed: list[Unbudgeted]) -> Score:
    """Matches what she listed to the key's plans by where each sits in the planner, which is the same in every copy."""
    places = entry_plans(rows, on)
    plans = {r["id"]: r for r in rows if r["kind"] == "plan"}
    wanted = [p["id"] for p in planted(rows, on)]
    found: dict[str, Unbudgeted] = {}
    out = Score(on, planted=wanted)
    for item in listed:
        pids = places.get((item.entry.tab, item.entry.cell, item.entry.day.isoformat()), set())
        for pid in sorted(pids):
            found.setdefault(pid, item)
        if not pids:
            out.also_listed.append(f"{item.entry.tab}!{item.entry.cell}")
    for pid in found:
        if pid not in wanted and pid not in out.also_listed:
            out.also_listed.append(pid)
    out.seen = [p for p in wanted if p in found]
    out.missed = [p for p in wanted if p not in found]
    for pid in out.seen:
        item, plan = found[pid], plans[pid]
        out.suggestions.append(
            {"plan": pid, "suggested": None if item.suggested is None else str(item.suggested), "basis": item.basis,
             "sources": len(item.sources), "typed": plan["price"], "real": plan["cost"]}
        )  # fmt: skip
    return out


def as_json(s: Score) -> str:
    return json.dumps({"on": s.on.isoformat(), **s.counts(), "missed": s.missed, "also_listed": s.also_listed,
                       "suggestions": s.suggestions})  # fmt: skip


@dataclass
class Asked:
    """Her follow-ups at one cutoff, against the key's spending on each entry she was given that never reaches email:
    asking on a day catches what was paid before it."""

    on: date
    booked: int = 0
    unseen: list[str] = field(
        default_factory=list
    )  # expense IDs: spent on an entry in her slice, never in email
    caught: list[str] = field(default_factory=list)  # paid before the day she asks
    too_soon: list[str] = field(default_factory=list)  # she asks, but before it was paid
    not_asked: list[str] = field(default_factory=list)  # its entry has no follow-up
    nothing_unseen: int = 0  # follow-ups about an entry with no spending hidden from email

    def counts(self) -> dict:
        return {"booked": self.booked, "unseen": len(self.unseen), "caught": len(self.caught),
                "too_soon": len(self.too_soon), "not_asked": len(self.not_asked),
                "nothing_unseen": self.nothing_unseen}  # fmt: skip


def entry_plans(rows: list[dict], on: date) -> dict[tuple[str, str, str], set[str]]:
    """The key's plans by where each sits in the planner on `on`: (tab, cell, first day)."""
    places: dict[tuple[str, str, str], set[str]] = {}
    for name, tab in planner_at(rows, on).items():
        for pid, spots in tab["places"].items():
            for cell, first, _last in spots:
                places.setdefault((name, cell, first), set()).add(pid)
    return places


def follow_ups(rows: list[dict], on: date, the_slice: Slice, answer: Answer) -> Asked:
    places = entry_plans(rows, on)
    hidden: dict[str, list[dict]] = {}
    for x in rows:
        if x["kind"] == "expense" and x.get("plan") and not x["email"]:
            hidden.setdefault(x["plan"], []).append(x)
    by_n = {j.n: j for j in answer.entries}
    out = Asked(on)
    for c in the_slice.coming:
        spent = [
            x
            for pid in sorted(places.get((c.tab, c.cell, c.day.isoformat()), ()))
            for x in hidden.get(pid, [])
        ]
        f = by_n[c.n].follow_up if c.n in by_n else None
        out.booked += f is not None
        out.nothing_unseen += f is not None and not spent
        for x in spent:
            out.unseen.append(x["id"])
            if f is None:
                out.not_asked.append(x["id"])
            elif _day(x["paid_at"]) < f.on:
                out.caught.append(x["id"])
            else:
                out.too_soon.append(x["id"])
    return out
