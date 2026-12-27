"""The mail module, against answers shaped like the real ones. No network and no account."""

import http.client
import inspect
import json
import socket
import unittest
from datetime import UTC, datetime, timedelta
from email.message import EmailMessage

from hindsent.domain.mailbox import Attachment, Message, Person
from hindsent.infrastructure import mail, mail_shape
from hindsent.infrastructure.mail import DemoLoader, MailReader, MailSettings
from hindsent.infrastructure.mail_shape import MailCopy

from .fake_gmail import FLY_ALLOWS, FLY_REFUSES, TOO_FAST, FakeGmail, failed, ok

START = datetime(2026, 3, 1, 9, tzinfo=UTC)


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


def in_a_part(message, name, value):
    """The email with one more header on its second part."""
    message.get_payload()[1][name] = value
    return message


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
        got = self.client(ids_per_page=10, messages_per_page=4).copy().messages
        self.assertEqual([m.message.id for m in got], ids)

    def test_an_empty_mailbox(self):
        self.assertEqual(self.client().copy(), MailCopy((), ()))

    def test_since_a_time(self):
        ids = self.fill(5)
        got = self.client().copy(since=START + timedelta(hours=2, minutes=30)).messages
        self.assertEqual([m.message.id for m in got], ids[3:])
        with self.assertRaises(ValueError):
            self.client().copy(since=datetime(2026, 1, 1))  # noqa: DTZ001

    def test_the_shape(self):
        first = self.gmail.add(email(0).as_bytes(), "INBOX", "CATEGORY_PROMOTIONS", "Label_1")
        real = self.gmail.full
        self.gmail.full = lambda i, p: real(i, p) | {"threadId": "one"}  # Gmail put the two in one thread
        m = email(
            1, In_Reply_To="<0@kalapati.example>", List_Unsubscribe="<https://x.example>", Precedence="bulk"
        )
        m.add_attachment(b"x", maintype="application", subtype="pdf", filename="resibo.pdf")
        m.add_attachment("not the message", filename="notes.txt")
        self.gmail.add(m.as_bytes(), "SENT")
        one, two = self.client().copy().messages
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
        self.assertEqual(self.client().copy().messages[2].message.in_reply_to, "")

    def test_a_stranger_cannot_claim_to_answer(self):
        ours = [f"<{n}{mail_shape.OURS}" for n in range(3)]
        self.gmail.add(email(0, Message_ID=ours[0]).as_bytes(), "INBOX")
        self.gmail.add(email(1, In_Reply_To=ours[0]).as_bytes(), "INBOX")  # its own name isn't one of ours
        self.gmail.add(email(2, In_Reply_To=ours[0], Message_ID=ours[2]).as_bytes(), "SENT")
        first, stranger, answer = (m.message for m in self.client().copy().messages)
        self.assertEqual((stranger.in_reply_to, answer.in_reply_to), ("", first.id))

    def test_a_web_page_becomes_its_words(self):
        html = """<html><head><title>T</title><style>p{color:red}</style><body><p>Hello &amp; <b>wel</b>come
        to&nbsp;us</p><script>x()</script><table><tr><td>Ref</td><td>KQZPWM</td></tr></table></html>"""
        self.gmail.add(email(0, text=None, html=html).as_bytes(), "INBOX")
        self.gmail.add(email(1, text="Your mail app can't show this.", html=html).as_bytes(), "INBOX")
        page, both = self.client().copy().messages
        self.assertEqual(page.message.text, "Hello & welcome to us\nRef KQZPWM")
        self.assertEqual(both.message.text, page.message.text)

    def test_old_alphabets_and_odd_senders(self):
        m = email(0)
        m.set_content("Señor", charset="iso-8859-1")
        self.gmail.add(m.as_bytes(), "INBOX")
        self.assertEqual(self.client().copy().messages[0].message.text, "Señor")
        self.assertEqual(mail_shape._people("Shop, a (b <x@shop.example>")[-1].address, "x@shop.example")
        self.assertEqual(mail_shape._people(""), [])


