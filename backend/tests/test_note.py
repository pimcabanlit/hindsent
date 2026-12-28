"""The 8 AM note (build plan, Phase 4, task 5) and what is left of picking up where she left off (task 6). Done when:
it arrives at 8:00 Manila from a sleeping Sprite, once a day, and every number in it comes from the tables; and a run
stopped halfway finishes on the next run without logging anything twice.

Against the fake Gmail and Sheets, the planner read through Fly on Dec 26 ("Planner shape test (invented)",
`planner_shape.json`), a stand-in for her look-ahead on the fork and a stand-in for Apple's push service. No network.
"""

import json
import re
import unittest
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError

from hindsent.core.settings import LimitSettings
from hindsent.domain import fleur, lookahead
from hindsent.domain.brief import Ask, Brief, Coming
from hindsent.domain.lookahead import Answer, Judged
from hindsent.domain.schedule import FollowUp
from hindsent.infrastructure import push
from hindsent.infrastructure.db.owner.repository import (
    Briefs,
    Checkins,
    Diary,
    LogWrites,
    Looks,
    MailSeen,
    PushSubscriptions,
)
from hindsent.infrastructure.db.owner.tables import CheckinRow, ScheduleRow
from hindsent.infrastructure.mail import LogWriter, MailReader, MailSettings, SheetSettings
from hindsent.infrastructure.sprites import NotForked
from hindsent.services import note, overnight, owner, wake
from hindsent.services.wake import Looked, ReadFault, WakeSettings

from .fake_sheets import BUDGET, PLANNER
from .test_wake import SEVEN, START, Case, receipt

SHAPE = json.loads((Path(__file__).parent / "planner_shape.json").read_text())["tabs"]
EIGHT = SEVEN + timedelta(hours=1)
# RFC 8291, Appendix A: the phone's keys, the server's key and salt, and the note it encrypts
RFC = {
    "plain": b"When I grow up, I want to be a watermelon",
    "phone_private": "q1dXpw3UpT5VOmu_cf_v6ih07Aems3njxI-JWgLcM94",
    "p256dh": "BCVxsr7N_eNgVRqvHtD0zTZsEc6-VV-JvLexhqUzORcxaOzi6-AYWXvTBHm4bjyPjs7Vd8pZGH6SRpkNtoIAiw4",
    "auth": "BTBZMqHH6r4Tts7J_aSIgg",
    "server_private": "yfWPiYE-n46HLnH0KqZOF1fJJU3MYrct3AELtAQ-oRw",
    "salt": "DGv6ra1nlYgDCS1FRnbzlw",
    "body": "DGv6ra1nlYgDCS1FRnbzlwAAEABBBP4z9KsN6nGRTbVYI_c7VJSPQTBtkgcy27mlmlMoZIIgDll6e3vCYLocInmYWAmS6TlzAC8wEqK"
    "K6PBru3jl7A_yl95bQpu6cVPTpK4Mqgkf1CXztLVBSt2Ks3oZwbuwXPXLWyouBWLVWGNWQexSgSxsj_Qulcy4a-fN",
}
PHONE = "https://web.push.apple.com/QGvbVdqRUkDMXJmxIcX0AbS4zqrM-xdlnvo5_Nf1X4qBCc"
HOSTILE = "<script>alert(1)</script> & 'Baguio'"


def decrypt(body: bytes, private: str, auth: str) -> bytes:
    """The phone's side of RFC 8291, to check what was sent."""
    salt, rs, idlen = body[:16], int.from_bytes(body[16:20], "big"), body[20]
    server = body[21 : 21 + idlen]
    assert rs == 4096 and idlen == 65
    key = ec.derive_private_key(int.from_bytes(push.unb64(private), "big"), ec.SECP256R1())
    mine = key.public_key().public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
    )
    shared = key.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), server))
    ikm = push._hkdf(push.unb64(auth), shared, b"WebPush: info\x00" + mine + server, 32)
    cek = push._hkdf(salt, ikm, b"Content-Encoding: aes128gcm\x00", 16)
    nonce = push._hkdf(salt, ikm, b"Content-Encoding: nonce\x00", 12)
    plain = AESGCM(cek).decrypt(nonce, body[21 + idlen :], None)
    assert plain.endswith(b"\x02")
    return plain[:-1]


