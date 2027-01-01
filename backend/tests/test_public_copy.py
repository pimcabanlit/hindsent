"""Its public copy (services/public_copy.py): its own site read-only, drawn by its own site's code from a record of the
demo account. The copy in the frontend is exactly what the record makes, it holds no form, no link to its own site
and no link to a sheet, a record that holds a link, an email address or a long number is refused, and `record` reads
`owner.db` without changing it."""

import json
import re
import shutil
import sqlite3
import tempfile
import unittest
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

from hindsent.domain import fleur
from hindsent.infrastructure.db.owner.migrate import upgrade_owner
from hindsent.services import public_copy as P

RECORD = Path(__file__).with_name("try_demo_2027-01-01.json")
COPY = Path(__file__).resolve().parents[2] / "frontend" / "public" / "try"


def load() -> dict:
    return json.loads(RECORD.read_text())


class TheCopy(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = Path(tempfile.mkdtemp())
        cls.addClassCleanup(shutil.rmtree, cls.folder)
        cls.rec = load()
        cls.written = P.make(cls.rec, cls.folder)
        cls.page = (cls.folder / "index.html").read_text()

    def test_the_frontends_copy_is_what_the_record_makes(self):
        made = sorted(p.relative_to(self.folder).as_posix() for p in self.written)
        kept = sorted(p.relative_to(COPY).as_posix() for p in COPY.rglob("*") if p.is_file())
        self.assertEqual(kept, made, "run python -m hindsent.services.public_copy make and commit the folder")
        for name in made:
            self.assertEqual((COPY / name).read_bytes(), (self.folder / name).read_bytes(), name)

    def test_it_offers_each_turn_and_its_reply_as_its_chat_showed_it(self):
        for t in P.TURNS:
            self.assertIn(f'data-turn="{t.id}"', self.page)
            self.assertIn(f'<template id="a-{t.id}"', self.page)
        text = {t["id"]: t["text"] for t in self.rec["turns"]}
        for t in self.rec["turns"]:
            self.assertIn(f">{_escaped(text[t['id']])}</button>", self.page)
        # the question it led to waits until the note is played
        self.assertRegex(
            self.page, r'<li hidden><button type="button" class="try" data-turn="ct_a1bef5e0c1cc4996893b"'
        )
        self.assertIn('data-then="ct_a1bef5e0c1cc4996893b"', self.page)

    def test_its_notes_and_runs_are_the_records_named_by_date(self):
        self.assertEqual([n["day"] for n in self.rec["notes"]], ["2026-12-30", "2026-12-31", "2027-01-01"])
        for day in ("Wed, Dec 30, 8:00 AM", "Thu, Dec 31, 8:00 AM", "Fri, Jan 1, 8:00 AM"):
            self.assertIn(day, self.page)
        self.assertNotIn(">Today", self.page)
        self.assertNotIn(">Yesterday", self.page)
        self.assertEqual(len(self.rec["runs"]), 5)
        for r in self.rec["runs"]:
            self.assertIn(f'href="/try/run/{r["job_id"]}/"', self.page)
            self.assertTrue((self.folder / "run" / r["job_id"] / "index.html").is_file())

    def test_nothing_reaches_its_own_site_or_a_sheet(self):
        pages = [p for p in self.written if p.suffix == ".html"]
        self.assertGreater(len(pages), 1)
        for path in pages:
            text = path.read_text()
            with self.subTest(page=path.name):
                self.assertNotIn("<form method", text)
                self.assertNotIn('name="token"', text)
                self.assertIsNone(re.search(r'(href|src|action)="/(?!try/)', text))
                self.assertNotIn("docs.google", text)
                self.assertNotIn(fleur.CHAT_LINK, text)
                self.assertNotIn("/chat/send", text)
        for t in self.rec["turns"]:
            self.assertNotIn("sheets", t["shown"])

    def test_its_words_here_are_fixed_and_say_it_is_a_replay(self):
        for words in (fleur.TRY_REPLAYS, fleur.TRY_JOIN, fleur.TRY_WAIT_KEPT, fleur.TRY_LEAD):
            self.assertIn(_escaped(words), self.page)
        for words in (fleur.TRY_OWN, fleur.TRY_YOURS, fleur.TRY_WAIT_THANKS, fleur.TRY_WAIT_BAD):
            self.assertIn(_escaped(words), self.page)  # as data for its script

    def test_a_record_with_a_link_an_address_or_a_long_number_is_refused(self):
        for planted in ("see https://example.com", "andi@example.com", "4111 1111 1111 1111",
                        "1UpBcdxMGbPf7Bn6CrigWOUYTLx4JdwrDjW-vDhSUx3U"):  # fmt: skip
            rec = load()
            rec["turns"][0]["text"] = planted
            with self.subTest(planted=planted), self.assertRaises(P.NotARecord):
                P.check(rec)
        rec = load()
        rec["turns"].pop()
        with self.assertRaises(P.NotARecord):
            P.check(rec)
        P.check(load())  # a hash, lowercase, is not a sheet's ID

    def test_a_card_never_keeps_a_form(self):
        with self.assertRaises(P.NotARecord):
            P._inert('<form method="get" action="/x"><button>x</button></form><form method="post">', {})


class Recording(unittest.TestCase):
    """`record` on an owner.db made by the real migrations, with the record's own rows put back in it."""

    def setUp(self):
        self.folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.folder)
        self.db = self.folder / "owner" / "owner.db"
        upgrade_owner(self.db)
        rec = load()
        with closing(sqlite3.connect(self.db)) as db, db:
            for n in rec["notes"]:
                row = {k: n[k] for k in P.BRIEF} | {
                    "items": json.dumps(n["items"]),
                    "pushed": 1,
                    "push_failed": 0,
                }
                row["made_at"], row["sent_at"] = _sql(row["made_at"]), _sql(row["sent_at"])
                db.execute(f"INSERT INTO briefs ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})",
                           tuple(row.values()))  # fmt: skip
            for r in rec["runs"]:
                for line in r["lines"]:
                    row = line | {"at": _sql(line["at"]), "counts": json.dumps(line["counts"], separators=(",", ":")),
                                  "ids": json.dumps(line["ids"], separators=(",", ":"))}  # fmt: skip
                    db.execute(f"INSERT INTO diary ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})",
                               tuple(row.values()))  # fmt: skip
            for t in rec["turns"]:
                shown = t["shown"] | {
                    "sheets": {"budget": {"id": "1UpBcdxMGbPf7Bn6CrigWOUYTLx4JdwrDjW-vDhSUx3U"}}
                }
                db.execute(
                    "INSERT INTO chat_turns (id, asked_at, text, state, started_at, ended_at, reply, why, tries,"
                    " steps, cost) VALUES (?, ?, ?, 'answered', ?, ?, ?, NULL, 0, ?, 0)",
                    (t["id"], _sql(t["asked_at"]), t["text"], _sql(t["asked_at"]), _sql(t["ended_at"]),
                     json.dumps(shown), len(t["steps"])),
                )  # fmt: skip
                for n, (tool, file, tab) in enumerate(t["steps"], 1):
                    db.execute("INSERT INTO chat_steps (turn_id, n, tool, file, tab, at) VALUES (?, ?, ?, ?, ?, ?)",
                               (t["id"], n, tool, file, tab, _sql(t["asked_at"])))  # fmt: skip
                if t["edit"]:
                    db.execute(
                        "INSERT INTO sheet_edits (id, made_at, turn_id, body, fingerprint, cells, state, outcome,"
                        " decided_at, approved_at, used_at) VALUES (?, ?, ?, ?, ?, 5, 'applied', 'applied', ?, ?, ?)",
                        (t["edit"]["card_id"], _sql(t["asked_at"]), t["id"], json.dumps(t["edit"]), "a" * 64,
                         _sql(t["ended_at"]), _sql(t["ended_at"]), _sql(t["ended_at"])),
                    )  # fmt: skip
        self.rec = rec

    def test_it_reads_what_the_copy_shows_and_leaves_the_sheets_out(self):
        before = self.db.read_bytes()
        got = P.record(self.db, datetime(2027, 1, 1, 1, 24, tzinfo=UTC))
        self.assertEqual(self.db.read_bytes(), before)
        self.assertEqual([n["day"] for n in got["notes"]], [n["day"] for n in self.rec["notes"]])
        self.assertEqual([r["job_id"] for r in got["runs"]], [r["job_id"] for r in self.rec["runs"]])
        self.assertEqual([t["shown"] for t in got["turns"]], [t["shown"] for t in self.rec["turns"]])
        self.assertEqual([t["steps"] for t in got["turns"]], [t["steps"] for t in self.rec["turns"]])
        self.assertNotIn("1UpBcdxMGbPf7Bn6CrigWOUYTLx4JdwrDjW", json.dumps(got))

    def test_a_turn_not_answered_is_refused(self):
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute("UPDATE chat_turns SET state = 'failed', reply = NULL, why = 'other' WHERE id = ?",
                       (P.TURNS[0].id,))  # fmt: skip
        with self.assertRaises(P.NotARecord):
            P.record(self.db, datetime.now(UTC))


def _sql(text: str | None) -> str | None:
    return (
        None
        if text is None
        else datetime.fromisoformat(text).astimezone(UTC).strftime("%Y-%m-%d %H:%M:%S.%f")
    )


def _escaped(text: str) -> str:
    import html

    return html.escape(text)


if __name__ == "__main__":
    unittest.main()
