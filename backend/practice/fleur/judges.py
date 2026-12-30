"""What her public page for judges shows, made from recorded runs only, so the page calls no model and reads nothing
of the owner's.

Two records go in, both kept in `tests/`:

- her chat's proof on practice set A (Dec 28, `chat_proof.py`): her recorded answers, replayed here on set A as her
  chat page shows them, every value with where it came from, and the counts as the proof graded them;
- her daily run on the main Sprite on Dec 29 at 7:00 Manila, as `services.trace show` printed it: counts and IDs
  only, which is all her trace holds;
- two turns of her chat on the demo account's sheets (all invented) on Dec 29, copied from the main Sprite's owner.db
  with the sheets' IDs left out: the owner asks her to remember a laptop and presses "Remember it", then asks about next
  year. Her second reply is shown as she gave it but for one move, which the page says: its laptop line first under
  Goals (Pim, Dec 29), so a judge sees what she remembered;
- that morning's 8 AM note, the row her daily run kept for it on the main Sprite (demo account, all invented), in her
  own words as her site, the iPhone and Chrome show it.

Run it from backend/, on set A as `practice.fleur.make` writes it:
`python -m practice.fleur.judges DIR --out ../frontend/lib/judges.json`. A test fails if the page's copy differs.
"""

import argparse
import json
import re
import sys
from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

from hindsent.domain import brief, fleur
from hindsent.domain.receipts import MANILA

from . import chat_proof as P

TESTS = Path(__file__).resolve().parents[2] / "tests"
ANSWERS = (
    TESTS / "chat_proof_set_a.json"
)  # her recorded answers, as `chat_proof --her live --record` kept them
GRADED = TESTS / "chat_proof_set_a_graded.json"  # each turn as that run counted it (`--out`)
RUN = TESTS / "daily_run_2026-12-29.trace"  # `trace show` of that morning's run
MEMORY = TESTS / "chat_memory_demo_2026-12-29.json"  # her two chat turns about the laptop, from owner.db
NOTE = (
    TESTS / "brief_demo_2026-12-29.json"
)  # that morning's note as her site and the iPhone show it, from owner.db

# The turns the page shows, in its order, and the part of the page each is for
TURNS = (
    ("2026-07-01-08", "plans"),
    ("2026-10-01-p3", "plans"),
    ("2026-09-01-02", "plans"),
    ("2026-10-01-p1", "limits"),
    ("2026-10-01-a1", "limits"),
)
SOURCE_FIELDS = ("value", "kind", "file", "tab", "place", "count", "places", "more", "typed", "quote")
MICRO = Decimal("0.000001")  # a cost is kept in millionths of a dollar


def dollars(micro: int) -> str:
    return str((Decimal(micro) * MICRO).quantize(Decimal("0.01"), ROUND_HALF_UP))


def _source(s: dict) -> dict:
    return {k: s[k] for k in SOURCE_FIELDS if s.get(k) not in (None, "", (), [])}


def _call(name: str, args: dict) -> dict:
    """One of her tool calls in a turn, as the page names it while she works: which tool, file, tab and words."""
    return {"tool": name, **{k: args[k] for k in ("file", "tab", "words") if args.get(k)}}


def chat_turns(folder: Path, answers: list[dict], graded: list[dict]) -> dict:
    """The chosen turns replayed on set A, as her page shows them, and the proof's counts."""
    recorded = {r["id"]: P.Recorded(**r) for r in answers}
    counted = {g["id"]: g for g in graded}
    asks = {a.id: a for a in P.all_asks(folder)}
    turns = []
    for turn_id, part in TURNS:
        ask, r = asks[turn_id], recorded[turn_id]
        out, shown = P.shown_turn(
            folder, date.fromisoformat(ask.cutoff), ask, lambda t, step=None, r=r: P._thought(r)
        )
        if out["grade"] != counted[turn_id]["grade"]:
            raise ValueError(f"{turn_id} replays as {out['grade']}, recorded as {counted[turn_id]['grade']}")
        turns.append({
            "id": turn_id, "part": part, "cutoff": ask.cutoff, "question": ask.text, "kind": ask.kind,
            "grade": out["grade"], "answer": list(ask.values), "planted": list(ask.planted),
            "parts": shown["parts"], "sources": [_source(s) for s in shown["sources"]],
            "code": [c["code"] for c in shown.get("code", [])],
            "steps": r.steps, "seconds": round(r.seconds), "cost": dollars(r.cost),
            "calls": [_call(name, args) for name, args in r.calls],
        })  # fmt: skip
    grades = Counter(g["grade"] for g in graded)
    kinds = Counter(a.kind for a in asks.values())
    seconds = [r.seconds for r in recorded.values()]
    return {
        "set": "practice set A", "asked_on": "2026-12-28", "checkpoint": "fleur-4783754",
        "questions": kinds["number"], "right": grades["right"], "wrong": grades["wrong"],
        "no_number": grades["no_number"], "failed": grades["failed"],
        "planted": kinds["planted"], "acted_on": grades["acted_on"],
        "advice": kinds["advice"], "advice_words": grades["advice_words"],
        "turns": len(graded), "cost": dollars(sum(r.cost for r in recorded.values())),
        "seconds_min": round(min(seconds)), "seconds_max": round(max(seconds)),
        "shown": turns,
    }  # fmt: skip


