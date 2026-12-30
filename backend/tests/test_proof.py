"""The diary's proof (build plan, Phase 8, task 6): who approved what, which rule applied, and what was refused. Done
when: a refused call shows in the diary with its reason.

- The owner's yes and not now each have a line, written in the same step as the answer: a yes names the proposal, the
  approval and the fingerprint, under the job that applies it, so its page follows it from the yes to the sheet. A yes
  or a not now that comes too late is refused, with why.
- A call Fly or a service refused says why, in a word of ours read from Fly's own words, never the answer itself; a
  call her limits held back has its own line, not counted as a call made; a form her site refused says which, and why.
- Her site's proof page shows only these, each with her words for why and the safety rule it comes from, whose names
  are docs/safety.md's own.

Against a fake Sheets and fake gateways, with invented lines. No network."""

import ast
import html
import re
from datetime import timedelta
from pathlib import Path

from hindsent.core.settings import LimitSettings
from hindsent.domain import fleur
from hindsent.infrastructure.db.owner.repository import Diary, DiaryLine, job
from hindsent.infrastructure.mail import LogWriter, PlanWriter, SheetSettings
from hindsent.services import limits, owner, trace, worker
from hindsent.services.trace import Tracer

from .fake_sheets import BUDGET
from .test_changes_page import TAB, Site
from .test_trace import SEVEN, Case

ROOT = Path(__file__).resolve().parents[2]
APP = ROOT / "backend" / "hindsent"
WORDS = re.compile(r"[a-z][a-z_]*")


def lines(engine, event=None):
    return [line for line in reversed(Diary(engine).recent(5_000)) if event is None or line.event == event]


class TheRules(Case):
    """Her words for each rule are docs/safety.md's names for it, and every reason a line can hold has her words."""

    def test_each_rule_is_named_as_safety_md_names_it(self):
        named = dict(
            re.findall(
                r"^\| (\d+) \| \*\*(.+?)\*\* \|", (ROOT / "docs" / "safety.md").read_text(), re.MULTILINE
            )
        )
        for number, name in fleur.SAFETY_RULES.items():
            self.assertEqual(named.get(str(number)), name, number)

    def test_every_rule_a_reason_names_is_one_the_page_can_say(self):
        """A reason naming a rule with no words would stop the diary and the proof page from showing at all."""
        rules = {
            r for _, r in (*fleur.DIARY_WHY.values(), fleur.DIARY_YES, fleur.DIARY_HANDED_IN) if r is not None
        }
        self.assertEqual(rules - set(fleur.SAFETY_RULES), set())
        self.assertIn(
            "Safety rule 21",
            fleur.diary_said_why(*fleur.diary_why("edit", {"why_x": 1}, "couldnt_finish")[0]),
        )

    def test_every_word_the_worker_ends_a_job_with_has_her_words(self):
        tree = ast.parse((APP / "services" / "apply.py").read_text())
        said = set()
        for node in ast.walk(tree):
            kind = getattr(node.func, "id", None) if isinstance(node, ast.Call) else None
            if kind in ("Refused", "Result"):
                word = (
                    node.args[0 if kind == "Refused" else 1] if len(node.args) > (kind == "Result") else None
                )
                if isinstance(word, ast.Constant) and isinstance(word.value, str):  # else a fault's kind
                    said.add(word.value)
        said -= {"unknown"}  # an approval owner.db doesn't have: the job names nothing it could be about
        self.assertGreater(len(said), 8)
        for word in sorted(said):
            self.assertIn(f"why_{word}", fleur.DIARY_WHY, word)
        self.assertIn("why_crashed", fleur.DIARY_WHY)  # services/worker.py, for a job a crash left

    def test_every_word_of_fly_and_her_site_and_her_limits_has_her_words(self):
        for _, why in trace.FLY_SAYS:
            self.assertIn(f"why_{why}", fleur.DIARY_WHY)
        site = (APP / "services" / "owner.py").read_text()
        for why in set(re.findall(r'refused(?:_form)?\([^)]*"([a-z_]+)"\)', site)):
            self.assertIn(f"why_{why}", fleur.DIARY_WHY, why)
        for count, _ in fleur.LIMITS_STOPPED:
            self.assertIn(count, fleur.DIARY_WHY)
        for name in (
            "why_service",
            "why_used",
            "why_answered",
            "why_composio_day_cap",
            "why_pinecone_day_cap",
        ):
            self.assertIn(name, fleur.DIARY_WHY)

    def test_each_reason_is_one_the_proof_page_finds(self):
        names = fleur.DIARY_WHY_NAMES
        for name in fleur.DIARY_WHY:
            self.assertTrue(any(Path(name).match(g) for g in names), name)

    def test_her_words_for_a_run_that_was_held_back(self):
        said = fleur.diary_why("wake_up", {"paused": 1, "held_code": 2, "busy": 0}, "couldnt_finish")
        self.assertEqual([r for _, r in said], [20, 14])
        self.assertEqual(fleur.diary_said_why(*said[0]),
                         "You paused me, so I did no more. Safety rule 20: Spending stops at a limit.")  # fmt: skip
        self.assertEqual(
            fleur.diary_why("tool_call", {"tool_hand_in": 1, "on_fork": 1, "step": 2}, "refused"),
            [fleur.DIARY_HANDED_IN],
        )
        stopped = fleur.diary_why("apply", {"why_mail_error": 1}, "couldnt_finish")
        self.assertEqual(stopped, [("It stopped on mail_error, so I changed nothing more.", 21)])