class Apple:
    """Stands in for Apple's push service: keeps what it was sent and answers with the next status."""

    def __init__(self, *statuses):
        self.sent, self.statuses = [], list(statuses)

    def __call__(self, url, body, headers):
        self.sent.append((url, body, headers))
        return self.statuses.pop(0) if self.statuses else 201


class Her:
    """Her look-ahead: every entry with a price costs money, a trip has no line, everything else is Groceries, and
    she books one follow-up, after the Baguio trip. Plain code checks it, as it does hers."""

    def __init__(self, fail=None, follow_up=True):
        self.slices, self.fail, self.follow_up = [], fail, follow_up

    def __call__(self, the_slice) -> Looked:
        self.slices.append(the_slice)
        if self.fail:
            raise self.fail
        out = []
        for c in the_slice.coming:
            trip = "trip" in c.title.lower()
            f = None
            if trip and self.follow_up and the_slice.follow_ups_left:
                f = FollowUp(on=c.last_day + timedelta(days=1), ask="after")
            out.append(Judged(n=c.n, costs_money=c.price is not None or trip, line=None if trip else "Groceries",
                              follow_up=f))  # fmt: skip
        return Looked(Answer(entries=out), tokens_in=4_000, tokens_out=300, cost=22_000)


class WithPlanner(Case):
    def setUp(self):
        super().setUp()
        for name, tab in SHAPE.items():
            self.sheets.planner[name] = [list(r) for r in tab["values"]]
            self.sheets.layouts[name] = (tab["merges"], [tuple(c) for c in tab.get("struck", [])])
        self.looker = Her()

    def run_once(self, at=None, reader=None, looker="her", planner_mapper=None, **limits):
        self.now = at or self.now
        mail_settings = MailSettings(_env_file=None, connector="custom_api/x", account_id="ca_m", user_id="u",
                                     address="demo@example.com")  # fmt: skip
        sheet_settings = SheetSettings(_env_file=None, connector="custom_api/x", account_id="ca_s", user_id="u",
                                       budget_id=BUDGET, planner_id=PLANNER)  # fmt: skip
        self.writer = LogWriter(sheet_settings, self.sheets.send, self.sheets.slept.append)
        spend = {k: limits.pop(k) for k in list(limits) if k in LimitSettings.model_fields}
        return wake.wake(
            self.path, self.engine, lambda: MailReader(mail_settings, self.gmail.send, self.gmail.slept.append),
            self.writer, reader or self.her, lambda: self.now, "automation", WakeSettings(_env_file=None, **limits),
            self.lease, self.looker if looker == "her" else looker, limits=LimitSettings(_env_file=None, **spend),
            planner_mapper=planner_mapper,
        )  # fmt: skip

    def brief(self, day=date(2026, 12, 28)) -> Brief:
        return Brief.from_row(Briefs(self.engine).get(day))


class TheRunMapsThePlanner(WithPlanner):
    """Her map of the planner in the daily run (build plan, Phase 4, task 8, part 1): mapped once, read by spike 3's
    reader until the owner's yes, then by the map, with the same entries going to the look-ahead."""

    def test_mapped_confirmed_and_read_by_the_map(self):
        from hindsent.infrastructure.db.owner.repository import PlannerMaps

        from .test_planner_map import Her as Mapper
        from .test_plannermap import SHAPE_MAP

        self.start()
        mapper = Mapper(SHAPE_MAP)
        ran = self.run_once(planner_mapper=mapper)
        self.assertEqual((ran.counts["planner_by_reader"], ran.counts["planner_map_made"]), (1, 1))
        before = sorted((c.title, c.day) for c in self.looker.slices[-1].coming)
        maps = PlannerMaps(self.engine)
        waiting = maps.waiting()
        self.assertEqual(ran.ids[-1], waiting.id)
        from hindsent.services import planner_map

        planner_map.confirm(self.engine, self.writer, waiting.id, waiting.fingerprint, self.now)
        ran = self.run_once(self.now + timedelta(days=1), planner_mapper=mapper)
        self.assertEqual(ran.counts["planner_by_map"], 1)
        self.assertNotIn("planner_map_made", ran.counts)
        self.assertEqual(len(mapper.calls), 1)
        after = sorted((c.title, c.day) for c in self.looker.slices[-1].coming)
        trip_tab = [
            ("Airbnb (2 nights)", date(2027, 2, 12)),
            ("Bus home", date(2027, 2, 14)),
            ("Bus to Baguio", date(2027, 2, 12)),
            ("Cafe hopping", date(2027, 2, 13)),
            ("Dinner at Good Taste", date(2027, 2, 12)),
            ("Strawberry farm + pasalubong", date(2027, 2, 13)),
        ]
        # the same calendar entries, and the trip tab's dated rows too, which spike 3's reader read as a table only.
        # That the trip tab prices the calendar's "Baguio trip" is task 8, part 3 (links across tabs)
        self.assertEqual(after, sorted(before + trip_tab))  # fmt: skip