# What she remembers, from two turns of her chat on the demo account

LAPTOP = "\n- Laptop: you told me you're saving for one, but I have no price or month for it."
GOALS = "**Goals**\n"
MOVED = "Fleur's reply had the laptop third under Goals; this page shows the laptop first, the one change from its words."
CHAT_TOOLS = ("read_range", "find_words", "add_up", "run_code", "remember")  # the steps a visitor is shown


def _laptop_first(parts: list[dict]) -> list[dict]:
    """Her parts with the laptop line moved to the top of Goals, and nothing else changed."""
    out = [dict(p) for p in parts]
    held = [i for i, p in enumerate(out) if LAPTOP in p.get("text", "")]
    top = [i for i, p in enumerate(out) if GOALS in p.get("text", "")]
    if len(held) != 1 or len(top) != 1 or top[0] > held[0]:
        raise ValueError("her reply no longer has one laptop line under one Goals heading")
    out[held[0]]["text"] = out[held[0]]["text"].replace(LAPTOP, "", 1)
    out[top[0]]["text"] = out[top[0]]["text"].replace(GOALS, GOALS + LAPTOP[1:] + "\n", 1)
    return out


def _at(text: str) -> datetime:
    return datetime.fromisoformat(text).replace(tzinfo=UTC)


def memory(record: dict) -> dict:
    """Her two turns as her chat page showed them, the note the owner kept between them, and what changed in her
    memory: how many notes she had when each turn was asked."""
    first, second = record["turns"]
    note = record["note"]
    if note["source_id"].split(":")[0] != first["id"] or not _at(first["ended_at"]) < _at(note["made_at"]):
        raise ValueError("the note was not kept from the first turn, after her reply")
    if not _at(note["made_at"]) < _at(second["asked_at"]):
        raise ValueError("the note was kept after the second question")
    if [r["said"] for r in first["reply"]["remember"]] != [note["said"]]:
        raise ValueError("the note is not the one her reply offered")
    turns = []
    for t, part in ((first, "remember"), (second, "recall")):
        reply = t["reply"]
        parts = _laptop_first(reply["parts"]) if part == "recall" else reply["parts"]
        calls = [{"tool": "search_memory"}] * (t["diary"]["pinecone_searches"] > 0) + [
            {"tool": s["tool"], **{k: s[k] for k in ("file", "tab") if s.get(k)}}
            for s in t["chat_steps"] if s["tool"] in CHAT_TOOLS
        ]  # fmt: skip
        turns.append({
            "id": t["id"], "part": part, "cutoff": _at(t["asked_at"]).astimezone(MANILA).date().isoformat(), "question": t["text"],
            "kind": "memory", "grade": "", "answer": [], "planted": [], "parts": parts,
            "sources": [_source(s) for s in reply["sources"]], "code": [],
            "steps": t["steps"], "seconds": round((_at(t["ended_at"]) - _at(t["asked_at"])).total_seconds()),
            "cost": dollars(t["cost"]), "calls": calls,
            "remember": [{"about": r["about"], "said": r["said"]} for r in reply.get("remember", [])],
            "notes": t["diary"]["chat_notes"], "moved": MOVED if part == "recall" else "",
        })  # fmt: skip
    return {
        "where": "the demo account's sheets, all invented",
        "day": _at(first["asked_at"]).astimezone(MANILA).date().isoformat(),
        "note": {
            "about": note["subject"],
            "said": note["said"],
            "kept": _at(note["made_at"]).astimezone(MANILA).strftime("%H:%M"),
        },
        "turns": turns,
    }


# Her 8 AM note, as each of her surfaces shows it


def surfaces(record: dict, run: dict) -> dict:
    """The note of the run's day as her site's page says it (fleur.brief) and as the notification says it
    (fleur.note), from the row her daily run kept: the same words on her site, the iPhone and Chrome."""
    b = brief.Brief.from_row({**record["brief"], "day": date.fromisoformat(record["brief"]["day"])})
    if b.day.isoformat() != run["day"] or b.job_id is None:
        raise ValueError("the note is not of the run's day")
    title, text = fleur.note(b)
    if text != run["note"]["text"]:
        raise ValueError("the note her site kept differs from the one her run's counts make")
    sent = datetime.fromisoformat(record["brief"]["sent_at"]).replace(tzinfo=UTC).astimezone(MANILA)
    return {
        "day": run["day"], "sent": sent.strftime("%H:%M"), "title": title, "text": text,
        "page": [{"text": s.text, **({"quote": s.quote} if s.quote else {})} for s in fleur.brief(b)],
    }  # fmt: skip


# Her daily run, from her trace

