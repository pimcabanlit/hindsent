"""The mail module, against answers shaped like the real ones. No network and no account."""

import inspect
import json
import socket
import unittest
from datetime import UTC, datetime, timedelta
from email.message import EmailMessage

from hindsent.domain.mailbox import Attachment, Message, Person
from hindsent.infrastructure import mail
from hindsent.infrastructure.mail import DemoLoader, MailApplier, MailReader, MailSettings

from .fake_gmail import FLY_REFUSES, TOO_FAST, FakeGmail, failed, ok

START = datetime(2026, 3, 1, 9, tzinfo=UTC)
GONE = "00000000deadbeef"


def email(number=0, text="Hello po.\n", html=None, **headers):
    m = EmailMessage()
    m["From"] = headers.pop("From", '"Shop, Kalapati" <hello@kalapati.example>')
    m["To"] = 'Mika Reyes <mika.reyes@example.com>, "Reyes, Ana" <ana@example.com>'
    m["Date"] = START + timedelta(hours=number)
    m["Subject"] = headers.pop("Subject", f"Secret subject {number} ₱")
    m["Message-ID"] = headers.pop("Message_ID", f"<{number}@kalapati.example>")
    for name, value in headers.items():
        m[name.replace("_", "-")] = value
    if text is not None:
        m.set_content(text)
        if html:
            m.add_alternative(html, subtype="html")
    else:
        m.set_content(html, subtype="html")
    return m


class Case(unittest.TestCase):
    def setUp(self):
        self.gmail = FakeGmail()

    def client(self, kind=MailReader, **limits):
        settings = MailSettings(
            _env_file=None, connector="custom_api/x", account_id="ca_x", user_id="u", address="Demo@example.com", **limits
        )  # fmt: skip
        return kind(settings, self.gmail.send, self.gmail.slept.append)

    def fill(self, count, *labels):
        return [self.gmail.add(email(n).as_bytes(), *(labels or ("INBOX",))) for n in range(count)]


class Reading(Case):
    def test_every_page_arrives_oldest_first(self):
        ids = self.fill(25)
        self.gmail.add(email(90).as_bytes(), "TRASH")
        self.gmail.add(email(91).as_bytes(), "DRAFT")
        got = self.client(ids_per_page=10, messages_per_page=4).copy()
        self.assertEqual([m.message.id for m in got], ids)

    def test_an_empty_mailbox(self):
        self.assertEqual(self.client().copy(), [])

    def test_since_a_time(self):
        ids = self.fill(5)
        got = self.client().copy(since=START + timedelta(hours=2, minutes=30))
        self.assertEqual([m.message.id for m in got], ids[3:])
        with self.assertRaises(ValueError):
            self.client().copy(since=datetime(2026, 1, 1))  # noqa: DTZ001

    def test_the_shape(self):
        first = self.gmail.add(email(0).as_bytes(), "INBOX", "CATEGORY_PROMOTIONS", "Label_1")
        m = email(
            1, In_Reply_To="<0@kalapati.example>", List_Unsubscribe="<https://x.example>", Precedence="bulk"
        )
        m.add_attachment(b"x", maintype="application", subtype="pdf", filename="resibo.pdf")
        m.add_attachment("not the message", filename="notes.txt")
        self.gmail.add(m.as_bytes(), "SENT")
        one, two = self.client().copy()
        self.assertEqual(one.labels, {"INBOX", "CATEGORY_PROMOTIONS", "Label_1"})
        self.assertEqual((one.message.category, one.message.direction), ("promotions", "received"))
        self.assertEqual(one.message.sender, Person(name="Shop, Kalapati", address="hello@kalapati.example"))
        self.assertEqual([p.address for p in one.message.to], ["mika.reyes@example.com", "ana@example.com"])
        self.assertEqual((one.message.subject, one.message.text), ("Secret subject 0 ₱", "Hello po."))
        self.assertEqual(one.message.received_at, START)
        self.assertEqual((two.message.direction, two.message.in_reply_to), ("sent", first))
        self.assertEqual(two.message.text, "Hello po.")
        self.assertEqual(
            two.message.headers, {"list_unsubscribe": "<https://x.example>", "precedence": "bulk"}
        )
        self.assertEqual(
            two.message.attachments,
            (
                Attachment(name="resibo.pdf", type="application/pdf"),
                Attachment(name="notes.txt", type="text/plain"),
            ),
        )

    def test_two_messages_with_one_name_are_not_a_reply_link(self):
        for n in (0, 1):
            self.gmail.add(email(n, Message_ID="<same@kalapati.example>").as_bytes(), "INBOX")
        self.gmail.add(email(2, In_Reply_To="<same@kalapati.example>").as_bytes(), "SENT")
        self.assertEqual(self.client().copy()[2].message.in_reply_to, "")

    def test_an_answer_joins_its_thread(self):
        self.fill(2)
        for n, answers in ((2, 0), (3, 2), (4, 5), (5, 4)):  # the last two claim to answer each other
            self.gmail.add(email(n, In_Reply_To=f"<{answers}@kalapati.example>").as_bytes(), "SENT")
        threads = [m.message.thread_id for m in self.client().copy()]
        self.assertEqual(threads[0], threads[2])
        self.assertEqual(threads[0], threads[3])
        self.assertEqual(threads[4], threads[5])
        self.assertEqual(len(set(threads)), 3)

    def test_a_web_page_becomes_its_words(self):
        html = """<html><head><title>T</title><style>p{color:red}</style><body><p>Hello &amp; <b>wel</b>come
        to&nbsp;us</p><script>x()</script><table><tr><td>Ref</td><td>KQZPWM</td></tr></table></html>"""
        self.gmail.add(email(0, text=None, html=html).as_bytes(), "INBOX")
        self.gmail.add(email(1, text="Plain wins", html=html).as_bytes(), "INBOX")
        page, plain = self.client().copy()
        self.assertEqual(page.message.text, "Hello & welcome to us\nRef KQZPWM")
        self.assertEqual(plain.message.text, "Plain wins")

    def test_old_alphabets_and_odd_senders(self):
        m = email(0)
        m.set_content("Señor", charset="iso-8859-1")
        self.gmail.add(m.as_bytes(), "INBOX")
        self.assertEqual(self.client().copy()[0].message.text, "Señor")
        self.assertEqual(mail._people("Shop, a (b <x@shop.example>")[-1].address, "x@shop.example")
        self.assertEqual(mail._people(""), [])