class TheRunReadsThePlanner(WithPlanner):
    def test_both_reads_of_the_planner_and_the_look_ahead(self):
        self.start()
        ran = self.run_once()
        self.assertEqual(ran.outcome, "done")  # she booked a follow-up
        actions = self.sheets.actions()
        self.assertEqual(actions.count("GOOGLESHEETS_GET_SPREADSHEET_INFO"), 1)
        self.assertGreater(ran.counts["planner_events"], 20)
        (the_slice,) = self.looker.slices
        trip = next(c for c in the_slice.coming if c.title == "Baguio trip")
        self.assertEqual((trip.day, trip.last_day), (date(2027, 2, 12), date(2027, 2, 13)))  # the merge, read
        self.assertNotIn("Concert w/ Ana", [c.title for c in the_slice.coming])  # crossed out, read
        self.assertEqual(ran.counts["followups_booked"], 1)
        lines = [d for d in self.diary() if d.event == "task"]
        self.assertEqual([(d.counts, d.cost) for d in lines], [({"entries": len(the_slice.coming)}, 22_000)])

    def test_what_is_coming_with_no_line_goes_to_the_note(self):
        self.start()
        ran = self.run_once()
        b = self.brief()
        self.assertTrue(b.looked_ahead)
        self.assertEqual(b.coming, len(ran.coming))
        self.assertEqual([c.title for c in b.coming_named], ["Baguio trip"])
        (trip,) = b.coming_named
        self.assertEqual((trip.centavos, trip.basis), (1_500_000, "typed"))  # the owner's own price, [15k]
        look = Looks(self.engine).latest()  # and to her site, the same costs, in full
        self.assertEqual(
            (look.day, look.coming, look.job_id, ran.counts["coming_kept"]), (b.day, b.coming, ran.job_id, 1)
        )
        self.assertEqual(
            [(c.title, c.first, c.last, c.centavos, c.basis) for c in look.costs],
            [(trip.title, trip.first, trip.last, 1_500_000, "typed")],
        )

    def test_a_due_follow_up_runs_against_the_planner_and_shows_in_the_note(self):
        self.start()
        self.run_once()  # books "after" on Feb 14, 2027
        feb_14 = datetime(2027, 2, 13, 23, tzinfo=UTC)  # 7:00 Manila on Feb 14
        ran = self.run_once(feb_14)
        self.assertEqual(ran.counts["followups_run"], 1)
        b = self.brief(date(2027, 2, 14))
        self.assertEqual(b.asks, 1)
        (ask,) = b.asks_named
        self.assertEqual(
            (ask.title, ask.first, ask.last), ("Baguio trip", date(2027, 2, 12), date(2027, 2, 13))
        )
        said = fleur.brief(b)
        self.assertIn((("This was on Feb 12 to Feb 13. What did it cost you, cash included? I only see what reaches "
                        "your email."), "Baguio trip"), [(s.text, s.quote) for s in said])  # fmt: skip

    def test_a_planner_that_cant_be_read_changes_nothing_and_says_so(self):
        self.start()
        info = self.sheets.GOOGLESHEETS_GET_SPREADSHEET_INFO
        self.sheets.GOOGLESHEETS_GET_SPREADSHEET_INFO = lambda a: (500, {}, b"no")
        try:
            ran = self.run_once()
        finally:
            self.sheets.GOOGLESHEETS_GET_SPREADSHEET_INFO = info
        self.assertEqual(
            (ran.outcome, ran.trouble, ran.counts["planner_unread"]), ("couldnt_finish", "planner", 1)
        )
        self.assertEqual(self.looker.slices, [])
        b = self.brief()
        self.assertEqual((b.trouble, b.looked_ahead), ("planner", False))
        self.assertIn("I couldn't read your planner this morning, so I didn't look ahead.", fleur.note(b)[1])

    def test_a_look_ahead_that_fails_leaves_the_rest_of_the_run_and_the_note(self):
        self.start()
        sent = self.gmail.add(receipt(START + timedelta(hours=10)))
        self.looker = Her(fail=ReadFault("too_slow", 10, 2, 30_000))
        ran = self.run_once()
        self.assertEqual(
            (ran.outcome, ran.trouble, ran.counts["look_ahead_failed"]), ("couldnt_finish", "thinking", 1)
        )
        self.assertEqual(self.outcomes(), {sent: "logged"})
        b = self.brief()
        self.assertEqual((b.logged, b.looked_ahead, b.coming), (1, False, 0))
        self.assertIsNone(Looks(self.engine).latest())  # her site keeps no look that didn't happen
        self.assertEqual(Checkins(self.engine).waiting(), [])
        with self.engine.connect() as db:
            self.assertEqual(db.execute(select(ScheduleRow.id)).all(), [])

    def test_an_answer_changed_on_its_way_books_nothing(self):
        self.start()

        def changed(the_slice):
            looked = Her()(the_slice)
            return Looked(Answer(entries=looked.answer.entries[1:]))  # one entry left out

        ran = self.run_once(looker=changed)
        self.assertEqual((ran.outcome, ran.counts["look_ahead_rejected"]), ("couldnt_finish", 1))
        with self.engine.connect() as db:
            self.assertEqual(db.execute(select(ScheduleRow.id)).all(), [])
        self.assertFalse(self.brief().looked_ahead)

    def test_the_look_ahead_waits_when_the_days_spend_is_used(self):
        self.start()
        ran = self.run_once(dollars_a_day=1.0, task_dollars=2.0)
        self.assertEqual((ran.counts["spend_cap"], self.looker.slices), (1, []))
        self.assertFalse(self.brief().looked_ahead)
        self.assertEqual(self.brief().trouble, "spend")  # said, not left as "nothing needs you"
        self.assertIn("today's limit", fleur.note(self.brief())[1])

    def test_a_look_ahead_whose_fork_was_refused_spent_nothing(self):
        self.start()

        def refused(the_slice):
            raise NotForked("the rehearsal couldn't be forked (403)")

        ran = self.run_once(looker=refused)
        self.assertEqual((ran.outcome, ran.counts["look_ahead_failed"], ran.counts["not_forked"]),
                         ("couldnt_finish", 1, 1))  # fmt: skip
        (task,) = [d for d in Diary(self.engine).recent(30) if d.job_id == ran.job_id and d.event == "task"
                   and "entries" in d.counts]  # fmt: skip
        self.assertEqual((task.cost, "cost_unknown" in task.counts), (0, False))
        self.assertEqual(self.brief().trouble, "thinking")

    def test_only_her_dream_failing_says_so_and_not_that_her_reading_didnt_finish(self):
        said = fleur.note(Brief(day=date(2026, 12, 28), outcome="couldnt_finish", trouble="memory"))[1]
        self.assertIn("tidying my notes", said)
        self.assertNotIn("reading", said)

    def test_without_a_planner_there_is_no_look_ahead(self):
        self.start()
        self.sheets.planner = {}
        self.looker = Her()
        ran = Case.run_once(self)  # settings without a planner
        self.assertNotIn("step_look_ahead", ran.counts)
        self.assertFalse(self.brief().looked_ahead)

    def test_her_past_expenses_come_from_her_tab(self):
        self.start()
        self.gmail.add(receipt(START + timedelta(hours=10), shop="Baguio Bus Lines", pesos="750.00"))
        self.run_once()
        self.run_once(SEVEN + timedelta(days=1))
        past = self.looker.slices[-1].past
        self.assertEqual([(p.day, p.shop, p.pesos) for p in past],
                         [(date(2026, 12, 27), "Baguio Bus Lines", Decimal(750))])  # fmt: skip
        self.assertEqual(past[0].ref, "r2")
        self.assertNotIn("r2", lookahead.to_json(self.looker.slices[-1]))  # no ref of ours goes to the fork