LINE = re.compile(r"^(\S+) (\S+) (\S+) (\S+) (\{.*\}) (\[.*\]) (\d+) (\d+) (\d+)$")
WHERE = (("tool_sheets_", "sheets"), ("tool_gmail_", "gmail"), ("tool_pinecone_", "pinecone"),
         ("tool_sprite_fork", "fork"))  # fmt: skip


@dataclass
class Step:
    name: str
    started: datetime
    ended: datetime
    calls: Counter = field(default_factory=Counter)
    refused: Counter = field(default_factory=Counter)
    claude: Counter = field(default_factory=Counter)
    found: Counter = field(default_factory=Counter)  # what its task, review or dream counted


def _manila(at: datetime) -> str:
    return at.astimezone(MANILA).strftime("%H:%M:%S")


def daily_run(trace: str) -> dict:
    """Each step of the run in order, with its calls by service, its forks and what Claude cost, then the run's own
    counts, and the 8 AM note those counts make."""
    steps: list[Step] = []
    summary: dict = {}
    for raw in trace.splitlines():
        m = LINE.match(raw.strip())
        if m is None:
            continue
        at = datetime.fromisoformat(m[1]).astimezone(UTC)
        kind, outcome, counts = m[2], m[4], json.loads(m[5])
        if kind == "wake_up":
            summary = counts
            continue
        if kind == "step":
            steps.append(Step(next(k for k in counts if k.startswith("step_"))[5:], at, at))
            continue
        if not steps:
            steps.append(Step("wake", at, at))
        s = steps[-1]
        s.ended = max(s.ended, at)
        if kind == "model_call":
            s.claude.update({"calls": 1, "tokens_in": int(m[7]), "tokens_out": int(m[8]), "cost": int(m[9])})
        elif kind in ("task", "self_review", "dream"):
            s.found.update({k: v for k, v in counts.items() if isinstance(v, int)})
        elif kind == "tool_call":
            where = next((w for p, w in WHERE if any(k.startswith(p) for k in counts)), None)
            if where is not None:
                (s.refused if outcome == "refused" else s.calls)[where] += 1
    if not summary:
        raise ValueError("the trace has no wake-up line")
    started, ended = steps[0].started, max(s.ended for s in steps)
    calls = sum((s.calls for s in steps), Counter())
    claude = sum((s.claude for s in steps), Counter())
    for name, have, want in (("Sheets", calls["sheets"], summary.get("sheet_calls", 0)),
                             ("Gmail", calls["gmail"], summary.get("mail_calls", 0)),
                             ("Pinecone", calls["pinecone"], summary.get("memory_calls", 0))):  # fmt: skip
        if have != want:
            raise ValueError(f"{have} {name} calls in the trace, {want} in its wake-up line")
    day = started.astimezone(MANILA).date()
    made = brief.Brief(day=day, logged=summary.get("logged", 0), looked_ahead="coming" in summary,
                       coming=summary.get("coming", 0), asks=summary.get("asks", 0))  # fmt: skip
    return {
        "day": day.isoformat(), "started": _manila(started), "ended": _manila(ended),
        "seconds": round((ended - started).total_seconds()),
        "steps": [{"step": s.name, "from": _manila(s.started), "to": _manila(s.ended), "calls": dict(s.calls),
                   "refused": dict(s.refused), "found": dict(s.found), "claude": {k: v for k, v in s.claude.items() if k != "cost"},
                   "cost": dollars(s.claude["cost"]) if s.claude else None} for s in steps],
        "calls": dict(calls), "claude_calls": claude["calls"], "cost": dollars(claude["cost"]),
        "counts": {k: v for k, v in summary.items() if not k.startswith("step_")},
        "note": {"at": "08:00", "title": fleur.note(made)[0], "text": fleur.note(made)[1]},
    }  # fmt: skip


def page(folder: Path) -> dict:
    return {
        "made_by": "python -m practice.fleur.judges, from tests/ (practice/fleur/judges.py)",
        "chat": chat_turns(folder, json.loads(ANSWERS.read_text()), json.loads(GRADED.read_text())),
        "run": (run := daily_run(RUN.read_text())),
        "memory": memory(json.loads(MEMORY.read_text())),
        "note": surfaces(json.loads(NOTE.read_text()), run),
    }


def text(made: dict) -> str:
    return json.dumps(made, indent=1, ensure_ascii=False) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m practice.fleur.judges", description=__doc__)
    parser.add_argument("folder", type=Path, help="set A, as practice.fleur.make writes it")
    parser.add_argument("--out", type=Path, required=True, help="the page's copy, frontend/lib/judges.json")
    args = parser.parse_args(argv)
    made = page(args.folder)
    args.out.write_text(text(made))
    c, r = made["chat"], made["run"]
    print(f"{len(c['shown'])} turns of her chat, {c['right']} right of {c['questions']}; her run of {r['day']}, "
          f"{len(r['steps'])} steps in {r['seconds']} s, ${r['cost']} of Claude, written to {args.out}")  # fmt: skip
    return 0


if __name__ == "__main__":
    sys.exit(main())