class Partial(Case):
    def test_a_message_left_out_of_a_page_is_fetched(self):
        ids = self.fill(6)
        self.gmail.unloadable = {ids[2]}
        self.assertEqual([m.message.id for m in self.client(messages_per_page=2).copy()], ids)

    def test_one_that_cannot_be_read_stops_the_copy(self):
        ids = self.fill(6)
        client = self.client()
        real = self.gmail.GMAIL_FETCH_EMAILS

        def vanishes(a):
            answer = real(a)
            self.gmail.mail.pop(ids[2], None)
            return answer

        self.gmail.GMAIL_FETCH_EMAILS = vanishes
        with self.assertRaisesRegex(mail.PartialCopy, "1 of 6"):
            client.copy()

    def test_too_many_left_out_stops_the_copy(self):
        self.gmail.unloadable = set(self.fill(6))
        with self.assertRaisesRegex(mail.PartialCopy, "6 of 6"):
            self.client(singles_max=5).copy()

    def test_a_page_that_never_comes_stops_the_copy(self):
        self.fill(6)
        client = self.client(messages_per_page=2)
        self.gmail.next = [None, None, *[(502, {}, b"bad gateway")] * 3]
        with self.assertRaises(mail.Unavailable):
            client.copy()

    def test_the_same_page_twice_stops_the_copy(self):
        client = self.client()
        page = ok({"messages": [{"messageId": "a"}], "nextPageToken": "t"})
        self.gmail.next = [page, page]
        with self.assertRaises(mail.PartialCopy):
            client.copy()

    def test_a_strange_message_stops_the_copy_without_quoting_it(self):
        self.fill(1)
        real = self.gmail.full
        self.gmail.full = lambda i, p: real(i, p) | {"messageTimestamp": "Secret subject"}
        with self.assertRaises(mail.PartialCopy) as caught:
            self.client().copy()
        self.assertNotIn("Secret", str(caught.exception))
        self.assertTrue(caught.exception.__suppress_context__)