class TheNote(WithPlanner):
    def test_every_number_comes_from_the_tables(self):
        self.start()
        for n, pesos in enumerate(("185.00", "1,240.50", "60.00")):
            self.gmail.add(receipt(START + timedelta(hours=n + 1), n=n, pesos=pesos))
        self.run_once()
        b = self.brief()
        with self.engine.connect() as db:
            logged, centavos = db.execute(
                text("SELECT count(*), sum(amount) FROM expenses WHERE state='logged'")
            ).one()
            waiting = db.execute(
                select(CheckinRow.id).where(CheckinRow.state == "waiting", CheckinRow.kind != "nudge")
            ).all()
        self.assertEqual((b.logged, b.centavos, b.asks), (logged, centavos, len(waiting)))
        title, body = fleur.note(b)
        self.assertEqual(title, "Fleur")
        self.assertIn("I logged 3 expenses since my last note, ₱1,485.50 in all.", body)
        self.assertIn("1 cost in your planner for the next two months has no budget line.", body)
        figures = {m.replace(",", "") for m in re.findall(r"\d[\d,]*(?:\.\d+)?", body)}
        self.assertEqual(figures, {"3", "1485.50", "1"})

    def test_the_next_note_counts_only_what_came_after(self):
        self.start()
        self.gmail.add(receipt(START + timedelta(hours=1), n=1))
        self.run_once()
        self.gmail.add(receipt(SEVEN + timedelta(hours=3), n=2, pesos="99.00"))
        self.run_once(SEVEN + timedelta(days=1))
        b = self.brief(date(2026, 12, 29))
        self.assertEqual((b.logged, b.centavos), (1, 9_900))

    def test_a_second_run_the_same_day_replaces_the_note_and_keeps_it_sent(self):
        self.start()
        self.run_once()
        Briefs(self.engine).claim(date(2026, 12, 28))
        Briefs(self.engine).sent(date(2026, 12, 28), 1, 0, EIGHT)
        self.gmail.add(receipt(SEVEN + timedelta(minutes=30)))
        self.run_once(SEVEN + timedelta(hours=2))
        row = Briefs(self.engine).get(date(2026, 12, 28))
        self.assertEqual((row["state"], row["logged"]), ("sent", 1))

    def test_a_run_another_job_refused_writes_no_note(self):
        from hindsent.services import logbook

        self.start()
        with logbook.held(self.path):
            ran = self.run_once()
        self.assertEqual(ran.outcome, "refused")
        self.assertIsNone(Briefs(self.engine).get(date(2026, 12, 28)))

    def test_with_no_start_the_note_says_so(self):
        ran = self.run_once()
        self.assertEqual(ran.outcome, "refused")
        self.assertIn(
            "I haven't been told where to start reading your email yet", fleur.note(self.brief())[1]
        )

    def test_the_notification_holds_no_typed_word(self):
        b = Brief(date(2026, 12, 28), logged=2, centavos=12_345, not_logged=1, looked_ahead=True, coming=4,
                  coming_named=(Coming(HOSTILE, date(2027, 1, 9), date(2027, 1, 9), 450_000, "past"),), asks=2,
                  asks_named=(Ask("c_1", "ask_after_event", HOSTILE, date(2027, 1, 1), date(2027, 1, 2)),),
                  nudge_days=3, trouble="thinking")  # fmt: skip
        _title, body = fleur.note(b)
        self.assertNotIn("Baguio", body)
        self.assertNotIn("<", body)
        self.assertLessEqual(len(body), fleur.NOTE_MAX)
        said = fleur.brief(b)
        self.assertTrue(all("Baguio" not in s.text for s in said))
        self.assertEqual([s.quote for s in said if s.quote], [HOSTILE, HOSTILE])

    def test_each_kind_of_morning(self):
        day = date(2026, 12, 28)
        cases = {
            Brief(
                day
            ): "Good morning. I logged nothing new since my last note. Nothing needs you this morning.",
            Brief(
                day, logged=1, centavos=18_500
            ): "Good morning. I logged 1 expense since my last note, ₱185 in all.",
            Brief(day, logged=2, centavos=10_000, foreign=1): (
                "Good morning. I logged 2 expenses since my last note, ₱100 in all. 1 of them was in another "
                "currency, so it isn't in that sum."
            ),
            Brief(
                day, trouble="no_run"
            ): "Good morning. I didn't get to this morning's work, so nothing is new since my last note.",
            Brief(day, nudge_days=3, asks=1): (
                "Good morning. I haven't seen a change in your sheets or heard from you in 3 days. I logged nothing "
                "new since my last note. One of my questions is waiting for you."
            ),
        }
        for b, want in cases.items():
            with self.subTest(want):
                self.assertEqual(fleur.note(b)[1], want)


