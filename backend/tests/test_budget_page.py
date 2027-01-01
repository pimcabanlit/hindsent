"""Her budget page (build plan, Phase 6, task 1): the month as the daily run counted it from her tab and the plan
(services/site_copy.py), kept in owner.db, and shown on her own site (services/owner.py, /budget). No network."""

import html
import re
import shutil
import tempfile
import unittest
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import func, select

from hindsent.core.settings import Settings
from hindsent.domain import fleur
from hindsent.domain.budget import Line, Plan
from hindsent.domain.logbook import LOG_HEADING
from hindsent.domain.planner import Problem
from hindsent.infrastructure.db.engine import open_db
from hindsent.infrastructure.db.owner.migrate import owner_db, upgrade_owner
from hindsent.infrastructure.db.owner.repository import KeptLine, KeptMonth, Standings
from hindsent.infrastructure.db.owner.tables import FormTokenRow
from hindsent.infrastructure.mail import Unavailable, WrongSheet
from hindsent.services import owner, site_copy

SITE = "https://fleur-test.sprites.app"
NOW = datetime(2026, 12, 27, 23, 4, tzinfo=UTC)  # Dec 28, 7:04 Manila
HOSTILE = "<script>alert(1)</script> & 'Grab'"
PLAN = Plan(
    Decimal(30_000),
    [Line("Groceries", Decimal(6_000), "Need", 3), Line("Eating out", Decimal(3_000), "Want", 4),
     Line(HOSTILE, Decimal(500), "Want", 5)],
)  # fmt: skip
DEC = 46_383  # Dec 27, 2026 as Sheets numbers a day
NOV = 46_350  # Nov 24, 2026


def row(day, pesos, line, shop="Kalapati Cafe"):
    return [day, shop, "", pesos, "PHP", pesos, line, "19b2c3d4e5f60718"]


class Case(unittest.TestCase):
    def setUp(self):
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder)
        self.path = owner_db(Settings(data_dir=folder).data_dir)
        upgrade_owner(self.path)
        self.engine = open_db(self.path)
        self.addCleanup(self.engine.dispose)
        self.standings = Standings(self.engine)
        config = owner.OwnerSettings(_env_file=None, site=SITE, public_key=folder / "none.txt")
        self.client = TestClient(owner.app(config, folder), follow_redirects=False)

    def count(self, rows, plan=PLAN, at=NOW):
        return site_copy.step(self.engine, lambda: [list(LOG_HEADING), *rows], plan, at, "j_1")


