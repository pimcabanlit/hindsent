"""The model module: its limits, its faults, and what it may ask Claude for (docs/safety.md, rules 2, 13, 20 and 21)."""

import copy
import logging
import unittest

import httpx2
from pydantic import BaseModel, ConfigDict

from hindsent.core.settings import PRICES, ModelSettings, price_of
from hindsent.infrastructure.model import (
    ALONE,
    GATEWAY,
    InTime,
    ModelFault,
    Tool,
    ToolRefused,
    _guess,
    attempt,
    client,
)

from .fake_claude import FakeClaude, answer, calls, raw_call, says, stream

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
        self.fake, self.waits = FakeClaude(*answers), []
        more = {"clock": clock} if clock else {}
        more["sleep"] = self.waits.append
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
        self.assertEqual((result, used.steps), (["a"], 2))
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

    def test_a_list_is_fine_where_a_strict_tool_wants_a_tuple(self):
        class Two(BaseModel):
            model_config = ConfigDict(extra="forbid", strict=True)
            rules: tuple[str, ...]

        result, _ = self.go(
            DONE, tools=(Tool("hand_in", "Ends.", Two, lambda given: given.rules, ends=True),)
        )
        self.assertEqual(result, ("a",))

    def test_a_hand_in_beside_other_calls_is_refused_unrun(self):
        ran = []
        tools = (
            TOOLS[0],
            Tool("hand_in", "Ends.", Hand, lambda given: ran.append(given) or given.rules, ends=True),
        )
        early = answer(calls("look", {"words": "a"}, "t1"), calls("hand_in", {"rules": ["guessed"]}, "t2"))
        result, used = self.go(early, DONE, tools=tools)
        self.assertEqual((result, used.steps, used.refused_input, len(ran)), (["a"], 2, 1, 1))
        look, ended = self.fake.requests[1]["messages"][2]["content"]
        self.assertEqual((look["content"], ended["content"], ended["is_error"]), ("found: a", ALONE, True))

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
        self.assertEqual(self.fault(answer(stop="end_turn")).reason, "no_answer")
        self.assertEqual(self.fault(answer(ending, model="claude-opus-4-8")).reason, "no_answer")

    def test_input_that_does_not_end_never_runs(self):
        """The SDK closes it quietly, so an unfinished plan would look like an empty or a shorter one."""
        for text in (
            '{"rules": [',
            '{"rules": ["keep a", "tra',
            '{"rules": ["a"]} and more',
            '{"rules": ["a"',
        ):
            self.assertEqual(self.fault(answer(raw_call("hand_in", text))).reason, "no_answer", text)
        result, _ = self.go(answer(raw_call("look", "")), DONE)
        self.assertEqual(result, ["a"])

    def test_part_of_an_answer_that_may_not_count(self):
        """A second model taking over leaves a mark halfway. We never ask for one, and never run what it left."""
        mark = {"type": "fallback", "from": {"model": "claude-opus-5-6"}, "to": {"model": "claude-opus-4-8"}}
        fault = self.fault(answer(calls("hand_in", {"rules": ["left behind"]}), mark, DONE["blocks"][0]))
        self.assertEqual(fault.reason, "no_answer")

    def test_a_reply_that_is_no_answer(self):
        start = {"type": "message_start", "message": {"id": "m", "type": "message", "role": "assistant", "content": [],
                 "model": "claude-opus-5-6", "stop_reason": None, "stop_sequence": None,
                 "usage": {"input_tokens": 1, "output_tokens": 1}}}  # fmt: skip
        stray = {"type": "content_block_delta", "index": 3, "delta": {"type": "text_delta", "text": "zebra"}}
        busy = {"type": "error", "error": {"type": "overloaded_error", "message": "zebra"}}
        wrong = {"type": "error", "error": {"type": "invalid_request_error", "message": "zebra"}}
        html = httpx2.Response(200, headers={"content-type": "text/html"}, text="<p>zebra</p>")
        for reply, reason in (
            (html, "no_answer"), (stream(), "no_answer"), (stream(stray), "no_answer"), (stream(start, stray), "no_answer"),
            (stream(start, {"type": "message_delta", "delta": {"stop_reason": "tool_use"}}), "no_answer"),
            (stream(start, busy), "unavailable"), (stream(start, wrong), "rejected"),
            (httpx2.ConnectError("zebra"), "unavailable"), (httpx2.ReadTimeout("zebra"), "unavailable"),
        ):  # fmt: skip
            fault = self.fault(reply)
            self.assertEqual((fault.reason, len(self.fake.requests)), (reason, 1))
            self.nothing_leaks(fault)

    def test_a_tool_that_breaks(self):
        def broken(given):
            raise RuntimeError(f"no such table: {given.words}")

        tools = (Tool("look", "Looks.", Look, broken), TOOLS[1])
        fault = self.fault(answer(calls("look", {"words": "zebra"})), tools=tools)
        self.assertEqual((fault.reason, fault.used.steps, fault.used.tokens_new), ("tool_failed", 1, 100))
        self.nothing_leaks(fault)

    def nothing_leaks(self, fault):
        """Not in its words, and not in an error that is kept behind it."""
        self.assertNotIn("zebra", repr(fault))
        self.assertIsNone(fault.__cause__)
        self.assertIsNone(fault.__context__)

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
            self.nothing_leaks(fault)
            tries = 3 if reason == "unavailable" else 1
            self.assertEqual((len(self.fake.requests), self.waits), (tries, [2.0, 4.0][: tries - 1]))
            self.assertFalse(fault.used.last_step_uncounted)  # it was turned away, so it cost nothing

    def test_a_busy_service(self):
        """It is asked again after the wait it names, unless that would take longer than the attempt may."""

        def busy(wait):
            return httpx2.Response(
                529, headers={"retry-after": wait}, json={"error": {"type": "overloaded_error"}}
            )

        result, used = self.go(busy("7"), DONE)
        self.assertEqual((result, used.steps, self.waits), (["a"], 1, [7.0]))
        self.go(busy("soon"), DONE)
        self.assertEqual(self.waits, [2.0])
        fault = self.fault(busy("4000"), DONE)
        self.assertEqual((fault.reason, self.waits, len(self.fake.requests)), ("unavailable", [], 1))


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
        fault = self.fault(answer(says("hi"), stop="end_turn", new=950, out=40), prompt_tokens_max=1_000)
        self.assertEqual((fault.reason, fault.used.steps), ("too_long", 1))  # our reminder counts too

    def test_money(self):
        """Never more than the limit, even if the next answer is as long as it may be."""
        fault = self.fault(answer(calls("look", {"words": "a"}), new=100_000, out=20_000), dollars_max=1.0)
        self.assertEqual((fault.reason, fault.used.steps), ("too_expensive", 1))
        self.assertAlmostEqual(fault.used.dollars, 0.8)
        fault = self.fault(DONE, dollars_max=0.02)  # it pays for some answer, but only a cut-off one
        self.assertEqual((fault.reason, fault.used.steps), ("too_expensive", 0))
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

        now[0] = 0.0
        many = answer(*(calls("look", {"words": "a"}, f"t{n}") for n in range(50)), DONE["blocks"][0])
        fault = self.fault(many, tools=tools, clock=lambda: now[0], seconds_max=150)
        self.assertEqual((fault.reason, now[0], fault.used.seconds), ("too_slow", 200, 200))

        def late(given):
            now[0] += 100
            return given.rules

        now[0] = 0.0
        ending = (TOOLS[0], Tool("hand_in", "Ends.", Hand, late, ends=True))
        self.assertEqual(
            self.fault(DONE, tools=ending, clock=lambda: now[0], seconds_max=100).reason, "too_slow"
        )

    def test_a_slow_answer_is_dropped(self):
        """Signs of life don't buy it more time. Each part takes five seconds here."""
        now = [0.0]

        class Slow(httpx2.BaseTransport):
            def handle_request(self, request):
                def parts():
                    for _ in range(1000):
                        now[0] += 5
                        yield b'event: ping\ndata: {"type": "ping"}\n\n'

                return httpx2.Response(200, headers={"content-type": "text/event-stream"}, content=parts())

        claude = client(ModelSettings(connector="x")).with_options(
            http_client=httpx2.Client(transport=InTime(Slow(), lambda: now[0]))
        )
        with self.assertRaises(ModelFault) as caught:
            attempt(claude, ModelSettings(seconds_max=12), "a", "b", TOOLS, clock=lambda: now[0])
        self.assertEqual((caught.exception.reason, now[0]), ("too_slow", 15))
        self.assertTrue(caught.exception.used.last_step_uncounted)  # what it cost isn't known
        self.assertEqual(caught.exception.used.seconds, 15)

    def test_a_guess_is_high_for_any_script(self):
        """Emoji and rare scripts can take a token for each byte, and the sender picks the script."""
        self.assertEqual(_guess("a" * 100), 50)
        self.assertEqual(_guess("ጤ" * 100, "🎄" * 100), 700)
        look = Tool("look", "Looks.", Look, lambda _: "🎄" * 1_000)
        fault = self.fault(
            answer(calls("look", {"words": "a"})), tools=(look, TOOLS[1]), prompt_tokens_max=4_000
        )
        self.assertEqual((fault.reason, fault.used.steps), ("too_long", 1))

    def test_every_answer_is_paid_for(self):
        _, used = self.go(answer(DONE["blocks"][0], new=10, saved=20, cached=30, out=40))
        self.assertAlmostEqual(used.dollars, (10 * 4 + 20 * 5 + 30 * 0.2 + 40 * 20) / 1e6)

    def test_prices(self):
        self.assertEqual(price_of("claude-haiku-5-5", 100_000).out, 0.5)
        self.assertEqual(price_of("claude-haiku-5-5", 100_001).out, 2.5)
        _, used = self.go(
            answer(DONE["blocks"][0], new=1, cached=100_000, out=0, model="claude-haiku-5-5"),
            name="claude-haiku-5-5",
        )
        self.assertAlmostEqual(used.dollars, (0.5 + 100_000 * 0.05) / 1e6)
        self.assertEqual({n for n in ModelSettings.model_fields["name"].annotation.__args__}, set(PRICES))


