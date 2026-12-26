"""The public site's API on the real practice mailbox A, and the database under it."""

import json
import shutil
import tempfile
import traceback
import unittest
from datetime import datetime
from pathlib import Path

from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from fastapi.testclient import TestClient
from sqlalchemy.exc import IntegrityError, OperationalError, StatementError

from hindsent.core.settings import Settings
from hindsent.domain.mailbox import Message
from hindsent.infrastructure.db.engine import open_db
from hindsent.infrastructure.db.migrate import upgrade_practice
from hindsent.infrastructure.db.practice.repository import PracticeMail
from hindsent.infrastructure.db.practice.tables import Base
from hindsent.services.load_practice import load
from hindsent.services.public import app
from practice.make import make


class Public(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = Path(tempfile.mkdtemp())
        cls.addClassCleanup(shutil.rmtree, cls.folder)
        mail, cls.answers, cls.facts = make()
        (cls.folder / "mailbox.jsonl").write_bytes(mail)
        cls.lines = [json.loads(line) for line in mail.splitlines()]
        cls.settings = Settings(data_dir=cls.folder)
        load(cls.folder, cls.settings.practice_db)
        cls.site = TestClient(app(cls.settings))

    def open(self):
        engine = open_db(self.settings.practice_db)
        self.addCleanup(engine.dispose)
        return engine

    def get(self, path, **params):
        answer = self.site.get("/api/v1/practice/messages" + path, params=params)
        return answer.status_code, answer.json()

    def test_newest_first_and_all_of_it(self):
        received = [m for m in self.lines if m["direction"] == "received"]
        seen, offset = [], 0
        while True:
            status, page = self.get("", limit=100, offset=offset)
            self.assertEqual((status, page["total"]), (200, len(received)))
            if not page["messages"]:
                break
            seen += page["messages"]
            offset += len(page["messages"])
        self.assertEqual({m["id"] for m in seen}, {m["id"] for m in received})
        self.assertEqual(len(seen), len(received))
        times = [datetime.fromisoformat(m["received_at"]) for m in seen]
        self.assertEqual(times, sorted(times, reverse=True))
        sent_at = {m["id"]: datetime.fromisoformat(m["received_at"]) for m in received}
        self.assertTrue(all(sent_at[m["id"]] == t for m, t in zip(seen, times, strict=True)))
        self.assertEqual(page["sha256"], self.facts["sha256"]["mailbox"])

    def test_one_category(self):
        for category in ("primary", "promotions", "social", "updates"):
            status, page = self.get("", category=category, limit=5)
            self.assertEqual(status, 200)
            self.assertEqual(page["total"], sum(m["category"] == category for m in self.lines))
            self.assertEqual({m["category"] for m in page["messages"]}, {category})

    def test_one_message(self):
        line = next(m for m in self.lines if m["attachments"])
        status, message = self.get("/" + line["id"])
        self.assertEqual(status, 200)
        self.assertEqual((message["text"], message["attachments"]), (line["text"], line["attachments"]))
        self.assertEqual(self.get("/m_nothing")[0], 404)

    def test_limits_and_wrong_input(self):
        self.assertEqual(len(self.get("", limit=100_000)[1]["messages"]), self.settings.page_size_max)
        for wrong in ({"limit": 0}, {"offset": -1}, {"category": "x' OR 1=1"}):
            self.assertEqual(self.get("", **wrong)[0], 422, wrong)

    def test_nothing_can_be_changed(self):
        for method in ("POST", "PUT", "PATCH", "DELETE"):
            self.assertEqual(self.site.request(method, "/api/v1/practice/messages").status_code, 405)
        with self.assertRaises(OperationalError), self.site.app.state.practice_mail.engine.begin() as db:
            db.exec_driver_sql("DELETE FROM messages")

    def test_no_answers_in_the_database(self):
        data = self.settings.practice_db.read_bytes()
        needs = {json.loads(row)["need_id"] for row in self.answers.splitlines()} - {""}
        self.assertTrue(needs)
        self.assertFalse([n for n in needs if n.encode() in data])
        for word in (b"proved_by", b"decoy", b"need_id"):
            self.assertNotIn(word, data)

    def test_loading_twice_and_a_refused_load(self):
        again = load(self.folder, self.settings.practice_db)
        self.assertEqual(again.messages, len(self.lines))
        bad = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, bad)
        (bad / "mailbox.jsonl").write_text(json.dumps({**self.lines[0], "answer": "needed"}) + "\n")
        with self.assertRaisesRegex(ValueError, "line 1 .* answer"):
            load(bad, self.settings.practice_db)
        self.assertEqual(
            self.get("", limit=1)[1]["total"], sum(m["direction"] == "received" for m in self.lines)
        )

    def test_nothing_loaded_yet(self):
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder)
        settings = Settings(data_dir=folder)
        site = TestClient(app(settings))
        for path in ("", "/m_nothing"):  # no file at all
            self.assertEqual(site.get("/api/v1/practice/messages" + path).status_code, 503)
        upgrade_practice(settings.practice_db)  # a file with empty tables
        self.assertEqual(site.get("/api/v1/practice/messages").status_code, 503)
        load(self.folder, settings.practice_db)  # and no restart is needed
        self.assertEqual(site.get("/api/v1/practice/messages").status_code, 200)

    def test_errors_never_repeat_the_mail(self):
        bad = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, bad)
        line = self.lines[0]
        for text in (
            json.dumps(line) + "\n" + json.dumps(line),
            json.dumps({**line, "subject": [line["subject"]]}),
        ):
            (bad / "mailbox.jsonl").write_text(text)
            with self.assertRaises((IntegrityError, ValueError)) as caught:
                load(bad, bad / "practice.db")
            said = "".join(traceback.format_exception(caught.exception))
            for private in (
                line["subject"],
                line["text"][:30],
                line["from"]["address"],
                line["from"]["name"],
            ):
                self.assertNotIn(private, said)

    def test_migrations_match_the_tables(self):
        with self.open().connect() as db:
            self.assertEqual(compare_metadata(MigrationContext.configure(db), Base.metadata), [])

    def test_a_time_needs_a_zone(self):
        message = Message.model_validate(self.lines[0])
        message = message.model_copy(update={"received_at": message.received_at.replace(tzinfo=None)})
        mail = PracticeMail(self.open())
        mailbox = mail.mailbox("a").model_copy(update={"id": "b"})
        with self.assertRaises(StatementError):
            mail.replace(mailbox, [message])
        self.assertIsNone(mail.mailbox("b"))


if __name__ == "__main__":
    unittest.main()
