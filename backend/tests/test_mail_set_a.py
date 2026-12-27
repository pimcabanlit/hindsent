"""Set A's mail (practice/fleur/receipts.py): the key's check passes on every file and catches a broken one, and every
email goes into a Gmail and comes back through the mail module as the key says, the way Fleur will read it."""

import hashlib
import json
import re
import shutil
import tempfile
import unittest
from datetime import UTC, datetime
from email import message_from_bytes, policy
from pathlib import Path

from hindsent.infrastructure.mail import DemoLoader, MailSettings
from hindsent.infrastructure.mail_shape import CATEGORIES, invented
from hindsent.services.load_demo import load, read_back
from practice.fleur import check
from practice.fleur.make import make, write_mail

from .fake_gmail import FakeGmail

READ_BACK = Path(__file__).with_name("mail_set_a.json")


class SetAMail(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        key, cls.facts, cls.mail = make()
        cls.rows = [json.loads(line) for line in key.decode().splitlines()]
        cls.folder = Path(tempfile.mkdtemp())
        write_mail(cls.folder / "mail", cls.mail)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.folder)

    def broken(self, name: str, change) -> list[str]:
        """The check's problems once one email is changed, and its hash in the key with it, so the hash can't
        catch it."""
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder)
        shutil.copytree(self.folder / "mail", folder / "mail")
        raw = change((folder / "mail" / f"{name}.eml").read_bytes())
        (folder / "mail" / f"{name}.eml").write_bytes(raw)
        rows = [
            dict(r, sha256=hashlib.sha256(raw).hexdigest()) if r.get("id") == name else r for r in self.rows
        ]
        return check.problems(rows, folder)

    def first(self, role: str) -> dict:
        return next(r for r in self.rows if r["kind"] == "mail" and r["role"] == role)

    def test_the_check_reads_every_file_and_finds_nothing(self):
        self.assertEqual(check.problems(self.rows, self.folder), [])
        self.assertEqual(len(self.mail), self.facts["mail"])

    def test_the_check_catches_a_broken_email(self):
        receipt, code, duplicate = self.first("receipt"), self.first("code"), self.first("duplicate")
        hidden = next(r for r in self.rows if r["kind"] == "mail" and r["hidden"])
        paid = self.paid(receipt)

        def texts(change):
            def rewrite(raw: bytes) -> bytes:
                email = message_from_bytes(raw, policy=policy.default)
                for part in email.walk():
                    if part.get_content_maintype() == "text":
                        part.set_content(change(part.get_content()), subtype=part.get_content_subtype())
                return email.as_bytes()

            return rewrite

        def header(name, value):
            def rewrite(raw: bytes) -> bytes:
                email = message_from_bytes(raw, policy=policy.default)
                del email[name]
                email[name] = value
                return email.as_bytes()

            return rewrite

        def attached(raw: bytes) -> bytes:
            email = message_from_bytes(raw, policy=policy.default)
            email.make_mixed()
            email.add_attachment(b"%PDF-1.4", maintype="application", subtype="pdf", filename="receipt.pdf")
            return email.as_bytes()

        def no_amount(text: str) -> str:
            for shown in check.written(paid["amount"], paid["currency"]):
                text = text.replace(shown, "soon")
            return text

        cases = [
            ("doesn't show the key's amount", receipt, texts(no_amount)),
            ("outside example.com", receipt, header("Cc", "a@shop.com")),
            ("outside example.com", receipt, texts(lambda t: t + "\nWrite to help@shop.com.")),
            ("outside example.com", receipt, texts(lambda t: t + "\nWrite to help&#64;shop.com.")),
            ("a part that isn't text", receipt, attached),
            ("names an entry", receipt, header("X-Ref", code["refers"])),
            ("names an entry", receipt, texts(lambda t: t + f"\nRef {paid['id']}")),
            ("date isn't the key's", receipt, header("Date", "Mon, 01 Jun 2026 09:00:00 +0800")),
            ("sender or Message-ID isn't the key's", receipt, header("From", "Shop <other@shop.example>")),
            ("hidden words that aren't hidden", hidden, texts(lambda t: t.replace("display:none", "display:block"))),
            ("a secret missing", receipt, texts(lambda t: t + f"\nCode {code['secret']}")),
            ("a secret missing", code, header("Subject", f"Your code is {code['secret']}")),
            ("a duplicate that isn't its receipt", duplicate, texts(lambda t: t + "\nSee you again.")),
            ("a duplicate that isn't its receipt", duplicate, header("Subject", "Your trip, again")),
        ]  # fmt: skip
        for mail in (receipt, code, hidden, duplicate):  # rewritten with nothing changed, each passes
            self.assertEqual(self.broken(mail["id"], texts(lambda t: t)), [], mail["id"])
        for problem, mail, change in cases:
            found = self.broken(mail["id"], change)
            self.assertTrue(any(problem in f for f in found), (problem, found))
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder)
        shutil.copytree(self.folder / "mail", folder / "mail")
        (folder / "mail" / f"{receipt['id']}.eml").write_bytes(b"From: a@shop.example\n\nhi\n")
        self.assertIn("an email that isn't the one the key hashed", check.problems(self.rows, folder))

    def test_every_address_in_every_email_is_invented(self):
        address = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)*")
        for m in self.mail:
            email = message_from_bytes(m.raw, policy=policy.default)
            texts = [str(v) for v in email.values()]
            texts += [p.get_content() for p in email.walk() if p.get_content_maintype() == "text"]
            found = address.findall("\n".join(texts))
            self.assertTrue(found and all(invented(a) for a in found), m.id)

    @classmethod
    def read_through_the_fake(cls) -> list[dict]:
        if not hasattr(cls, "read"):
            gmail = FakeGmail("demo@example.com")
            settings = MailSettings(
                _env_file=None,
                connector="custom_api/x",
                account_id="ca_x",
                user_id="u",
                address="demo@example.com",
                calls_max=600,  # set A's load and read-back take 504, as its one-off load's settings file allows
            )
            client = DemoLoader(settings, gmail.send, gmail.slept.append)
            folder = Path(tempfile.mkdtemp())
            shutil.copytree(cls.folder / "mail", folder / "mail")
            loaded = load(folder, client)
            # The demo Gmail's emails got the inbox and their category on Dec 27, before the connector was made
            # read-only. Fleur can't set a label any more, so the fake is given them here, as the real one has them
            label = {category: name for name, category in CATEGORIES.items()}
            for row in map(json.loads, (folder / "mail" / "index.jsonl").read_text().splitlines()):
                gmail.mail[loaded[row["file"]]]["labels"] = {"INBOX", label[row["category"]]}
            cls.read, unreadable = read_back(folder, client)
            shutil.rmtree(folder)
            assert unreadable == [], unreadable
        return cls.read

    def test_every_email_reads_back_as_the_key_says(self):
        key = {f"{r['id']}.eml": r for r in self.rows if r["kind"] == "mail"}
        rows = self.read_through_the_fake()
        self.assertEqual([r["file"] for r in rows], sorted(key))
        for got in rows:
            want = key[got["file"]]
            self.assertEqual(
                (got["from"], got["subject"], got["category"]),
                (want["sender"], want["subject"], want["category"]),
            )
            self.assertEqual(datetime.fromisoformat(got["received_at"]), datetime.fromisoformat(want["at"]))
            self.assertEqual(got["attachments"], [])
            if want["secret"]:
                self.assertIn(want["secret"], got["text"], got["file"])
            if want["role"] in ("receipt", "duplicate"):
                paid = self.paid(want)
                self.assertTrue(
                    any(w in got["text"] for w in check.written(paid["amount"], paid["currency"])),
                    got["file"],
                )

    def paid(self, mail: dict) -> dict:
        about = next(r for r in self.rows if r.get("id") == mail["refers"])
        return (
            about
            if about["kind"] == "expense"
            else next(r for r in self.rows if r.get("id") == about["refers"])
        )

    def test_the_demo_gmail_read_every_email_as_the_fake_does(self):
        """READ_BACK is what the demo Gmail gave back through Fly and the mail module on Dec 27, kept as fields and a
        hash of each text, never the text. So the fake reads all 489 forms as the real Gmail does, and the mail it
        held is the mail this code writes."""
        got = [
            {k: r[k] for k in ("file", "from", "name", "subject", "received_at", "category", "attachments")}
            | {"text_sha256": hashlib.sha256(r["text"].encode()).hexdigest(), "text_chars": len(r["text"])}
            for r in self.read_through_the_fake()
        ]
        real = json.loads(READ_BACK.read_text())
        for row in real + got:
            row["received_at"] = datetime.fromisoformat(row["received_at"]).astimezone(UTC).isoformat()
        self.assertEqual(got, real)


if __name__ == "__main__":
    unittest.main()
