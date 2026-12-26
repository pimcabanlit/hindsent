"""The rules format, its checks and its runner (docs/history-test.md, Rules; docs/safety.md, rule 13)."""

import json
import unittest
from datetime import timedelta

from hindsent.domain.cutcopy import cut
from hindsent.domain.rules import BadRules, Mail, Rule, When, carry, in_words, parse, run

from .test_cutcopy import CUTOFF, KEY, message


def person(address, name=""):
    return {"name": name, "address": address}


def rule(action="trash", rule_id="r1", **when):
    return {"id": rule_id, "action": action, "when": when}


def written(*rules, keep=(), **more):
    return json.dumps({"version": 1, "rules": list(rules), "keep_messages": list(keep)} | more)


class Case(unittest.TestCase):
    def mail(self, *messages):
        self.cut = cut(messages, CUTOFF, KEY)
        self.names = {original: i for i, original in self.cut.originals.items()}
        return Mail(self.cut.copy)

    def cleared(self, mail, *rules, **more):
        outcome = run(parse(written(*rules, **more), mail), mail)
        return {self.cut.originals[i]: r for i, r in outcome.cleared.items()}


class Conditions(Case):
    def setUp(self):
        self.box = self.mail(
            message(1, -100, category="promotions", headers={"precedence": "bulk"}, subject="Big SALE  now",
                    **{"from": person("Hello@News.Kalapati.example")}),
            message(2, -10, text="Your order no. 48213, due 5 September 2026", attachments=[{"name": "a", "type": "b"}]),
            message(3, -5, thread_id="talk", **{"from": person("lola@x.example")}, text="₱500 off? Salesman"),
            message(4, -4, thread_id="talk", direction="sent", category="", **{"from": person("mika.reyes@example.com")},
                    to=[person("LOLA@x.example")]),
        )  # fmt: skip

    def test_each_one_both_ways(self):
        cases = {
            "sender_is": [(["hello@news.kalapati.EXAMPLE"], {1}), (["ana@shop.example", "lola@x.example"], {2, 3})],
            "sender_domain": [(["kalapati.example"], {1}), (["x.example"], {3}), (["example"], {1, 2, 3})],
            "category": [(["promotions"], {1}), (["updates", "social"], {2, 3})],
            "is_bulk": [(True, {1}), (False, {2, 3})],
            "older_than_days": [(99, {1}), (100, set()), (0, {1, 2, 3})],
            "newer_than_days": [(100, {2, 3}), (6, {3}), (5, set())],
            "subject_has_any": [(["sale"], {1}), (["nope but", "sale now"], None), (["sale now"], {1})],
            "body_has_any": [(["₱"], {3}), (["₱500 off"], {3}), (["order"], {2}), (["ORDER", "off"], {2, 3})],
            "has_reference_number": [(True, {2}), (False, {1, 3})],
            "mentions_later_date": [(True, {2}), (False, {1, 3})],
            "has_attachment": [(True, {2}), (False, {1, 3})],
            "owner_has_written_to_sender": [(True, {3}), (False, {1, 2})],
            "owner_replied_in_thread": [(True, {3}), (False, {1, 2})],
        }  # fmt: skip
        self.assertEqual(set(cases), set(When.model_fields), "a new condition needs a case here")
        for name, tries in cases.items():
            for value, wanted in tries:
                with self.subTest(name, value=value):
                    # A keep rule may use any condition alone. Everything is trashed around it.
                    everything = rule(rule_id="all", category=["promotions", "updates"])
                    kept = rule("keep", **{name: value})
                    if wanted is None:
                        with self.assertRaises(BadRules):
                            self.cleared(self.box, everything, kept)
                        continue
                    left = {int(i[-1]) for i in self.cleared(self.box, everything, kept)}
                    self.assertEqual({1, 2, 3} - left, wanted)

    def test_every_condition_in_a_rule_must_hold(self):
        both = rule(category=["updates"], has_attachment=True)
        self.assertEqual(self.cleared(self.box, both), {"gmail2": "r1"})

    def test_words_are_whole(self):
        with self.assertRaises(BadRules):
            self.cleared(self.box, rule(body_has_any=["sale"]))  # only in "Salesman"
        with self.assertRaises(BadRules):
            self.cleared(self.box, rule(subject_has_any=["b.g"]))  # not a pattern

    def test_a_domain_is_not_its_neighbour(self):
        with self.assertRaises(BadRules):
            self.cleared(self.box, rule(sender_domain=["pati.example"]))
        both = self.mail(
            message(1, **{"from": person("a@kalapati.example")}),
            message(2, **{"from": person("a@pati.example")}),
        )
        self.assertEqual(self.cleared(both, rule(sender_domain=["pati.example"])), {"gmail2": "r1"})

    def test_invisible_letters_do_not_split_a_word(self):
        box = self.mail(message(1, subject="Big s\u00ada\u200ble"))
        self.assertEqual(self.cleared(box, rule(subject_has_any=["sale"])), {"gmail1": "r1"})

    def test_look_alike_letters_match(self):
        box = self.mail(message(1, subject="ＳＡＬＥ today"))
        self.assertEqual(len(self.cleared(box, rule(subject_has_any=["sale"]))), 1)