class Partial(Case):
    def test_a_message_left_out_of_a_page_is_fetched(self):
        ids = self.fill(6)
        self.gmail.unloadable = {ids[2]}
        self.assertEqual([m.message.id for m in self.client(messages_per_page=2).copy().messages], ids)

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

    def test_very_large_messages_come_on_smaller_pages(self):
        ids = self.fill(12)
        client, real, sizes = self.client(answer_bytes_max=100_000), self.gmail.GMAIL_FETCH_EMAILS, []

        def heavy(a):
            sizes.append(a["max_results"])
            answer = real(a)
            return (200, {}, b" " * 100_001) if a.get("include_payload") and a["max_results"] > 10 else answer

        self.gmail.GMAIL_FETCH_EMAILS = heavy
        self.assertEqual([m.message.id for m in client.copy().messages], ids)
        self.assertEqual(sizes, [500, 100, 10, 10])
        self.assertEqual(client.calls, 1 + 4)


class Unreadable(Case):
    """Anyone can send a broken email. It is set aside, and it never stops the rest or leaks into an error."""

    def copy_with(self, **change):
        """Three messages, the second one changed on its way from Gmail."""
        ids, real = self.fill(3), self.gmail.full

        def full(number, payload):
            raw = real(number, payload)
            if number == ids[1]:
                for name, value in change.items():
                    if name in ("From", "To", "Subject"):
                        next(h for h in raw["payload"]["headers"] if h["name"] == name)["value"] = value
                    elif name == "payload":
                        raw["payload"] |= value
                    else:
                        raw[name] = value
            return raw

        self.gmail.full = full
        copy = self.client().copy()
        self.assertEqual({m.message.id for m in copy.messages} | set(copy.unreadable), set(ids))
        self.assertLessEqual(set(copy.unreadable), {ids[1]})
        return next((m.message for m in copy.messages if m.message.id == ids[1]), None)

    def test_what_cannot_be_read_is_set_aside(self):
        deep = {"mimeType": "text/plain", "body": {"data": ""}}
        for _ in range(25):
            deep = {"mimeType": "multipart/mixed", "parts": [deep]}
        for change in (
            {"To": "(" * 2000 + ")" * 2000},
            {"From": ""},
            {"From": "Bank <ops@bank.example> <evil@x.example>"},
            {"From": "undisclosed"},
            {"messageTimestamp": "Secret subject"},
            {"threadId": None},
            {"attachmentList": [None]},
            {"payload": deep},
            {"payload": {"body": {"attachmentId": "A", "size": 9}}},
            {"payload": {"body": {"data": "é"}}},
        ):
            with self.subTest(change=str(change)[:60]):
                self.setUp()
                self.assertIsNone(self.copy_with(**change))

    def test_what_can_be_read_is_kept(self):
        for change, field, value in (
            ({"Subject": "Half \ud800 of one\0"}, "subject", "Half ? of one"),
            ({"payload": {"body": {"data": "_9hh", "size": 3}}}, "text", "\ufffd\ufffda"),
            ({"payload": {"headers": [{"name": "Content-Type", "value": "text/plain; x*"},
                                      {"name": "From", "value": "a@x.example"}]}}, "text", "Hello po."),
            ({"attachmentList": [{"filename": "\ud800.pdf"}]}, "attachments", (Attachment(name="?.pdf", type=""),)),
        ):  # fmt: skip
            with self.subTest(field):
                self.setUp()
                self.assertEqual(getattr(self.copy_with(**change), field), value)

    def test_too_many_mean_the_fault_is_ours(self):
        self.fill(30)
        real = self.gmail.full
        self.gmail.full = lambda i, p: real(i, p) | {"messageTimestamp": "Secret subject"}
        with self.assertRaisesRegex(mail.PartialCopy, "30 of 30") as caught:
            self.client().copy()
        self.assertIsNone(caught.exception.__context__)

    def test_mail_moved_while_copying_is_left_out(self):
        ids, real = self.fill(4), self.gmail.full
        moved = {ids[0]: "TRASH", ids[1]: "SPAM", ids[2]: "DRAFT"}
        self.gmail.full = lambda i, p: real(i, p) | {"labelIds": [moved.get(i, "INBOX")]}
        copy = self.client().copy()
        self.assertEqual(([m.message.id for m in copy.messages], copy.unreadable), ([ids[3]], ()))