class Sending(WithPlanner):
    def setUp(self):
        super().setUp()
        self.key = ec.generate_private_key(ec.SECP256R1())
        self.apple = Apple()
        PushSubscriptions(self.engine).add(PHONE, RFC["p256dh"], RFC["auth"], START)

    def send(self, at=EIGHT):
        return note.send(self.engine, push.Pusher(self.key, self.apple, lambda: at.timestamp()), at)

    def test_the_note_goes_to_each_phone_once_a_day(self):
        self.start()
        self.gmail.add(receipt(START + timedelta(hours=1)))
        self.run_once()
        outcome, counts = self.send()
        self.assertEqual((outcome, counts["pushed"]), ("done", 1))
        url, body, headers = self.apple.sent[0]
        self.assertEqual(url, PHONE)
        sent = json.loads(decrypt(body, RFC["phone_private"], RFC["auth"]))
        self.assertEqual((sent["title"], sent["body"]), fleur.note(self.brief()))
        self.assertEqual(headers["Content-Encoding"], "aes128gcm")
        self.assertEqual(self.send(EIGHT + timedelta(minutes=1)), ("refused", {"already_sent": 1}))
        self.assertEqual(len(self.apple.sent), 1)
        row = Briefs(self.engine).get(date(2026, 12, 28))
        self.assertEqual((row["state"], row["pushed"]), ("sent", 1))

    def test_with_no_run_it_sends_a_note_that_says_so(self):
        outcome, counts = self.send()
        self.assertEqual((outcome, counts["no_run"]), ("done", 1))
        sent = json.loads(decrypt(self.apple.sent[0][1], RFC["phone_private"], RFC["auth"]))
        self.assertEqual(sent["body"], "Good morning. " + fleur.TROUBLE["no_run"])

    def test_a_phone_that_has_gone_gets_no_more_notes(self):
        self.apple.statuses = [410]
        outcome, counts = self.send()
        self.assertEqual((outcome, counts["phones_gone"]), ("couldnt_finish", 1))
        self.assertEqual(PushSubscriptions(self.engine).active(), [])

    def test_the_token_names_the_push_service_and_lasts_twelve_hours(self):
        self.send()
        auth = self.apple.sent[0][2]["Authorization"]
        jwt, k = re.fullmatch(r"vapid t=([^,]+), k=(\S+)", auth).groups()
        head, claims, signature = jwt.split(".")
        claims = json.loads(push.unb64(claims))
        self.assertEqual(claims, {"aud": "https://web.push.apple.com", "exp": int(EIGHT.timestamp()) + 12 * 3600,
                                  "sub": "mailto:fleur@example.com"})  # fmt: skip
        raw = push.unb64(signature)
        der = encode_dss_signature(int.from_bytes(raw[:32], "big"), int.from_bytes(raw[32:], "big"))
        public = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), push.unb64(k))
        public.verify(
            der, f"{head}.{jwt.split('.')[1]}".encode(), ec.ECDSA(hashes.SHA256())
        )  # raises if not ours
        self.assertEqual(json.loads(push.unb64(head)), {"typ": "JWT", "alg": "ES256"})

    def test_the_encryption_is_rfc_8291s(self):
        server = ec.derive_private_key(
            int.from_bytes(push.unb64(RFC["server_private"]), "big"), ec.SECP256R1()
        )
        body = push.encrypt(RFC["plain"], push.unb64(RFC["p256dh"]), push.unb64(RFC["auth"]), push.unb64(RFC["salt"]),
                            server)  # fmt: skip
        self.assertEqual(push.b64(body), RFC["body"])

    def test_only_apples_push_service(self):
        for bad in ("http://web.push.apple.com/x", "https://web.push.apple.com.evil.example/x",
                    "https://web.push.apple.com:8443/x", "https://user@web.push.apple.com/x",
                    "https://fcm.googleapis.com/fcm/send/x", "https://web.push.apple.com/" + "x" * 1100):  # fmt: skip
            with self.subTest(bad), self.assertRaises(push.PushError):
                push.Pusher(self.key, self.apple).send(bad, RFC["p256dh"], RFC["auth"], "Fleur", "hi")
        self.assertEqual(self.apple.sent, [])