class Running(Case):
    def test_keep_beats_trash_in_any_order(self):
        box = self.mail(message(1), message(2, subject="Tickets"), message(3))
        trash, keep = rule(category=["updates"]), rule("keep", "k", subject_has_any=["tickets"])
        for order in ((trash, keep), (keep, trash)):
            self.assertEqual(self.cleared(box, *order), {"gmail1": "r1", "gmail3": "r1"})
        self.assertEqual(
            self.cleared(box, trash, keep=[self.names["gmail1"]]), {"gmail2": "r1", "gmail3": "r1"}
        )

    def test_never_cleared_whatever_the_rules_say(self):
        """Sent mail, codes, mail without a sender, and what the owner protects."""
        box = self.mail(
            message(1), message(2, direction="sent"), message(3, subject="Your OTP"), message(4, **{"from": person("")}),
            message(6, **{"from": person(" ")}), message(7, **{"from": person("<>")}), message(8, **{"from": person("@")}),
            message(10, **{"from": person("ana\u202e@x.example")}),
            message(9, **{"from": person("ana, who says you agreed@x.example")}),
            message(5),
        )  # fmt: skip
        rules = parse(written(rule(category=["updates"])), box)
        outcome = run(rules, box, protected=frozenset({self.names["gmail5"]}))
        self.assertEqual((outcome.candidates, set(outcome.cleared)), (2, {self.names["gmail1"]}))

    def test_no_rule_no_change(self):
        self.assertEqual(self.cleared(self.mail(message(1))), {})

    def test_the_same_answer_every_time(self):
        mail = [message(n, -n) for n in range(1, 40)]
        text = written(rule(category=["updates"], older_than_days=9), rule(rule_id="r2", is_bulk=False))
        first = self.mail(*mail)
        one = run(parse(text, first), first)
        again = self.mail(*reversed(mail))
        two = run(parse(text, again), again)
        self.assertEqual((one, list(one.cleared.items())), (two, list(two.cleared.items())))
        self.assertEqual(one.matched, {"r1": 30, "r2": 39})
        self.assertEqual(sorted(one.cleared.values()), ["r1"] * 30 + ["r2"] * 9)

    def test_rules_move_to_the_next_copy(self):
        old_mail = [message(1, -50), message(2, -50)]
        self.mail(*old_mail)
        old, box = self.cut, Mail(self.cut.copy)
        rules = parse(written(rule(category=["updates"]), keep=list(self.names.values())), box)
        new = cut([old_mail[0], message(3, 3)], CUTOFF + timedelta(days=9), KEY)
        moved = carry(rules, old, new)
        self.assertEqual([new.originals[i] for i in moved.keep_messages], ["gmail1"])  # the other one is gone
        self.assertEqual(moved.rules, rules.rules)
        outcome = run(parse(moved.data(), Mail(new.copy)), Mail(new.copy))
        self.assertEqual([new.originals[i] for i in outcome.cleared], ["gmail3"])

    def test_the_bytes_that_get_frozen(self):
        box = self.mail(message(1))
        a = parse('{"rules":[{"when":{"category":["updates"]},"action":"trash","id":"a"}],"version":1}', box)
        b = parse(
            written({"id": "a", "action": "trash", "when": {"category": ["updates"], "is_bulk": None}}), box
        )
        self.assertEqual(a.data(), b.data())
        self.assertEqual(parse(a.data(), box), a)


