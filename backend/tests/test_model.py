"""The model module: its limits, its faults, and what it may ask Claude for (docs/safety.md, rules 2, 13, 20 and 21)."""

import copy
import unittest

from pydantic import BaseModel, ConfigDict

from hindsent.core.settings import ModelSettings, price_of
from hindsent.infrastructure.model import GATEWAY, ModelFault, Tool, ToolRefused, attempt, client

from .fake_claude import FakeClaude, answer, calls, says

THINKING = {"type": "thinking", "thinking": "", "signature": "sig-1"}


class Look(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    words: str


class Hand(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    rules: list[str]


def look(given: Look) -> str:
    return f"found: {given.words}"


def hand(given: Hand) -> list[str]:
    if "bad" in given.rules:
        raise ToolRefused("rule 1: not in this mailbox")
    return given.rules


TOOLS = (Tool("look", "Looks.", Look, look), Tool("hand_in", "Ends.", Hand, hand, ends=True))
DONE = answer(calls("hand_in", {"rules": ["a"]}))


class Case(unittest.TestCase):
    def go(self, *answers, tools=TOOLS, clock=None, **settings):
        self.fake = FakeClaude(*answers)
        more = {"clock": clock} if clock else {}
        return attempt(
            self.fake.client, ModelSettings(**settings), "Be Fleur.", "Here is the mail.", tools, **more
        )

    def fault(self, *answers, **more):
        with self.assertRaises(ModelFault) as caught:
            self.go(*answers, **more)
        return caught.exception


class Working(Case):
    def test_it_runs_our_tools_until_one_ends_it(self):
        result, used = self.go(answer(THINKING, says("Looking."), calls("look", {"words": "sale"})), DONE)
        self.assertEqual((result, used.steps, used.models), (["a"], 2, ["claude-opus-5-6"]))
        first, second = (r["messages"] for r in self.fake.requests)
        self.assertEqual(second[: len(first)], first)  # nothing said earlier is ever changed
        self.assertEqual([b["type"] for b in second[1]["content"]], ["thinking", "text", "tool_use"])
        self.assertEqual(second[1]["content"][0]["signature"], "sig-1")
        self.assertEqual(second[2]["content"][0]["content"], "found: sale")

    def test_two_tools_at_once(self):
        both = answer(calls("look", {"words": "a"}, "t1"), calls("look", {"words": "b"}, "t2"))
        self.go(both, DONE)
        self.assertEqual(
            [r["tool_use_id"] for r in self.fake.requests[1]["messages"][2]["content"]], ["t1", "t2"]
        )

    def test_bad_input_goes_back_and_never_runs(self):
        for given, why in (
            ({"words": 5}, "words: string type"), ({}, "words: missing"), ({"words": "a", "zebra": 1}, "(unknown): extra forbidden"),
        ):  # fmt: skip
            _, used = self.go(answer(calls("look", given)), DONE)
            sent = self.fake.requests[1]["messages"][2]["content"][0]
            self.assertTrue(sent["is_error"])
            self.assertIn(why, sent["content"])
            self.assertNotIn("zebra", sent["content"])
            self.assertEqual(used.refused_input, 1)
        self.go(answer(calls("delete_mail", {})), DONE)
        self.assertEqual(
            self.fake.requests[1]["messages"][2]["content"][0]["content"], "There is no such tool."
        )

    def test_a_refused_ending_is_no_ending(self):
        result, used = self.go(answer(calls("hand_in", {"rules": ["bad"]})), DONE)
        self.assertEqual((result, used.steps), (["a"], 2))

    def test_talk_is_no_ending(self):
        result, _ = self.go(answer(says("All done!"), stop="end_turn"), DONE)
        self.assertEqual(result, ["a"])
        self.assertIn("hand_in", self.fake.requests[1]["messages"][-1]["content"])

    def test_a_long_result_is_cut(self):
        long = Tool("look", "Looks.", Look, lambda _: "x" * 5_000)
        self.go(answer(calls("look", {"words": "a"})), DONE, tools=(long, TOOLS[1]), result_chars_max=1_000)
        text = self.fake.requests[1]["messages"][2]["content"][0]["content"]
        self.assertTrue(text.startswith("x" * 1_000 + "\n(cut off"))
        self.assertLess(len(text), 1_100)

    def test_it_needs_a_way_to_end(self):
        for tools in (TOOLS[:1], (TOOLS[1], TOOLS[1])):
            with self.assertRaises(ValueError):
                self.go(DONE, tools=tools)


class Faults(Case):
    """Each is an error, never an empty answer."""

    def test_every_way_an_answer_can_go_wrong(self):
        ending = calls("hand_in", {"rules": []})
        for stop, reason in {
            "refusal": "refused", "max_tokens": "cut_off", "model_context_window_exceeded": "cut_off",
            "schema_enforcement_failed": "no_answer", "pause_turn": "no_answer", "server_timeout": "no_answer",
            "something_new": "no_answer", "BROKEN": "no_answer",
        }.items():  # fmt: skip
            fault = self.fault(answer(ending, stop=stop))  # even with a whole call in it, nothing runs
            self.assertEqual(fault.reason, reason, stop)
        self.assertEqual(self.fault(answer(says("hm"))).reason, "no_answer")

    def test_what_a_failed_answer_cost_is_kept(self):
        fault = self.fault(answer(says("no"), stop="refusal", new=1_000_000, out=0))
        self.assertAlmostEqual(fault.used.dollars, 4.0)
        self.assertFalse(fault.used.last_step_uncounted)
        self.assertTrue(self.fault(answer(says("a"), stop="BROKEN")).used.last_step_uncounted)

    def test_a_failed_request(self):
        for status, reason in ((400, "rejected"), (403, "rejected"), (429, "unavailable"), (500, "unavailable"),
                               (529, "unavailable")):  # fmt: skip
            fault = self.fault(status)
            self.assertEqual(fault.reason, reason, status)
            self.assertNotIn("zebra", repr(fault))
            self.assertIsNone(fault.__cause__)


class Limits(Case):
    LOOKING = answer(calls("look", {"words": "sale"}))

    def test_steps(self):
        fault = self.fault(self.LOOKING, steps_max=3)
        self.assertEqual((fault.reason, fault.used.steps, len(self.fake.requests)), ("too_many_steps", 3, 3))
        self.assertEqual(
            self.fault(answer(says("hi"), stop="end_turn"), steps_max=2).reason, "too_many_steps"
        )

    def test_the_length_of_the_conversation(self):
        fault = self.fault(
            answer(calls("look", {"words": "a"}), new=0, saved=600, cached=300, out=200),
            prompt_tokens_max=1_000,
        )
        self.assertEqual((fault.reason, fault.used.steps), ("too_long", 1))
        fault = self.fault(
            self.LOOKING, tools=(Tool("look", "x" * 3_000, Look, look), TOOLS[1]), prompt_tokens_max=1_000
        )
        self.assertEqual((fault.reason, fault.used.steps), ("too_long", 0))  # stopped before it is sent

    def test_money(self):
        """Never more than the limit, even if the next answer is as long as it may be."""
        fault = self.fault(answer(calls("look", {"words": "a"}), new=100_000, out=20_000), dollars_max=1.0)
        self.assertEqual((fault.reason, fault.used.steps), ("too_expensive", 1))
        self.assertAlmostEqual(fault.used.dollars, 0.8)
        self.go(answer(calls("look", {"words": "a"}), new=10_000, out=10_000), DONE, dollars_max=0.5)
        first, second = (r["max_tokens"] for r in self.fake.requests)
        self.assertLess(second, first)
        self.assertLess(0.24 + 20_000 * 5 / 1e6 + second * 20 / 1e6, 0.5)

    def test_time(self):
        """A slow tool: the next request is never sent. A slow answer: it is dropped halfway."""
        now = [0.0]

        def slow(given):
            now[0] += 100
            return "found"

        tools = (Tool("look", "Looks.", Look, slow), TOOLS[1])
        fault = self.fault(self.LOOKING, DONE, tools=tools, clock=lambda: now[0], seconds_max=100)
        self.assertEqual((fault.reason, len(self.fake.requests), fault.used.steps), ("too_slow", 1, 1))
        self.assertFalse(fault.used.last_step_uncounted)

        ticks = iter(range(0, 10_000, 4))
        fault = self.fault(DONE, clock=lambda: next(ticks), seconds_max=15)
        self.assertEqual((fault.reason, len(self.fake.requests)), ("too_slow", 1))
        self.assertTrue(fault.used.last_step_uncounted)  # what it cost isn't known

    def test_every_answer_is_paid_for(self):
        """A fallback model's part is priced as that model, and named."""
        parts = [
            {"type": "message", "input_tokens": 1000, "output_tokens": 0, "cache_creation_input_tokens": 0,
             "cache_read_input_tokens": 0, "cache_creation": None, "model": "claude-opus-5-6"},
            {"type": "fallback_message", "input_tokens": 1000, "output_tokens": 100, "cache_creation_input_tokens": 0,
             "cache_read_input_tokens": 0, "cache_creation": None, "model": "claude-opus-4-8"},
        ]  # fmt: skip
        done = answer(
            calls("hand_in", {"rules": []}), model="claude-opus-4-8", new=1000, out=100, iterations=parts
        )
        _, used = self.go(done)
        self.assertEqual((used.models, used.tokens_new), (["claude-opus-4-8"], 2000))
        self.assertAlmostEqual(used.dollars, (1000 * 4 + 1000 * 5 + 100 * 25) / 1e6)
        _, used = self.go(answer(DONE["blocks"][0], new=10, saved=20, cached=30, out=40))
        self.assertAlmostEqual(used.dollars, (10 * 4 + 20 * 5 + 30 * 0.2 + 40 * 20) / 1e6)

    def test_prices(self):
        self.assertEqual(price_of("claude-haiku-5-5", 100_000).out, 0.5)
        self.assertEqual(price_of("claude-haiku-5-5", 100_001).out, 2.5)
        self.assertEqual(price_of("something-new", 1).out, 25)


class Requests(Case):
    def test_only_our_own_tools_are_ever_asked_for(self):
        """Claude's own tools could reach the web from a locked Sprite. Nothing but these fields may be sent."""
        for name in ("claude-opus-5-6", "claude-sonnet-5-6", "claude-haiku-5-5"):
            self.go(Limits.LOOKING, answer(says("hm"), stop="end_turn"), DONE, name=name, effort="low")
            self.assertEqual(len(self.fake.requests), 3)
            for body in copy.deepcopy(self.fake.requests):
                fallbacks = body.pop("fallbacks", None)
                self.assertEqual(fallbacks, None if name == "claude-haiku-5-5" else "default")
                self.assertEqual(
                    set(body),
                    {
                        "model",
                        "max_tokens",
                        "system",
                        "tools",
                        "messages",
                        "output_config",
                        "cache_control",
                        "stream",
                    },
                )
                self.assertEqual((body["model"], body["output_config"]), (name, {"effort": "low"}))
                self.assertEqual([t["name"] for t in body["tools"]], ["look", "hand_in"])
                for tool in body["tools"]:
                    self.assertEqual(
                        set(tool), {"name", "description", "input_schema"}
                    )  # no "type": it is ours
                self.assertEqual(body["system"], "Be Fleur.")

    def test_it_only_knows_the_gateway(self):
        claude = client(ModelSettings(connector="TkKvExample"))
        self.assertEqual(str(claude.base_url).rstrip("/"), f"{GATEWAY}/TkKvExample")
        with self.assertRaises(ValueError):
            client(ModelSettings())
        with self.assertRaises(ValueError):
            ModelSettings(connector="../composio/x")


if __name__ == "__main__":
    unittest.main()