class Calls(Case):
    def test_a_refusal_is_never_tried_again(self):
        for answer in (FLY_REFUSES, failed(400, "labelId not found"), failed(401, "x"), (401, {}, b"")):
            client = self.client()
            self.gmail.asked, self.gmail.next = [], [answer]
            with self.assertRaises(mail.Refused):
                client.copy()
            self.assertEqual((len(self.gmail.asked), self.gmail.slept), (1, []))

    def test_too_fast_waits_as_told_then_carries_on(self):
        ids = self.fill(1)
        client = self.client()
        self.gmail.next = [TOO_FAST, failed(403, "userRateLimitExceeded")]
        self.assertEqual([m.message.id for m in client.copy()], ids)
        self.assertEqual(self.gmail.slept, [50, 4])

    def test_too_fast_for_too_long_stops(self):
        client = self.client()
        self.gmail.next = [TOO_FAST] * 3
        with self.assertRaisesRegex(mail.Unavailable, "after 3 tries"):
            client.copy()
        self.assertEqual(len(self.gmail.slept), 2)

    def test_silence_and_nonsense_get_another_try(self):
        for answer in (
            TimeoutError(),
            socket.gaierror(),
            (500, {}, b""),
            (200, {}, b"<html>"),
            (200, {}, b"[]"),
        ):
            client = self.client()
            self.gmail.next = [answer]
            self.assertEqual(client.copy(), [])

    def test_a_job_has_a_limit(self):
        ids = self.fill(10)
        client = self.client(calls_max=5)
        with self.assertRaisesRegex(mail.TooMuch, "5 calls"):
            client.labels_now(ids)
        self.assertEqual(len(self.gmail.asked), 5)
        with self.assertRaises(mail.TooMuch):
            self.client(messages_max=9).copy()
        with self.assertRaises(mail.TooMuch):
            self.client(answer_bytes_max=10)

    def test_another_mailbox_is_refused_before_anything_else(self):
        self.gmail.address = "someone.else@example.com"
        with self.assertRaises(mail.WrongMailbox) as caught:
            self.client(MailApplier)
        self.assertNotIn("@", str(caught.exception))
        self.assertEqual(self.gmail.actions(), ["GMAIL_GET_PROFILE"])


class Changing(Case):
    def test_trash_then_back_returns_every_label(self):
        a, b = self.fill(2, "INBOX", "UNREAD", "CATEGORY_PROMOTIONS")
        self.gmail.mail[b]["labels"] = {"STARRED"}
        client = self.client(MailApplier)
        saved = client.labels_now([a, b])
        changed = client.trash([a, b])
        self.assertEqual((changed.done, changed.not_done), ({a, b}, set()))
        self.assertIn("TRASH", self.gmail.mail[a]["labels"])
        for _ in range(2):  # twice changes nothing more
            changed = client.put_back(saved)
            self.assertEqual((changed.done, changed.not_done), ({a, b}, set()))
            self.assertEqual(client.labels_now([a, b]), saved)

    def test_a_message_that_is_gone_is_never_called_done(self):
        (a,) = self.fill(1)
        client = self.client(MailApplier)
        for changed in (
            client.trash([a, GONE]),
            client.put_back({a: frozenset({"INBOX"}), GONE: frozenset()}),
            client.archive([a, GONE]),
        ):
            self.assertEqual((changed.done, changed.not_done), ({a}, {GONE}))
        self.assertEqual(self.gmail.mail[a]["labels"], set())

    def test_a_change_gmail_did_not_make_is_never_called_done(self):
        (a,) = self.fill(1)
        client = self.client(MailApplier)
        self.gmail.next = [ok({"success": True})]
        self.assertEqual(client.trash([a]).not_done, {a})

    def test_a_label_the_owner_deleted_does_not_block_putting_back(self):
        (a,) = self.fill(1, "TRASH")
        changed = self.client().put_back({a: frozenset({"INBOX", "Label_9", "SENT", "SPAM", "TRASH"})})
        self.assertEqual((changed.done, changed.lost_labels), ({a}, {"Label_9"}))
        self.assertEqual(self.gmail.mail[a]["labels"], {"INBOX"})

    def test_many_go_in_batches_and_are_read_back_by_the_page(self):
        ids = self.fill(250)
        client = self.client(MailApplier)
        self.assertEqual(client.trash(ids).done, set(ids))
        sizes = [len(a["messageIds"]) for n, a in self.gmail.asked if n == "GMAIL_BATCH_MODIFY_MESSAGES"]
        self.assertEqual(sizes, [100, 100, 50])
        self.assertEqual(client.calls, 1 + 3 + 3)

    def test_who_can_do_what(self):
        def can(kind):
            return {n for n, _ in inspect.getmembers(kind, callable) if not n.startswith("_")}

        reader = {"copy", "labels_now", "label_names", "put_back"}
        self.assertEqual(can(MailReader), reader)
        self.assertEqual(can(MailApplier), reader | {"trash", "archive"})
        self.assertEqual(can(DemoLoader), reader | {"insert", "label", "add_labels"})
        used = set(__import__("re").findall(r"GMAIL_[A-Z_]+", inspect.getsource(mail)))
        self.assertEqual(
            used,
            {
                "GMAIL_GET_PROFILE", "GMAIL_LIST_LABELS", "GMAIL_CREATE_LABEL", "GMAIL_FETCH_EMAILS",
                "GMAIL_FETCH_MESSAGE_BY_MESSAGE_ID", "GMAIL_BATCH_MODIFY_MESSAGES", "GMAIL_INSERT_MESSAGE",
            },
        )  # fmt: skip


