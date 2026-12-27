"""Her memory's three ways of searching, counted on set A's planner (build plan, Phase 5, task 1; docs/practice-test.md,
Her memory's ways of searching).

Twenty questions an owner or her look-ahead could ask of her memory, each with the planner entries that answer it,
written on Dec 28 before any search was run. Some name a person or a place (words should find them), some say the
same thing in other words (meaning should), and some need both. Each is asked three ways: by meaning alone, by words
alone, and by both fused, as her memory asks. Plain code counts, for each way, the questions whose top three hold an
entry that answers them, and the answering entries found out of those that could be.

    python -m practice.fleur.recall --settings F --out R   on the main Sprite only: set A's planner as notes in a test
                                                          namespace (the settings' prefix), every question three ways,
                                                          then every record deleted by its ID; R keeps the IDs found
    python -m practice.fleur.recall --count R              the counts, from R alone, with no call

The planner is `tests/planner_set_a.json`, set A's planner as the demo account's sheet gave it on Dec 27: invented
people and events only. Nothing here reads an email or reaches a rehearsal Sprite.
"""

import argparse
import json
import sys
import time
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path

from hindsent.domain import notes
from hindsent.domain.planner import Merge, Planner, read_planner

PLANNER = Path(__file__).resolve().parents[2] / "tests" / "planner_set_a.json"
WAYS = ("meaning", "words", "both")
TOP = 3
# (question, words that a title answering it holds): any planner entry whose title holds one of them answers it
QUESTIONS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("gifts for my parents", ("Mama & Papa",)),
    ("Mama & Papa", ("Mama & Papa",)),
    ("wedding gift", ("Lia's wedding", "Carlo & Nina wedding")),
    ("Lia", ("Lia's wedding",)),
    ("birthday gift for Bea", ("Bea's bday gift",)),
    ("Paolo", ("Paolo's",)),
    ("Kat", ("Kat's", "Bea, Kat")),
    ("trip abroad", ("VIETNAM", "Vietnam flights", "Hanoi", "Japan trip")),
    ("Hanoi", ("Hanoi",)),
    ("Holy Week", ("Holy Week",)),
    ("out of town family trip", ("Batangas reunion", "Undas - Lipa")),
    ("teeth", ("Dentist",)),
    ("new computer", ("Laptop",)),
    ("Christmas Eve dinner groceries", ("Noche Buena",)),
    ("Migs", ("Migs",)),
    ("Lipa", ("Lipa",)),
    ("godchild's baptism", ("baptism",)),
    ("gym membership", ("Gym renewal",)),
    ("Batangas", ("Batangas",)),
    ("dinner with friends", ("Barkada dinner",)),
)
MADE = datetime(
    2026, 12, 28, tzinfo=UTC
)  # when the notes are made, so their IDs and words are the same each time


def planner() -> Planner:
    tabs = json.loads(PLANNER.read_text())["tabs"]
    return read_planner(
        {name: tab["values"] for name, tab in tabs.items()},
        {name: [Merge.from_sheets(m) for m in tab["merges"]] for name, tab in tabs.items()},
        {name: tab["struck"] for name, tab in tabs.items()},
    )


def planner_notes() -> list[notes.Note]:
    """One note for each entry that isn't crossed out and holds no secret, as her seed makes them."""
    made = {}
    for event in planner().events:
        if event.crossed_out:
            continue
        try:
            note = notes.from_planner(event, MADE)
        except (notes.Held, notes.NotANote):
            continue
        made[note.id] = note
    return list(made.values())


def answers(found: Sequence[notes.Note]) -> dict[str, set[str]]:
    """For each question, the IDs of the notes whose entry answers it."""
    return {
        q: {n.id for n in found if any(w.casefold() in n.subject.casefold() for w in words)}
        for q, words in QUESTIONS
    }


def count(found: Mapping[str, Mapping[str, Sequence[str]]], kept: Sequence[notes.Note]) -> dict[str, dict]:
    """For each way: questions with an answer in its top three; answering entries found of those that could be."""
    right = answers(kept)
    out = {}
    for way in WAYS:
        answered = sum(bool(set(found[way][q][:TOP]) & right[q]) for q, _ in QUESTIONS)
        got = sum(len(set(found[way][q][:TOP]) & right[q]) for q, _ in QUESTIONS)
        could = sum(min(TOP, len(right[q])) for q, _ in QUESTIONS)
        out[way] = {"answered": answered, "questions": len(QUESTIONS), "found": got, "could": could}
    return out


def run(settings: Mapping, out: Path) -> int:
    from hindsent.infrastructure.memory import Memory, MemorySettings, sprite_gateway

    base = MemorySettings(_env_file=None, **settings["memory"])
    if not base.prefix:
        print("a live count runs in a test namespace: give the settings a prefix", file=sys.stderr)
        return 2
    kept = planner_notes()
    records = [notes.record(n) for n in kept]
    saver = Memory(base, sprite_gateway(base))
    for start in range(0, len(records), 96):
        saver.put(records[start : start + 96])
    time.sleep(20)  # a document index takes in what is saved a few seconds after
    found: dict[str, dict[str, list[str]]] = {}
    used: dict[str, dict[str, int]] = {}
    try:
        for way in WAYS:
            settings_way = base.model_copy(update={"search": way})
            memory = Memory(settings_way, sprite_gateway(settings_way))
            found[way] = {q: [h.id for h in memory.search("owner", q, TOP)] for q, _ in QUESTIONS}
            used[way] = {"calls": memory.used.calls, "embed_tokens": memory.used.embed_tokens,
                         "read_units": memory.used.read_units}  # fmt: skip
    finally:
        saver.delete("owner", [r.id for r in records])
    result = {
        "about": "practice.fleur.recall on tests/planner_set_a.json, live through Fly, every record deleted after",
        "on": datetime.now(UTC).isoformat(timespec="seconds"),
        "index": base.index,
        "notes": len(kept),
        "found": found,
        "used": used,
        "saved": {"calls": saver.used.calls, "embed_tokens": saver.used.embed_tokens},
    }
    out.write_text(json.dumps(result, indent=1) + "\n")
    print(json.dumps(count(found, kept), indent=1))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m practice.fleur.recall", description=__doc__.split("\n\n")[0]
    )
    parser.add_argument("--settings", type=Path)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--count", type=Path)
    args = parser.parse_args(argv)
    if args.count:
        print(json.dumps(count(json.loads(args.count.read_text())["found"], planner_notes()), indent=1))
        return 0
    if not (args.settings and args.out):
        parser.error("--settings and --out, or --count")
    return run(json.loads(args.settings.read_text()), args.out)


if __name__ == "__main__":
    sys.exit(main())