class Requests(Case):
    def test_only_our_own_tools_are_ever_asked_for(self):
        """Claude's own tools could reach the web from a locked Sprite. Nothing but these fields may be sent."""
        for name in ("claude-opus-5-6", "claude-sonnet-5-6", "claude-haiku-5-5"):
            replies = (Limits.LOOKING, answer(says("hm"), stop="end_turn"), DONE)
            self.go(*(r | {"model": name} for r in replies), name=name, effort="low")
            self.assertEqual(len(self.fake.requests), 3)
            for body in copy.deepcopy(self.fake.requests):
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
            for headers in self.fake.headers:  # a feature could also be asked for here
                self.assertNotIn("anthropic-beta", headers)

    def test_it_only_knows_the_gateway(self):
        claude = client(ModelSettings(connector="TkKvExample"))
        self.assertEqual(str(claude.base_url).rstrip("/"), f"{GATEWAY}/TkKvExample")
        self.assertEqual(claude.max_retries, 0)  # `_ask` does this itself, within the time limit
        self.assertFalse(claude._client.follow_redirects)
        self.assertFalse(claude._client.trust_env)
        self.assertIsInstance(claude._client._transport, InTime)
        with self.assertRaises(ValueError):
            client(ModelSettings())
        with self.assertRaises(ValueError):
            ModelSettings(connector="../composio/x")

    def test_the_sdk_never_logs_a_request(self):
        """At its most talkative it writes out the whole of it."""
        logging.getLogger().setLevel(logging.DEBUG)
        self.addCleanup(logging.getLogger().setLevel, logging.WARNING)
        with self.assertNoLogs(level="DEBUG"):
            self.go(DONE)


if __name__ == "__main__":
    unittest.main()