class PicksUpWhereSheLeftOff(WithPlanner):
    def test_a_run_stopped_halfway_finishes_on_the_next_run_without_logging_twice(self):
        """Killed after her rows went in and before they were marked handled: the next run settles the write, finds
        each receipt in her log, logs none again, and the note counts each once."""
        self.start()
        ids = [self.gmail.add(receipt(START + timedelta(minutes=n + 1), n=n)) for n in range(3)]
        done = LogWrites.done

        def killed(*_):
            raise KeyboardInterrupt  # as close to a kill as a test gets: nothing after it runs

        LogWrites.done = killed
        try:
            with self.assertRaises(KeyboardInterrupt):
                self.run_once()
        finally:
            LogWrites.done = done
        self.assertEqual([r[-1] for r in self.tab()], ids)  # the rows went in
        self.assertEqual(MailSeen(self.engine).known(ids), set())  # and were never marked handled
        ran = self.run_once(
            SEVEN + timedelta(minutes=20)
        )  # after the 10 minutes a sent write may still be on its way
        self.assertEqual((ran.counts["settled_done"], ran.counts.get("logged", 0)), (1, 0))
        self.assertEqual(ran.counts["already_logged"], 3)
        self.assertEqual([r[-1] for r in self.tab()], ids)
        self.assertEqual(self.brief().logged, 3)