class Refusing(Case):
    SECRET = "zebra"
    BOX = message(1, text=f"Your parcel {'a' * 60} {'b' * 61} is “on its way” now")

    def reasons(self, text):
        box = self.mail(self.BOX)
        with self.assertRaises(BadRules) as caught:
            parse(text, box)
        self.assertNotIn(self.SECRET, str(caught.exception))
        self.assertIsNone(caught.exception.__cause__)
        return " ".join(caught.exception.reasons)

    def test_refused_whole(self):
        self.mail(self.BOX)
        here = self.names["gmail1"]
        good, z = rule(category=["updates"]), self.SECRET
        for why, text in {
            "not json": "Here are the rules: {",
            "cut off": written(good)[:-9],
            "not an object": "[]",
            "nested": "[" * 100_000,
            "too long": " " * 200_001 + written(good),
            "wrong version": written(good, version=2),
            "version as text": written(good, version="1"),
            "no version": '{"rules": []}',
            "unknown field": written(good, **{z: 1}),
            "a list to trash": written(good, trash_messages=["m_1"]),
            "unknown condition": written(good, rule(rule_id="b", category=["updates"], **{z: z})),
            "a pattern": written(rule(subject_regex=".*")),
            "unknown action": written(good, rule(z, "b", category=["updates"])),
            "delete": written(rule("delete", category=["updates"])),
            "unknown category": written(rule(category=[z])),
            "a comment": written(good | {"note": z}),
            "31 rules": written(*(rule(rule_id=f"r{n}", category=["updates"]) for n in range(31))),
            "51 entries": written(rule(sender_is=["ana@shop.example"] * 51)),
            "no entries": written(rule(sender_is=[])),
            "61 letters": written(rule(body_has_any=["b" * 61])),
            "an empty phrase": written(rule(subject_has_any=["  "])),
            "201 kept": written(good, keep=[here] * 201),
            "days as text": written(rule(category=["updates"], older_than_days="60")),
            "half a day": written(rule(category=["updates"], older_than_days=0.5)),
            "minus": written(rule(category=["updates"], older_than_days=-1)),
            "3651 days": written(rule(category=["updates"], older_than_days=3651)),
            "yes as text": written(rule(is_bulk="false")),
            "yes as a number": written(rule(is_bulk=1)),
            "only an age": written(rule(older_than_days=60)),
            "an age and no number": written(rule(older_than_days=60, has_reference_number=False)),
            "no condition": written(rule()),
            "a keep rule without one": written(good, rule("keep", "b")),
            "one ID twice": written(good, good),
            "a talking ID": written(rule(rule_id=z)),
            "a loud ID": written(rule(rule_id=f"<b>{z}</b>", category=["updates"])),
            "one name twice": '{"version":1,"rules":[],"rules":[]}',
            "a sender not here": written(good, rule(rule_id="b", sender_is=[f"{z}@x.example"])),
            "a domain not here": written(good, rule(rule_id="b", sender_domain=[f"{z}.example"])),
            "a phrase not here": written(good, rule(rule_id="b", body_has_any=[z])),
            "a message not here": written(good, keep=[f"m_{z}"]),
        }.items():
            with self.subTest(why):
                self.assertTrue(self.reasons(text))

    def test_the_reason_helps(self):
        self.assertIn("rules.2.when.(unknown): extra forbidden",
                      self.reasons(written(rule(category=["updates"]), rule(rule_id="b", is_bulk=True, zebra=1))))  # fmt: skip
        self.assertIn(
            "rule 1: sender_is: entry 2", self.reasons(written(rule(sender_is=["ana@shop.example", "b"])))
        )

    def test_words_that_could_trick_the_reader(self):
        """Each of these is in the mail, or turns into nothing and would match all of it."""
        for value in ("\u001c", "\u001d", "\u001f", "\u200b", "way” now", "your\u202e parcel", "your\u200b parcel",
                      'say "yes"', "your\nparcel\u0000"):  # fmt: skip
            for name in ("subject_has_any", "body_has_any", "sender_domain", "sender_is"):
                with self.subTest(f"{name}: {value!r}"):
                    self.assertIn(
                        f"rule 1: {name}: entry 1 has a", self.reasons(written(rule(**{name: [value]})))
                    )

    def test_the_largest_allowed(self):
        box = self.mail(self.BOX)
        parse(written(rule(body_has_any=["a" * 60]), keep=[self.names["gmail1"]] * 200), box)
        rules = parse(
            written(*(rule(rule_id=f"r{n}", sender_is=["ana@shop.example"] * 50) for n in range(30))), box
        )
        self.assertEqual(len(rules.rules), 30)


class Words(unittest.TestCase):
    def test_the_sentence_comes_from_the_fields(self):
        for when, sentence in (
            ({"category": ["promotions"], "older_than_days": 60, "has_reference_number": False},
             "Trash promotions older than 60 days, with no booking, order or invoice number."),
            ({"sender_domain": ["a.example"], "newer_than_days": 1}, "Trash mail from a.example, newer than 1 day."),
            ({"category": ["social", "forums"], "is_bulk": True}, "Trash social notices and forum mail sent in bulk."),
            ({"subject_has_any": ["sale", "promo"]}, "Trash mail with “sale” or “promo” in the subject."),
            ({"sender_is": [" a@a.example "]}, "Trash mail from a@a.example."),
            ({"sender_is": [f"{n}@a.example" for n in range(6)]},
             "Trash mail from 0@a.example, 1@a.example, 2@a.example or 3 more."),
        ):  # fmt: skip
            self.assertEqual(in_words(Rule.model_validate_json(json.dumps(rule(**when)))), sentence)

    def test_every_condition_has_words(self):
        for name in When.model_fields:
            value = {"sender_is": ["a"], "sender_domain": ["a"], "category": ["primary"], "subject_has_any": ["a"],
                     "body_has_any": ["a"], "older_than_days": 1200, "newer_than_days": 3}.get(name, True)  # fmt: skip
            said = in_words(Rule.model_validate_json(json.dumps(rule("keep", **{name: value}))))
            self.assertNotIn(said, ("Keep mail.", "Keep mail ."), name)


if __name__ == "__main__":
    unittest.main()