class RefusedCalls(Case):
    """A call refused by Fly or by a service says why, and only in our words."""

    def test_fly_s_own_words_become_ours(self):
        answers = {
            "GMAIL_SEND_EMAIL": (403, b'{"error":"endpoint is not in allowed list"}', "why_not_on_list"),
            "GMAIL_GET_PROFILE": (403, b"sprite is missing required labels: ct-main", "why_wrong_label"),
            "GMAIL_X": (400, b'{"error":"path traversal detected"} kalapati', "why_traversal"),
            "GMAIL_FETCH_EMAILS": (
                200,
                b'{"successful": false, "error": "kalapati@example.com"}',
                "why_service",
            ),
            "GOOGLESHEETS_BATCH_GET": (404, b'{"error":"not found: kalapati"}', "why_service"),
        }
        send = self.tracer.composio(lambda action, body: (answers[action][0], {}, answers[action][1]))
        for action in answers:
            send(action, b"{}")
        made = self.lines("tool_call")
        self.assertEqual([line.outcome for line in made], ["refused"] * 5)
        self.assertEqual([[k for k in line.counts if k.startswith("why_")] for line in made],
                         [[why] for _, _, why in answers.values()])  # fmt: skip
        self.assertNotIn("kalapati", self.stored())
        self.assertEqual(
            fleur.diary_why("tool_call", made[0].counts, "refused")[0][1], 6
        )  # Fly's list: no money moves, nothing is sent

    def test_a_call_that_went_through_or_couldnt_finish_has_no_reason(self):
        send = self.tracer.composio(lambda a, b: {"A": (200, {}, b'{"successful": true}'),
                                                   "B": (429, {}, b"not in allowed list")}[a])  # fmt: skip
        send("A", b"")
        send("B", b"")
        self.assertEqual([line.outcome for line in self.lines()], ["done", "couldnt_finish"])
        self.assertFalse(any(k.startswith("why_") for line in self.lines() for k in line.counts))

    def test_pinecone_refused_by_fly(self):
        send = self.tracer.pinecone(lambda path, kind, body: (403, {}, b"endpoint is not in allowed list"))
        send("/records/namespaces/x/delete", "application/json", b"{}")
        line = self.lines()[0]
        self.assertEqual((line.outcome, line.counts.get("why_not_on_list")), ("refused", 1))
        self.assertIn("tool_pinecone_delete", line.counts)

    def test_a_call_her_limits_held_back_has_its_own_line_and_isnt_counted_as_made(self):
        caps = LimitSettings(_env_file=None, composio_a_day=10, pinecone_a_day=10)
        allowance = limits.Allowance(self.engine, caps, lambda: SEVEN)
        mail = allowance.composio(self.tracer.composio(lambda a, b: (200, {}, b'{"successful": true}')))
        memory = allowance.pinecone(self.tracer.pinecone(lambda p, k, b: (200, {}, b"{}")))
        with job("j_capped", "automation"):
            for _ in range(10):
                mail("GMAIL_FETCH_EMAILS", b"{}")
                memory("/records/namespaces/x/search", "application/json", b"{}")
            with self.assertRaises(limits.ComposioDayCap):
                mail("GOOGLESHEETS_BATCH_GET", b"{}")
            with self.assertRaises(limits.PineconeDayCap):
                memory("/records/namespaces/x/upsert", "application/x-ndjson", b"")
        held = self.lines("refusal")
        self.assertEqual(
            [(line.counts, line.outcome, line.job_id, line.started_by) for line in held],
            [({"tool_sheets_batch_get": 1, "why_composio_day_cap": 1}, "refused", "j_capped", "automation"),
             ({"tool_pinecone_upsert": 1, "why_pinecone_day_cap": 1}, "refused", "j_capped", "automation")],
        )  # fmt: skip
        used = limits.use(self.engine, SEVEN)
        self.assertEqual(
            (used.composio_today, used.pinecone_today), (10, 10)
        )  # the held ones aren't calls made
        self.assertEqual(fleur.diary_why("refusal", held[0].counts, "refused")[0][1], 20)


