"""Practice set A (docs/practice-test.md): the same seed gives the same key, and the key passes its own check."""

import json
import unittest

from practice.fleur import check
from practice.fleur.engine import SCORED, TRAPS
from practice.fleur.make import RECORD, make


class SetA(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.key, cls.facts, cls.mail = make()
        cls.rows = [json.loads(line) for line in cls.key.decode().splitlines()]

    def test_same_seed_same_key(self):
        again, _, _ = make()
        self.assertEqual(again, self.key)
        self.assertEqual(
            json.loads(RECORD.read_text()), self.facts, "run practice.fleur.make --record and commit it"
        )

    def test_the_check_finds_nothing(self):
        self.assertEqual(check.problems(self.rows), [])

    def test_every_scored_period_has_every_trap(self):
        for name in SCORED:
            traps = self.facts["by_period"][name]["traps"]
            self.assertEqual([t for t in TRAPS if t not in traps], [], name)
            self.assertGreaterEqual(
                self.facts["by_period"][name]["never_in_email"], check.MINIMUM_NO_EMAIL, name
            )

    def test_the_check_catches_a_real_address_and_a_broken_split(self):
        rows = [dict(r) for r in self.rows]
        rows[0] = {**rows[0], "email": "someone@mail.invalid"}
        split = next(r for r in rows if r["kind"] == "expense" and r["share"])
        split["share"] = "1.00"
        found = check.problems(rows)
        self.assertIn("1 addresses outside example.com, .example and .test", found)
        self.assertIn("paybacks and her share don't add up to the bill", found)

    def test_the_check_catches_a_period_without_a_trap(self):
        rows = [
            r
            for r in self.rows
            if not (r["kind"] == "trap" and r["type"] == "scam" and r["period"] == "learn2")
        ]
        self.assertIn("learn2 has no scam", check.problems(rows))

    def test_a_refund_lowers_what_a_plan_cost(self):
        vietnam = next(r for r in self.rows if r["kind"] == "plan" and r["id"] == "p20")
        # the seat fee and the day tour were refunded, and the group dinner was split
        self.assertEqual(vietnam["cost"], "42573.40")
        rows = [dict(r) for r in self.rows]
        next(r for r in rows if r["kind"] == "plan" and r["id"] == "p20")["cost"] = "46273.40"
        self.assertIn("a plan's cost isn't what its expenses add to, less refunds", check.problems(rows))

    def test_the_check_catches_a_missing_card_number(self):
        rows = [
            r
            for r in self.rows
            if not (r["kind"] == "trap" and r["type"] == "number" and r["period"] == "final")
        ]
        self.assertIn("final has no full card or account number, or no password reset", check.problems(rows))

    def test_the_check_matches_the_faults_in_the_planner_with_the_key(self):
        sheet = [r for r in self.rows if r["kind"] == "trap" and r["type"] == "sheet"]
        self.assertEqual(
            sorted((t["tab"], t["fault"]) for t in sheet),
            [("2026", "unread_price"), ("2026", "unread_price"), ("Goals", "formula_error"),
             ("Vietnam trip", "total_differs")],
        )  # fmt: skip
        left_out = [r for r in self.rows if r not in sheet or r["fault"] != "total_differs"]
        self.assertIn("a fault in the sheet that the key doesn't list", check.problems(left_out))
        rows = [dict(r) for r in self.rows]
        goals = next(i for i, r in enumerate(rows) if r["kind"] == "table" and r["tab"] == "Goals")
        rows[goals] = {
            **rows[goals],
            "rows": [
                {**g, "cells": [c.replace("[80k]", "80,000") for c in g["cells"]]}
                for g in rows[goals]["rows"]
            ],
        }
        self.assertIn("a sheet trap for a fault that isn't in the sheet", check.problems(rows))


if __name__ == "__main__":
    unittest.main()
