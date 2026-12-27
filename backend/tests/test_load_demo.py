"""The loader for the demo Gmail (hindsent/services/load_demo.py), against the fake Gmail."""

import hashlib
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from hindsent.infrastructure import mail
from hindsent.infrastructure.mail import DemoLoader, MailSettings
from hindsent.services.load_demo import PENDING, NeedsALook, load, read_back

from .fake_gmail import FLY_REFUSES, FakeGmail
from .test_mail import START, email

FILES = [("m0001.eml", "primary"), ("m0002.eml", "updates"), ("m0003.eml", "updates")]


class Loading(unittest.TestCase):
    def setUp(self):
        self.gmail = FakeGmail()
        self.folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.folder)
        (self.folder / "mail").mkdir()
        index = []
        for n, (name, category) in enumerate(FILES):
            raw = email(n).as_bytes()
            (self.folder / "mail" / name).write_bytes(raw)
            index.append({"file": name, "category": category, "sha256": hashlib.sha256(raw).hexdigest()})
        (self.folder / "mail" / "index.jsonl").write_text("".join(json.dumps(r) + "\n" for r in index))

    def client(self):
        settings = MailSettings(
            _env_file=None,
            connector="custom_api/x",
            account_id="ca_x",
            user_id="u",
            address="demo@example.com",
        )
        return DemoLoader(settings, self.gmail.send, self.gmail.slept.append)

    def inserts(self):
        return self.gmail.actions().count("GMAIL_INSERT_MESSAGE")

    def test_each_email_goes_in_once_with_its_category(self):
        loaded = load(self.folder, self.client())
        self.assertEqual(sorted(loaded), [name for name, _ in FILES])
        self.assertEqual(json.loads((self.folder / "loaded.json").read_text()), loaded)
        labels = {name: self.gmail.mail[number]["labels"] for name, number in loaded.items()}
        self.assertEqual(labels["m0001.eml"], {"INBOX", "CATEGORY_PERSONAL"})
        self.assertEqual(labels["m0003.eml"], {"INBOX", "CATEGORY_UPDATES"})
        self.assertEqual(load(self.folder, self.client()), loaded)
        self.assertEqual(self.inserts(), 3)

    def test_a_stopped_run_carries_on_without_adding_any_twice(self):
        self.gmail.next = [None, None, FLY_REFUSES]
        with self.assertRaises(mail.Refused):
            load(self.folder, self.client())
        self.assertEqual(len(self.gmail.mail), 1)
        loaded = load(self.folder, self.client())
        self.assertEqual(len(self.gmail.mail), 3)
        self.assertEqual(sorted(loaded.values()), sorted(self.gmail.mail))

    def test_an_insert_that_may_have_worked_stops_every_later_run(self):
        self.gmail.next = [None, None, TimeoutError()]
        with self.assertRaises(mail.Unavailable):
            load(self.folder, self.client())
        self.assertEqual(json.loads((self.folder / "loaded.json").read_text())["m0002.eml"], PENDING)
        with self.assertRaisesRegex(NeedsALook, "m0002.eml"):
            load(self.folder, self.client())
        self.assertEqual(self.inserts(), 2)

    def test_an_email_that_isnt_the_one_hashed_never_goes_in(self):
        (self.folder / "mail" / "m0002.eml").write_bytes(email(7).as_bytes())
        with self.assertRaisesRegex(ValueError, "m0002.eml"):
            load(self.folder, self.client())
        self.assertEqual(self.inserts(), 1)

    def test_reading_back_keeps_only_what_went_in(self):
        self.gmail.add(email(9).as_bytes(), "INBOX")  # mail that was there before
        loaded = load(self.folder, self.client())
        rows, unreadable = read_back(self.folder, self.client())
        self.assertEqual(([r["file"] for r in rows], unreadable), ([name for name, _ in FILES], []))
        first = rows[0]
        self.assertEqual(first["id"], loaded["m0001.eml"])
        self.assertEqual((first["from"], first["category"]), ("hello@kalapati.example", "primary"))
        self.assertEqual(first["received_at"], START.isoformat())
        self.assertEqual(first["text"], "Hello po.")


if __name__ == "__main__":
    unittest.main()