class Answers(Site):
    """The owner's yes and not now, each with its line in the same step, and what the worker did with each."""

    def test_a_yes_names_what_was_approved_under_the_job_that_applies_it(self):
        p = self.propose()
        traced = Tracer(self.engine).composio(self.sheets.send)  # as the worker's gateway is, on the Sprite
        settings = SheetSettings(
            _env_file=None, connector="custom_api/x", account_id="ca_s", user_id="u", budget_id=BUDGET
        )
        self.writers = worker.Writers(lambda: PlanWriter(settings, traced, self.sheets.slept.append),
                                      lambda: LogWriter(settings, traced, self.sheets.slept.append))  # fmt: skip
        yes = self.book.approve(p.id, p.fingerprint, self.now)
        self.look()
        made = lines(self.engine)
        approval = next(line for line in made if line.event == "approval")
        applied = next(line for line in made if line.event == "apply")
        apply_job = applied.job_id
        self.assertEqual(
            (approval.outcome, approval.started_by, approval.job_id, approval.ids, approval.counts),
            ("done", "owner", apply_job, [p.id, yes, p.fingerprint], {"cells": 1}),
        )
        self.assertEqual(
            (applied.outcome, applied.ids, applied.counts["why_applied"]), ("done", [yes, p.id], 1)
        )
        # the job's own page follows it from the yes, through each call to Sheets, to the cells written
        run = Diary(self.engine).of_job(apply_job)
        self.assertEqual(run[0].event, "approval")
        self.assertEqual(run[-1].event, "apply")
        self.assertTrue(all(line.event == "tool_call" for line in run[1:-1]) and len(run) > 2)
        page = self.page(f"/diary/run?job={apply_job}").text
        self.assertIn(fleur.diary_said_why(*fleur.DIARY_YES).split(":")[0], page)
        self.assertIn(html_of(fleur.diary_rule(7)), page)

    def test_a_yes_or_a_not_now_too_late_is_refused_with_why(self):
        p = self.propose()
        self.assertIsNone(self.book.approve(p.id, "0" * 64, self.now))  # a fingerprint not shown
        self.assertIsNotNone(self.book.approve(p.id, p.fingerprint, self.now))
        self.assertIsNone(self.book.approve(p.id, p.fingerprint, self.now))  # the same yes again
        self.assertFalse(self.book.decline(p.id, p.fingerprint, self.now))  # answered already
        self.assertIsNone(self.book.approve("pr_" + "0" * 20, p.fingerprint, self.now))  # owner.db has none
        made = [(line.event, line.outcome, line.counts, line.ids) for line in lines(self.engine)]
        self.assertEqual(made, [
            ("approval", "refused", {"why_changed": 1}, [p.id]),
            ("approval", "done", {"cells": 1}, made[1][3]),
            ("approval", "refused", {"why_used": 1}, [p.id]),
            ("decline", "refused", {"why_answered": 1}, [p.id]),
            ("approval", "refused", {"why_changed": 1}, []),
        ])  # fmt: skip

    def test_a_not_now_has_its_line(self):
        p = self.propose()
        self.assertTrue(self.book.decline(p.id, p.fingerprint, self.now))
        line = lines(self.engine, "decline")[0]
        self.assertEqual((line.outcome, line.started_by, line.ids, line.counts), ("done", "owner", [p.id],
                                                                                  {"cells": 1}))  # fmt: skip

    def test_a_cell_changed_after_the_yes_is_refused_with_why(self):
        p = self.propose()
        yes = self.book.approve(p.id, p.fingerprint, self.now)
        self.sheets.tabs[TAB][3][1] = 3100  # the owner changed the cell after the yes
        self.look()
        applied = lines(self.engine, "apply")[0]
        self.assertEqual(
            (applied.outcome, applied.counts["why_changed"], applied.ids), ("refused", 1, [yes, p.id])
        )
        page = self.page("/diary/proof").text
        said = fleur.DIARY_WHY["why_changed"][0]
        self.assertIn(html_of(said), page)
        self.assertIn(html_of(fleur.diary_rule(7)), page)