class TheCount(Case):
    def test_each_line_is_counted_from_her_tab_with_no_line_apart(self):
        counts = self.count([
            row(DEC, 185.0, "Eating out"), row(DEC - 1, "2,450.50", "groceries "),  # the owner's own typing
            row("2026-12-02", 99, "Gifts"), row(NOV, 5_000, "Groceries"), [], ["", "", "", "", "", "", "", ""],
        ])  # fmt: skip
        self.assertEqual(counts, {"standing_kept": 1, "standing_lines": 3, "standing_problems": 0})
        kept = self.standings.get(date(2026, 12, 1))
        self.assertEqual((kept.verdict, kept.pay, kept.no_line, kept.problems, kept.job_id),
                         ("over", 3_000_000, 9_900, 0, "j_1"))  # fmt: skip
        self.assertEqual(
            kept.lines,
            (KeptLine("Groceries", 600_000, 245_050), KeptLine("Eating out", 300_000, 18_500),
             KeptLine(HOSTILE, 50_000, 0)),
        )  # fmt: skip

    def test_a_cell_it_cant_read_makes_the_month_unsure_and_keeps_no_line(self):
        for bad in (row("Dec 27", 185, "Eating out"), row(DEC, "about 200", "Eating out"), row(DEC, "", "Eating out"),
                    row(DEC + 0.5, 185, "Eating out"), row(True, 185, "Eating out"), row(DEC, True, "Eating out")):  # fmt: skip
            with self.subTest(bad=bad):
                self.assertEqual(self.count([row(DEC, 185, "Eating out"), bad])["standing_problems"], 1)
                kept = self.standings.get(date(2026, 12, 1))
                self.assertEqual((kept.verdict, kept.lines), ("unsure", ()))

    def test_a_plan_read_in_part_or_with_no_line_is_unsure(self):
        part = Plan(PLAN.pay, PLAN.lines, [Problem("Budget", "B4", "unread_amount", "3k")])
        self.count([], part)
        self.assertEqual(self.standings.get(date(2026, 12, 1)).verdict, "unsure")
        self.count([], Plan(PLAN.pay, []))
        self.assertEqual(self.standings.get(date(2026, 12, 1)).verdict, "unsure")
        alike = Plan(
            None, [Line("L" * 80 + "a", Decimal(1), "Want", 2), Line("L" * 80 + "b", Decimal(1), "Want", 3)]
        )
        self.count([], alike)
        self.assertEqual(self.standings.get(date(2026, 12, 1)).verdict, "unsure")
        self.count([], Plan(None, [Line("Rent\x00", Decimal(1), "Need", 2)]))  # SQLite would refuse it
        self.assertEqual(self.standings.get(date(2026, 12, 1)).verdict, "unsure")

    def test_her_tab_out_of_reach_changes_nothing(self):
        self.count([row(DEC, 185.0, "Eating out")])
        before = self.standings.get(date(2026, 12, 1))
        for fault in (Unavailable("down"), WrongSheet("no heading")):

            def fails(fault=fault):
                raise fault

            with self.subTest(fault=type(fault).__name__):
                counts = site_copy.step(self.engine, fails, PLAN, NOW, "j_2")
                self.assertEqual(counts["standing_unread"], 1)
                self.assertEqual(self.standings.get(date(2026, 12, 1)), before)

    def test_each_month_is_kept_and_a_new_count_replaces_its_own(self):
        self.count([row(NOV, 100, "Groceries")], at=datetime(2026, 11, 29, 23, tzinfo=UTC))
        self.count([row(DEC, 185, "Eating out")])
        self.count([row(DEC, 185, "Eating out"), row(DEC, 15, "Eating out")])
        self.assertEqual(self.standings.months(), [date(2026, 12, 1), date(2026, 11, 1)])
        self.assertEqual(self.standings.get(date(2026, 12, 1)).lines[1].spent, 20_000)
        self.assertEqual(self.standings.get(date(2026, 11, 1)).lines[0].spent, 10_000)

    def test_a_time_needs_a_zone(self):
        with self.assertRaises(ValueError):
            self.count([], at=NOW.replace(tzinfo=None))
        with self.assertRaises(ValueError):
            self.standings.keep(
                KeptMonth(date(2026, 12, 1), NOW.replace(tzinfo=None), None, "in_budget", None, 0, 0, ())
            )