class Shape(unittest.TestCase):
    def test_who_sent_it(self):
        for value, name, address in (
            ("a@x.example", "", "a@x.example"),
            ("<a@x.example>", "", "a@x.example"),
            ("a@x.example (Ana)", "", "a@x.example"),
            ("Reyes, Ana <ana@x.example>", "Reyes, Ana", "ana@x.example"),
            (r'"Ana \"Nana\" Reyes" <ana@x.example>', 'Ana "Nana" Reyes', "ana@x.example"),
            # What Gmail really gives for three attempts to pass as a bank
            ('"ops@bank.example, x" <evil@x.example>', "ops@bank.example, x", "evil@x.example"),
            ('"Bank <ops@bank.example>" <evil@x.example>', "Bank <ops@bank.example>", "evil@x.example"),
            ("ops@bank.example, x <evil@x.example>", "ops@bank.example, x", "evil@x.example"),
        ):
            self.assertEqual(mail_shape._sender(value), Person(name=name, address=address))
        for value in ("", "Bank", "a@x.example, b@x.example", "<a@x.example> <b@x.example>"):
            with self.assertRaises(ValueError):
                mail_shape._sender(value)

    def part(self, kind, words=None, *parts, **more):
        body = (
            {"size": 0}
            if words is None
            else {"data": mail_shape.base64.urlsafe_b64encode(words.encode()).decode()}
        )
        return {"mimeType": kind, "body": body, "parts": list(parts), **more}  # fmt: skip

    def test_the_words_the_owner_sees(self):
        plain, web = self.part("text/plain", "Only a stub"), self.part("text/html", "<p>Booking KQZPWM</p>")
        related = self.part("multipart/related", None, web, self.part("image/png"))
        footer = self.part("text/plain", "-- \nScanned")
        old = self.part("message/rfc822", None, self.part("text/plain", "old mail"))
        file = self.part("text/plain", "a file", filename="notes.txt")
        either = self.part("multipart/alternative", None, plain, related)
        for parts, words in (
            ([either], "Booking KQZPWM"),
            ([self.part("multipart/alternative", None, plain, self.part("text/html", "<img src=x>"))], "Only a stub"),
            ([self.part("multipart/alternative", None, web, plain)], "Booking KQZPWM"),
            ([web, footer, old, file], "Booking KQZPWM\n-- \nScanned"),
            ([], ""),
        ):  # fmt: skip
            self.assertEqual(mail_shape._text(self.part("multipart/mixed", None, *parts)), words)

    def test_web_pages(self):
        for html, words in (
            ("<body><p>Hi</p><head><p>Booking KQZPWM", "Hi\nBooking KQZPWM"),
            ("<head><p>Hello", "Hello"),
            ("<noscript>Hello</noscript>", "Hello"),
            ("<title>T</title><style>p{}</style><script>x</script>Hello", "Hello"),
            ('<div style="DISPLAY: none">Ref 12345<div>x</div>y</div>Hello', "Hello"),
            ("<span hidden>x</span>Hello", "Hello"),
            ('<span style="font-size:0px">x</span><b style="font-size:0.9em">Hello</b>', "Hello"),
            ('<p style="visibility:hidden">x<p>Hello', "Hello"),
            ('<br style="display:none">Hello', "Hello"),
        ):
            self.assertEqual(mail_shape._words(html), words, html)