class RefusedForms(Site):
    """A form her site refused has a line: which form, why, and nothing it carried."""

    def test_each_refusal_names_the_form_and_why(self):
        p = self.propose()
        fields = {"token": self.token(), "proposal": p.id, "fingerprint": p.fingerprint}
        elsewhere = {**self.form, "Origin": "https://kalapati.example"}
        self.assertEqual(self.post("/changes/approve", fields, elsewhere).status_code, 403)
        self.assertEqual(self.post("/changes/approve", {**fields, "extra": "kalapati"}).status_code, 400)
        self.assertEqual(self.post("/changes/decline", {**fields, "token": "x" * 43}).status_code, 403)
        sent = self.client.post("/push/subscribe", content=b"{}", headers={"Origin": "https://kalapati.example",
                                                                         "Content-Type": "application/json"})  # fmt: skip
        self.assertEqual(sent.status_code, 403)
        made = [
            (line.counts, line.started_by, line.job_id, line.ids) for line in lines(self.engine, "refusal")
        ]
        self.assertEqual(made, [
            ({"form_changes_approve": 1, "why_not_her_page": 1}, "browser", None, []),
            ({"form_changes_approve": 1, "why_not_a_form": 1}, "browser", None, []),
            ({"form_changes_decline": 1, "why_stale": 1}, "browser", None, []),
            ({"form_push_subscribe": 1, "why_not_her_page": 1}, "browser", None, []),
        ])  # fmt: skip
        self.assertEqual(self.book.get(p.id).state, "waiting")  # and nothing changed
        self.assertNotIn("kalapati", str(Diary(self.engine).stored(0, 1000)))

    def test_at_most_a_days_worth_are_kept(self):
        elsewhere = {**self.form, "Origin": "https://elsewhere.example"}
        for _ in range(owner.REFUSED_FORMS_A_DAY + 5):
            self.assertEqual(self.post("/limits/pause", {"token": "x"}, elsewhere).status_code, 403)
        self.assertEqual(len(lines(self.engine, "refusal")), owner.REFUSED_FORMS_A_DAY)


class ProofPage(Site):
    """Her site's page of only what was approved, declined, refused or held back, each with why and its rule."""

    def test_it_shows_only_those_each_with_why_and_its_rule(self):
        diary, at = Diary(self.engine), self.now - timedelta(minutes=5)
        ordinary = DiaryLine(at=at, event="tool_call", started_by="automation", job_id="j_run",
                             counts={"tool_gmail_fetch_emails": 1, "ms": 3}, outcome="done")  # fmt: skip
        refused = DiaryLine(at=at, event="tool_call", started_by="automation", job_id="j_run",
                            counts={"tool_gmail_send_email": 1, "status": 403, "why_not_on_list": 1},
                            outcome="refused")  # fmt: skip
        held = DiaryLine(at=at, event="wake_up", started_by="automation", job_id="j_run",
                         counts={"paused": 1}, outcome="refused")  # fmt: skip
        question = DiaryLine(at=at, event="checkin", started_by="automation", job_id="j_run",
                             counts={"nudge": 1}, ids=["c_" + "1" * 20], outcome="asked")  # fmt: skip
        for line in (ordinary, refused, held, question):
            diary.write(line)
        p = self.propose()
        self.book.decline(p.id, p.fingerprint, self.now)
        page = self.page("/diary/proof").text
        self.assertIn(fleur.DIARY_PROOF_TITLE, page)
        self.assertIn(html_of(fleur.DIARY_WHY["why_not_on_list"][0]), page)
        self.assertIn(html_of(fleur.diary_rule(6)), page)
        self.assertIn(html_of(fleur.DIARY_WHY["paused"][0]), page)
        self.assertIn(html_of(fleur.diary_rule(20)), page)
        self.assertIn("Your not now", page)
        self.assertNotIn("gmail_fetch_emails", page)  # a call that went through isn't proof of anything
        self.assertNotIn("A question for you", page)
        # the page's own parts, past her side column's runs
        own = page.partition('<main class="memory" id="page">')[2]
        self.assertEqual(own.count('href="/diary/run?job=j_run"'), 2)  # the refused call links to its run
        self.assertEqual(self.client.get("/diary/proof?page=2").status_code, 404)
        self.assertEqual(self.client.get("/diary/proof?page=x").status_code, 404)
        loaded = self.client.get("/diary/proof", headers={"Sec-Fetch-Dest": "image"})
        self.assertEqual(loaded.status_code, 403)
        # her diary links to it, and says why on its own lines too
        diary_page = self.page("/diary").text
        self.assertIn('href="/diary/proof"', diary_page)
        self.assertIn(html_of(fleur.DIARY_WHY["paused"][0]), diary_page)

    def test_before_anything_it_says_so(self):
        self.assertIn(fleur.DIARY_PROOF_EMPTY, self.page("/diary/proof").text)

    def test_the_scan_finds_none_of_the_owners_words_in_these_lines(self):
        p = self.propose()  # a line's name holds a script and an ampersand
        yes = self.book.approve(p.id, p.fingerprint, self.now)
        self.look()
        self.post("/changes/undo", {"token": "x" * 43, "approval": yes})
        self.assertTrue(trace.scan(self.engine).clean)


def html_of(text: str) -> str:
    return html.escape(text)