class ThePage(Case):
    def page(self, path="/budget", **headers):
        answer = self.client.get(path, headers=headers)
        return answer, answer.text

    def test_before_any_count_it_says_when_she_counts(self):
        answer, page = self.page()
        self.assertEqual(answer.status_code, 200)
        self.assertIn(html.escape(fleur.BUDGET_NONE), page)
        self.assertEqual(len(re.findall(r"<h1>", page)), 1)
        self.assertIn('<span aria-current="page">Your budget</span>', page)
        self.assertIn('<a href="/memory" title="What I remember">What I remember</a>', page)  # among the pages at the top

    def test_the_month_with_each_line_what_it_left_and_when_it_was_counted(self):
        self.count([row(DEC, 185.0, "Eating out"), row(DEC, 6_250, "Groceries"), row(DEC, 99, "Gifts")])
        _, page = self.page()
        self.assertIn('<h2 id="month">December 2026</h2>', page)
        self.assertIn("December is over budget on 1 line, and on spending with no line.", page)
        self.assertIn("I counted December on Dec 28 at 7:04 AM, from your sheet as it was then.", page)
        self.assertIn('<tr class="over"><th scope="row">Groceries</th><td data-label="A month">₱6,000</td><td data-label="Spent">₱6,250</td><td data-label="Left">₱250 over</td>',
                      page)  # fmt: skip
        self.assertIn(
            '<th scope="row">Eating out</th><td data-label="A month">₱3,000</td><td data-label="Spent">₱185</td><td data-label="Left">₱2,815</td>',
            page,
        )
        self.assertIn(
            '<th scope="row">No line</th><td data-label="A month"></td><td data-label="Spent">₱99</td>', page
        )
        self.assertIn("Your lines take ₱9,500 a month of your ₱30,000 pay.", page)
        self.assertNotIn("<script>", page)  # a line's name is the owner's words, shown as text
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt; &amp; &#x27;Grab&#x27;", page)

    def test_in_budget_and_unsure_are_said_plainly(self):
        self.count([row(DEC, 185.0, "Eating out")])
        self.assertIn("December is in budget so far.", self.page()[1])
        self.count([row("someday", 185.0, "Eating out")])
        _, page = self.page()
        self.assertIn(html.escape(fleur.UNSURE), page)
        self.assertNotIn("<table>", page)

    def test_another_month_by_its_address(self):
        self.count([row(NOV, 100, "Groceries")], at=datetime(2026, 11, 29, 23, tzinfo=UTC))
        self.count([row(DEC, 185, "Eating out")])
        _, page = self.page()
        self.assertIn('<a href="/budget?month=2026-11">November 2026</a>', page)
        _, page = self.page("/budget?month=2026-11")
        self.assertIn("November is in budget so far.", page)
        self.assertIn('<a href="/budget?month=2026-12">December 2026</a>', page)
        self.assertIn(fleur.BUDGET_NOT_KEPT, self.page("/budget?month=2025-01")[1])
        for bad in ("2026-13", "2026-1", "26-11", "2026-11-01", "<b>"):
            with self.subTest(bad=bad):
                self.assertEqual(self.client.get("/budget", params={"month": bad}).status_code, 404)

    def test_the_latest_month_counted_shows_until_this_one_is(self):
        self.count([row(NOV, 100, "Groceries")], at=datetime(2026, 11, 29, 23, tzinfo=UTC))
        self.assertIn('<h2 id="month">November 2026</h2>', self.page()[1])

    def test_it_holds_only_her_own_script_no_form_and_sits_in_no_frame(self):
        self.count([row(DEC, 185.0, "Eating out")])
        answer, page = self.page()
        self.assertEqual(answer.headers["content-security-policy"], owner.MEMORY)
        self.assertEqual(answer.headers["cache-control"], "no-store")
        self.assertEqual(
            re.findall(r"<script[^>]*>", page), [f'<script src="{owner.asset("/site.js")}">']
        )  # her site's own script alone, which folds her side column
        self.assertNotIn("<form", page)
        with self.engine.connect() as db:
            self.assertEqual(db.execute(select(func.count()).select_from(FormTokenRow)).scalar(), 0)
        self.assertEqual(self.client.get("/site.css").headers["content-type"], "text/css; charset=utf-8")

    def test_another_site_loading_it_as_an_image_or_frame_is_refused(self):
        for dest in ("image", "iframe", "script"):
            with self.subTest(dest=dest):
                self.assertEqual(self.page(**{"Sec-Fetch-Dest": dest})[0].status_code, 403)

    def test_her_other_pages_link_here(self):
        self.assertIn('<a href="/budget">Your budget</a>', self.client.get("/memory").text)
        self.assertIn('<a href="/budget">Your budget</a>', self.client.get("/").text)


if __name__ == "__main__":
    unittest.main()