class Loading(Case):
    def message(self, **change):
        return Message.model_validate(
            {
                "id": "m_1", "thread_id": "t_1", "direction": "received", "received_at": "2026-03-01T17:00:00+08:00",
                "from": {"name": "Señor, Kalapati", "address": "hello@kalapati.example"},
                "to": [{"name": "", "address": "mika.reyes@example.com"}],
                "subject": "₱500 off", "text": "Hello po", "category": "promotions",
                "headers": {"precedence": "bulk"}, "in_reply_to": "",
                "attachments": [{"name": "resibo.pdf", "type": "application/pdf"}],
            }
            | change
        )  # fmt: skip

    def test_what_goes_in_comes_out(self):
        client = self.client(DemoLoader)
        sent = self.message()
        number = client.insert(sent)
        client.add_labels([number], ["INBOX", "CATEGORY_PROMOTIONS"])
        (got,) = client.copy()
        self.assertEqual(got.message, sent.model_copy(update={"id": number, "thread_id": number}))

    def test_real_addresses_never_go_in(self):
        client = self.client(DemoLoader)
        for address in ("a@shop.com", "a@example.com.ph", "a@notexample.com", "a"):
            with self.assertRaises(ValueError):
                client.insert(self.message(to=[{"name": "", "address": address}]))
        self.assertNotIn("GMAIL_INSERT_MESSAGE", self.gmail.actions())

    def test_an_insert_that_may_have_worked_is_not_repeated(self):
        client = self.client(DemoLoader)
        self.gmail.next = [TimeoutError()]
        with self.assertRaisesRegex(mail.Unavailable, "may or may not"):
            client.insert(self.message())
        self.assertEqual(self.gmail.actions().count("GMAIL_INSERT_MESSAGE"), 1)

    def test_labels(self):
        client = self.client(DemoLoader)
        self.assertEqual(client.label("Receipts"), client.label("Receipts"))
        with self.assertRaises(ValueError):
            client.add_labels(["a"], ["TRASH"])


class Gateway(unittest.TestCase):
    def test_it_talks_to_fly_only(self):
        settings = MailSettings(
            _env_file=None, connector="custom_api/x", account_id="a", user_id="u", address="a@example.com"
        )
        seen = {}

        class Opener:
            def open(self, request, timeout):
                seen.update(
                    url=request.full_url, body=json.loads(request.data), keys=dict(request.header_items())
                )
                raise TimeoutError

        handlers = []
        real = mail.urllib.request.build_opener
        mail.urllib.request.build_opener = lambda *h: handlers.extend(h) or Opener()
        try:
            send = mail.sprite_gateway(settings)
        finally:
            mail.urllib.request.build_opener = real
        with self.assertRaises(OSError):
            send("GMAIL_GET_PROFILE", b"{}")
        self.assertEqual(seen["url"], "http://sprite.internal/v1/gateway/custom_api/x/GMAIL_GET_PROFILE")
        self.assertEqual(set(seen["keys"]), {"Content-type"})
        self.assertEqual(handlers[0].proxies, {})
        self.assertIsNone(mail._NoRedirect().redirect_request(None, None, 302, "", {}, "http://x.example"))


if __name__ == "__main__":
    unittest.main()