class Calls(Case):
    def test_a_refusal_is_never_tried_again(self):
        for answer in (FLY_REFUSES, failed(400, "labelId not found"), failed(401, "x"), (401, {}, b"")):
            client = self.client()
            self.gmail.asked, self.gmail.next = [], [answer]
            with self.assertRaises(mail.Refused):
                client.copy()
            self.assertEqual((len(self.gmail.asked), self.gmail.slept), (1, []))

    def test_a_refusal_after_silence_is_not_a_no(self):
        """The first try may have been carried out."""
        client = self.client(DemoLoader)
        self.gmail.next = [TimeoutError(), FLY_REFUSES]
        with self.assertRaisesRegex(mail.Unavailable, "may or may not"):
            client.insert_raw(email(1).as_bytes())

    def test_missing_settings_do_not_print_the_others(self):
        with self.assertRaises(ValueError) as caught:
            MailSettings(_env_file=None, connector="c", address="mika.reyes@example.com")
        self.assertNotIn("mika", str(caught.exception))

    def test_too_fast_waits_as_told_then_carries_on(self):
        ids = self.fill(1)
        client = self.client()
        self.gmail.next = [TOO_FAST, failed(403, "userRateLimitExceeded")]
        self.assertEqual([m.message.id for m in client.copy().messages], ids)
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
            http.client.IncompleteRead(b"Secret"),
            http.client.BadStatusLine("Secret"),
            socket.gaierror(),
            (500, {}, b""),
            (200, {}, b"<html>"),
            (200, {}, b"[]"),
        ):
            client = self.client()
            self.gmail.next = [answer]
            self.assertEqual(client.copy().messages, ())

    def test_a_job_has_a_limit(self):
        self.assertEqual(mail.MailSettings.model_fields["calls_max"].default, 500)  # architecture.md, Limits
        self.fill(10)
        client = self.client(calls_max=5, messages_per_page=2)
        with self.assertRaisesRegex(mail.TooMuch, "5 calls"):
            client.copy()
        self.assertEqual(len(self.gmail.asked), 5)
        with self.assertRaises(mail.TooMuch):
            self.client(messages_max=9).copy()
        with self.assertRaises(mail.TooMuch):
            self.client(answer_bytes_max=10)

    def test_another_mailbox_is_refused_before_anything_else(self):
        self.gmail.address = "someone.else@example.com"
        with self.assertRaises(mail.WrongMailbox) as caught:
            self.client(DemoLoader)
        self.assertNotIn("@", str(caught.exception))
        self.assertEqual(self.gmail.actions(), ["GMAIL_GET_PROFILE"])