class TheOwnersSite(WithPlanner):
    SITE = "https://fleur-test.sprites.app"

    def setUp(self):
        super().setUp()
        key = Path(self.path.parent.parent / "public.txt")
        key.write_text(push.public_key(ec.generate_private_key(ec.SECP256R1())) + "\n")
        config = owner.OwnerSettings(_env_file=None, site=self.SITE, public_key=key)
        self.client = TestClient(owner.app(config, self.path.parent.parent))
        self.page = {"Origin": self.SITE, "Sec-Fetch-Site": "same-origin", "Content-Type": "application/json"}

    def keep(self, **fields):
        today = datetime.now(UTC).astimezone(overnight.MANILA).date()
        b = Brief(today, **fields)
        Briefs(self.engine).keep(today, datetime.now(UTC), **b.fields())
        return b

    def test_the_note_for_the_add_on(self):
        self.assertEqual(self.client.get("/note.json").status_code, 404)
        b = self.keep(logged=2, centavos=50_000)
        answer = self.client.get("/note.json")
        self.assertEqual(answer.status_code, 200)
        title, body = fleur.note(b)
        self.assertEqual((answer.json()["title"], answer.json()["body"]), (title, body))
        made = datetime.now(UTC).astimezone(overnight.MANILA)
        self.assertRegex(answer.json()["prepared_at"], r"^\d{4}-\d\d-\d\d \d\d:\d\d Manila$")
        self.assertTrue(answer.json()["prepared_at"].startswith(made.strftime("%Y-%m-%d")))
        self.assertNotIn("access-control-allow-origin", answer.headers)
        self.assertEqual(answer.headers["cache-control"], "no-store")

    def test_a_typed_title_is_text_on_the_page(self):
        self.keep(looked_ahead=True, coming=1,
                  coming_named=(Coming(HOSTILE, date(2027, 1, 9), date(2027, 1, 9), None, "none"),))  # fmt: skip
        for path in ("/", "/iphone", "/panel"):
            page = self.client.get(path).text
            self.assertNotIn("<script>alert", page)
            self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt; &amp; &#x27;Baguio&#x27;", page)

    def test_only_the_add_on_may_frame_the_panel(self):
        self.assertIn("frame-ancestors chrome-extension://hedkjfhamljdmngabjnijfmipdgkbngg",
                      self.client.get("/panel").headers["content-security-policy"])  # fmt: skip
        for path in ("/", "/iphone", "/note.json", "/sw.js"):
            self.assertIn("frame-ancestors 'none'", self.client.get(path).headers["content-security-policy"])

    def test_the_iphone_app_files(self):
        for path, kind in owner.TYPES.items():
            answer = self.client.get(path)
            self.assertEqual((answer.status_code, answer.headers["content-type"]), (200, kind))
        self.assertIn('crossorigin="use-credentials"', self.client.get("/iphone").text)
        self.assertRegex(self.client.get("/iphone").text, r'data-key="[A-Za-z0-9_-]{87}"')

    def subscription(self, endpoint=PHONE, p256dh=RFC["p256dh"], auth=RFC["auth"]):
        return json.dumps(
            {"endpoint": endpoint, "expirationTime": None, "keys": {"p256dh": p256dh, "auth": auth}}
        )

    def test_a_phone_signs_up_from_her_page(self):
        answer = self.client.post("/push/subscribe", content=self.subscription(), headers=self.page)
        self.assertEqual(answer.status_code, 204)
        (phone,) = PushSubscriptions(self.engine).active()
        self.assertEqual((phone.endpoint, phone.p256dh, phone.auth), (PHONE, RFC["p256dh"], RFC["auth"]))
        self.client.post("/push/subscribe", content=self.subscription(), headers=self.page)
        self.assertEqual(PushSubscriptions(self.engine).count(), 1)  # the same phone once

    def test_anything_else_is_refused(self):
        tries = {
            "another site": (self.subscription(), self.page | {"Origin": "https://evil.example"}, 403),
            "no origin": (self.subscription(), {"Content-Type": "application/json"}, 403),
            "from another site's page": (self.subscription(), self.page | {"Sec-Fetch-Site": "cross-site"}, 403),
            "a form": (self.subscription(), self.page | {"Content-Type": "application/x-www-form-urlencoded"}, 400),
            "another push service": (self.subscription("https://fcm.googleapis.com/fcm/send/abcdefghijklmnop"),
                                     self.page, 400),
            "plain http": (self.subscription(PHONE.replace("https", "http")), self.page, 400),
            "a port": (self.subscription(PHONE.replace(".com/", ".com:8443/")), self.page, 400),
            "a wrong key": (self.subscription(p256dh=RFC["p256dh"][:-4]), self.page, 400),
            "a wrong secret": (self.subscription(auth="AAAA"), self.page, 400),
            "too big": (self.subscription(PHONE + "x" * 5000), self.page, 400),
            "not JSON": ("endpoint=x", self.page, 400),
        }  # fmt: skip
        for why, (body, headers, status) in tries.items():
            with self.subTest(why):
                self.assertEqual(self.client.post("/push/subscribe", content=body, headers=headers).status_code,
                                 status)  # fmt: skip
        self.assertEqual(PushSubscriptions(self.engine).count(), 0)

    def test_a_sixth_phone_puts_the_oldest_aside(self):
        phones = PushSubscriptions(self.engine)
        for n in range(6):
            phones.add(f"{PHONE}{n}", RFC["p256dh"].rstrip("="), RFC["auth"], START + timedelta(minutes=n))
        self.assertEqual([p.endpoint for p in phones.active()], [f"{PHONE}{n}" for n in range(1, 6)])

    def test_the_database_refuses_another_push_service(self):
        with self.assertRaises(IntegrityError), self.engine.begin() as db:
            db.execute(text("INSERT INTO push_subscriptions VALUES ('p_1', 'https://fcm.googleapis.com/fcm/send/abcdefgh',"
                            " :k, :a, '2026-12-27 00:00:00.000000', 'active', NULL, NULL)"),
                       {"k": RFC["p256dh"], "a": RFC["auth"]})  # fmt: skip


if __name__ == "__main__":
    unittest.main()