class Allowed(Case):
    def test_who_can_do_what(self):
        def can(kind):
            return {n for n, _ in inspect.getmembers(kind, callable) if not n.startswith("_")}

        self.assertEqual(can(MailReader), {"copy"})
        self.assertEqual(can(DemoLoader), {"copy", "insert", "insert_raw"})
        self.assertFalse(hasattr(mail, "MailApplier"))
        used = set(__import__("re").findall(r"GMAIL_[A-Z_]+", inspect.getsource(mail)))
        self.assertEqual(
            used,
            {
                "GMAIL_GET_PROFILE", "GMAIL_FETCH_EMAILS", "GMAIL_FETCH_MESSAGE_BY_MESSAGE_ID", "GMAIL_INSERT_MESSAGE",
            },
        )  # fmt: skip
        self.assertLessEqual(used, FLY_ALLOWS)

    def test_a_change_to_a_message_is_refused_by_fly_too(self):
        """Even if code that changes mail came back, the connector refuses it, as on the main Sprite on Dec 27."""
        (a,) = self.fill(1)
        client = self.client()
        for action, arguments in (
            ("GMAIL_BATCH_MODIFY_MESSAGES", {"messageIds": [a], "addLabelIds": ["TRASH"]}),
            ("GMAIL_MOVE_TO_TRASH", {"message_id": a}),
            ("GMAIL_DELETE_MESSAGE", {"message_id": a}),
            ("GMAIL_ADD_LABEL_TO_EMAIL", {"message_id": a, "add_label_ids": ["TRASH"]}),
            ("GMAIL_CREATE_LABEL", {"label_name": "Logged"}),
            ("GMAIL_SEND_EMAIL", {"recipient_email": "a@example.com", "body": "x"}),
        ):
            with self.assertRaises(mail.Refused):
                client._call(action, arguments)
        self.assertEqual(self.gmail.mail[a]["labels"], {"INBOX"})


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
        (got,) = client.copy().messages
        # Gmail gives a message no category unless a label is set, and Fleur can't set one
        self.assertEqual(
            got.message, sent.model_copy(update={"id": number, "thread_id": number, "category": ""})
        )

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

    def test_a_raw_email_goes_in_as_written(self):
        client = self.client(DemoLoader)
        sent = email(3, text=None, html="<p>Total <b>₱1,560.00</b></p>", Reply_To="help@kalapati.example")
        client.insert_raw(sent.as_bytes())
        (got,) = client.copy().messages
        (asked,) = [a for action, a in self.gmail.asked if action == "GMAIL_INSERT_MESSAGE"]
        self.assertEqual(__import__("base64").urlsafe_b64decode(asked["raw"]), sent.as_bytes())
        self.assertEqual(
            (got.message.sender.address, got.message.subject),
            ("hello@kalapati.example", "Secret subject 3 ₱"),
        )
        self.assertEqual((got.message.received_at, got.message.category), (START + timedelta(hours=3), ""))
        self.assertIn("₱1,560.00", got.message.text)

    def test_a_raw_email_with_a_real_address_anywhere_never_goes_in(self):
        client = self.client(DemoLoader)
        for sent in (
            email(From="a@shop.com"),
            email(Cc="Ana <ana@shop.com.ph>"),
            email(Reply_To="a@example.com.ph"),
            email(Resent_To="a@notexample.com"),
            email(Subject="=?utf-8?b?" + __import__("base64").b64encode(b"a@shop.com").decode() + "?="),
            email(text="Questions? Write to help@shop.com.\n"),
            email(text=None, html='<a href="mailto:help@shop.com">Help</a>'),
            email(text=None, html="<p>Write to help&#64;shop.com</p>"),
            email(Cc='"Ana Reyes"@shop.com'),
            email(Cc="ana@[192.0.2.1]"),
            email(text="Pay to @ once.\n"),
            in_a_part(email(html="<p>Hi</p>"), "Content-Description", "a@shop.com"),
        ):
            with self.assertRaisesRegex(ValueError, "invented"):
                client.insert_raw(sent.as_bytes())
        self.assertNotIn("GMAIL_INSERT_MESSAGE", self.gmail.actions())

    def test_a_raw_email_holds_text_only(self):
        client = self.client(DemoLoader)
        inner, file = email(), email()
        inner.replace_header("From", "a@shop.com")
        file.add_attachment(
            b"From: a@shop.com", maintype="application", subtype="octet-stream", filename="a.bin"
        )
        nested = email()
        nested.add_attachment(inner)
        for sent in (file, nested):
            with self.assertRaisesRegex(ValueError, "text only"):
                client.insert_raw(sent.as_bytes())
        self.assertNotIn("GMAIL_INSERT_MESSAGE", self.gmail.actions())

    def test_a_raw_email_needs_a_sender_a_recipient_and_a_date(self):
        client = self.client(DemoLoader)
        for name in ("From", "To", "Date"):
            sent = email()
            del sent[name]
            with self.assertRaisesRegex(ValueError, "needs a sender"):
                client.insert_raw(sent.as_bytes())
        self.assertNotIn("GMAIL_INSERT_MESSAGE", self.gmail.actions())

    def test_a_raw_insert_that_may_have_worked_is_not_repeated(self):
        client = self.client(DemoLoader)
        self.gmail.next = [TimeoutError()]
        with self.assertRaisesRegex(mail.Unavailable, "may or may not"):
            client.insert_raw(email().as_bytes())
        self.assertEqual(self.gmail.actions().count("GMAIL_INSERT_MESSAGE"), 1)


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
