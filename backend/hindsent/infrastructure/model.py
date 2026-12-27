"""The only code that calls Claude. It runs on the rehearsal Sprite, behind Fly's gateway, and holds no key.

`attempt` gives Claude an instruction and our own tools, and runs the tools it asks for until one that ends the
attempt succeeds. It stops at a limit on steps, length, time and money. Anything else than a clean finish is a
`ModelFault`, never an empty answer: a check that couldn't finish has no result (docs/safety.md, rule 21).

Claude has tools of its own that can fetch a web page from inside a locked Sprite. Fly can't refuse them, so `_body`
is the only place a request is made, and a test reads every request for them (docs/safety.md, rule 2).

One model answers, the one in the settings. When it declines, the attempt ends as `refused`. The API could hand the
rest to another model, but then the answer wouldn't come from the model that the practice test names.
"""

import json
import logging
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal

import anthropic
import httpx2
from pydantic import BaseModel, ValidationError

from hindsent.core.settings import ModelSettings, price_of

GATEWAY = "http://sprite.internal/v1/gateway/anthropic"
ROOM_TO_ANSWER = 2_000  # with money for fewer tokens than this left, an answer would only be cut off
TRIES = 3  # for one step, when the service is too busy to start on it
Claude = anthropic.Anthropic

# At its most talkative the SDK logs whole requests, and so email and sheet text (docs/safety.md, rule 23)
for _name in ("anthropic", "httpx2"):
    logging.getLogger(_name).setLevel(logging.WARNING)

Reason = Literal[
    "refused", "cut_off", "no_answer", "too_many_steps", "too_long", "too_slow", "too_expensive", "unavailable",
    "rejected", "tool_failed",
]  # fmt: skip


class ModelFault(RuntimeError):
    """The attempt ended without an answer. `used` says what it cost all the same."""

    def __init__(self, reason: Reason, used: "Used"):
        self.reason, self.used = reason, used
        super().__init__(reason)


class ToolRefused(ValueError):
    """A tool's answer to bad input. Claude reads the text and may try again, so it must hold no more than it needs."""


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    takes: type[BaseModel]  # must refuse unknown fields
    run: Callable[[Any], Any]  # returns text for Claude, or the finished answer when `ends`
    ends: bool = False


@dataclass
class ToolUse:
    """One of her tool calls in a step: our tool's name (never a name she made up) and how it went."""

    name: str
    outcome: Literal["done", "refused", "handed_in", "failed"]


@dataclass
class Call:
    """One call to Claude, a step of the attempt: what it used and how it ended, for the diary (build plan, Phase 7,
    task 1). `stop` is the API's stop reason, or our word for a step that got no answer. Counts and names only."""

    step: int
    stop: str = ""
    tokens_new: int = 0
    tokens_saved: int = 0
    tokens_cached: int = 0
    tokens_out: int = 0
    dollars: float = 0.0
    seconds: float = 0.0
    tools: list[ToolUse] = field(default_factory=list)


@dataclass
class Used:
    """What an attempt used, in all and for each call. Counts only, so it can be logged and shown."""

    steps: int = 0
    tokens_new: int = 0
    tokens_saved: int = 0
    tokens_cached: int = 0
    tokens_out: int = 0
    dollars: float = 0.0
    seconds: float = 0.0
    refused_input: int = 0
    last_step_uncounted: bool = False  # the connection broke, so what that step cost isn't known
    calls: list[Call] = field(default_factory=list)  # one for each step, in order


class _WholeAnswer(httpx2.SyncByteStream):
    """Reads an answer until its time is up. The usual read limit starts again with every sign of life."""

    def __init__(self, stream: httpx2.SyncByteStream, ends: float, clock: Callable[[], float]):
        self._stream, self._ends, self._clock = stream, ends, clock

    def __iter__(self):
        for part in self._stream:
            if self._clock() > self._ends:
                raise httpx2.ReadTimeout("out of time")
            yield part

    def close(self) -> None:
        self._stream.close()


class InTime(httpx2.BaseTransport):
    """Makes the read limit of a request hold for the whole answer."""

    def __init__(self, inner: httpx2.BaseTransport, clock: Callable[[], float] = time.monotonic):
        self._inner, self._clock = inner, clock

    def handle_request(self, request: httpx2.Request) -> httpx2.Response:
        ends = self._clock() + request.extensions["timeout"]["read"]
        response = self._inner.handle_request(request)
        response.stream = _WholeAnswer(response.stream, ends, self._clock)
        return response

    def close(self) -> None:
        self._inner.close()


def client(settings: ModelSettings) -> Claude:
    if not settings.connector:
        raise ValueError("HINDSENT_MODEL_CONNECTOR isn't set")
    # The gateway puts the real key in. The SDK only needs something to send. No proxy and no redirect may carry
    # data elsewhere, and `_ask` does its own waiting, because the SDK would wait for as long as it is told to.
    return anthropic.Anthropic(
        base_url=f"{GATEWAY}/{settings.connector}",
        api_key="set-by-the-gateway",
        max_retries=0,
        open_telemetry=False,
        http_client=httpx2.Client(
            transport=InTime(httpx2.HTTPTransport(trust_env=False)), trust_env=False, follow_redirects=False
        ),
    )


def attempt(
    claude: Claude,
    settings: ModelSettings,
    instruction: str,
    opening: str,
    tools: Sequence[Tool],
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
) -> tuple[Any, Used]:
    """`instruction` is ours alone. Words from an email may appear only in `opening` and in tool results."""
    if len({t.name for t in tools}) != len(tools) or not any(t.ends for t in tools):
        raise ValueError("tools need different names, and one of them has to end the attempt")
    used, started = Used(), clock()
    try:
        ends = started + settings.seconds_max
        return _work(claude, settings, instruction, opening, tools, used, clock, sleep, ends), used
    finally:
        used.seconds = clock() - started


def _work(claude, settings, instruction, opening, tools, used, clock, sleep, ends) -> Any:
    by_name = {t.name: t for t in tools}
    messages: list[dict] = [{"role": "user", "content": opening}]
    prompt = _guess(instruction, opening, *(json.dumps(_tool(t)) for t in tools))

    while True:
        if used.steps >= settings.steps_max:
            raise ModelFault("too_many_steps", used)
        if prompt > settings.prompt_tokens_max:
            raise ModelFault("too_long", used)
        if clock() >= ends:
            raise ModelFault("too_slow", used)
        room = _room(settings, used, prompt)
        if room < ROOM_TO_ANSWER:
            raise ModelFault("too_expensive", used)

        used.steps += 1
        step, began = Call(used.steps), clock()
        used.calls.append(step)
        try:
            answer = _ask(
                claude, _body(settings, instruction, tools, messages, room), used, clock, sleep, ends
            )
        except ModelFault as fault:
            step.stop, step.seconds = fault.reason, clock() - began
            raise
        step.seconds = clock() - began
        prompt = _add(settings, used, answer, step)
        step.stop = answer.stop_reason or ""
        if answer.stop_reason == "refusal":
            raise ModelFault("refused", used)
        if answer.stop_reason in ("max_tokens", "model_context_window_exceeded"):
            raise ModelFault("cut_off", used)
        calls = [b for b in answer.content if b.type == "tool_use"]
        # A kind of block we don't know could mean that part of the answer doesn't count
        if not answer.content or any(b.type not in OUR_BLOCKS for b in answer.content):
            raise ModelFault("no_answer", used)
        # It must go back exactly as it came, thinking included, or the next request is refused
        messages.append({"role": "assistant", "content": answer.content})
        if answer.stop_reason == "end_turn" and not calls:
            # Said something instead of finishing. One more step, with a reminder, and the step limit still holds
            enders = " or ".join(t.name for t in tools if t.ends)
            reminder = f"Nothing has been handed in yet. Finish by calling {enders}."
            messages.append({"role": "user", "content": reminder})
            prompt += _guess(reminder)
            continue
        if answer.stop_reason != "tool_use" or not calls:
            raise ModelFault("no_answer", used)
        results = []
        for call in calls:
            tool = by_name.get(call.name)
            # Her tool by our name for it: a name she made up is never kept, as it could be words from an email
            use = ToolUse(tool.name if tool is not None else "unknown", "refused")
            step.tools.append(use)
            if tool is not None and tool.ends and len(calls) > 1:
                # Handed in beside other calls, it could point at results she hasn't been shown yet
                used.refused_input += 1
                ended, result, refused = False, ALONE, True
            else:
                use.outcome = "failed"
                ended, result, refused = _use(tool, call.input, used)
                use.outcome = "handed_in" if ended else "refused" if refused else "done"
            if clock() >= ends:
                raise ModelFault("too_slow", used)
            if ended:
                return result
            results.append(_result(call.id, result, settings, refused))
            prompt += _guess(results[-1]["content"])
        messages.append({"role": "user", "content": results})


ALONE = "Hand in on its own, in a turn of its own, after you have read the results of your other calls."
OUR_BLOCKS = {"thinking", "redacted_thinking", "text", "tool_use"}


def _use(tool: Tool | None, given: object, used: Used) -> tuple[bool, Any, bool]:
    """Whether the attempt is over, the result, and whether it is a refusal."""
    try:
        if tool is None:
            raise ToolRefused("There is no such tool.")
        return tool.ends, tool.run(_checked(tool, given)), False
    except ToolRefused as refusal:
        used.refused_input += 1
        return False, str(refusal), True
    except Exception:  # noqa: BLE001, S110 - its own words could hold email text, so they stop here
        pass
    # Out here, so that the first error isn't kept as the hidden cause of ours
    raise ModelFault("tool_failed", used)


def _guess(*texts: str) -> int:
    """How many tokens these are at most, or close to it. Other scripts and emoji can take one for each byte."""
    size = 0
    for text in texts:
        plain = sum(c.isascii() for c in text)
        size += plain // 2 + len(text.encode(errors="replace")) - plain
    return size


def _tool(tool: Tool) -> dict:
    return {
        "name": tool.name,
        "description": tool.description,
        "input_schema": tool.takes.model_json_schema(),
    }


def _body(
    settings: ModelSettings, instruction: str, tools: Sequence[Tool], messages: list, room: int
) -> dict:
    """Every request is made here, and every tool in it is ours."""
    return {
        "model": settings.name,
        "max_tokens": min(settings.answer_tokens_max, room),
        "system": instruction,
        "tools": [_tool(t) for t in tools],
        "messages": messages,
        "output_config": {"effort": settings.effort},
        "cache_control": {"type": "ephemeral"},
    }


def _ask(claude: Claude, body: dict, used: Used, clock, sleep, ends: float):
    """One answer, or a `ModelFault`. Only a request that was turned away before its answer began is tried again:
    anything later may have been paid for."""
    for wait in (*(2.0**n for n in range(1, TRIES)), None):
        answer, fault, asked_to_wait = _try(claude, body, used, max(1.0, min(ends - clock(), 600.0)))
        if answer:
            return answer
        if clock() >= ends:
            raise ModelFault("too_slow", used)
        if fault != "busy":
            raise ModelFault(fault, used)
        if wait is None:
            break
        wait = max(wait, asked_to_wait)
        if clock() + wait >= ends:
            break
        sleep(wait)
    raise ModelFault("unavailable", used)


def _try(claude: Claude, body: dict, used: Used, seconds: float) -> tuple[Any, Any, float]:
    """The answer, or what went wrong and how long the service asks us to wait. The SDK's own errors can quote an
    email, so none of them leaves this function, not even as the hidden cause of ours."""
    began = False
    used.last_step_uncounted = True
    try:
        given: dict[int, str] = {}
        with claude.messages.stream(**body, timeout=seconds) as stream:
            began = True
            for event in stream:
                if event.type == "content_block_delta" and event.delta.type == "input_json_delta":
                    given[event.index] = given.get(event.index, "") + event.delta.partial_json
            answer = stream.get_final_message()
        # Without a stop reason it ended early, before its bill. Another model's answer isn't the one we test
        if answer.stop_reason is None or answer.model != body["model"]:
            return None, "no_answer", 0
        used.last_step_uncounted = False
        if answer.stop_reason == "tool_use":
            for text in given.values():
                json.loads(text or "{}")  # the SDK quietly closes JSON that doesn't end
        return answer, None, 0
    except anthropic.APIStatusError as error:
        busy = error.status_code == 429 or error.status_code >= 500
        if not began:
            used.last_step_uncounted = False
            return None, "busy" if busy else "rejected", _seconds(error.response.headers.get("retry-after"))
        return None, "unavailable" if busy or error.type in PASSING else "rejected", 0
    except (anthropic.APIConnectionError, httpx2.TransportError):
        return None, "unavailable", 0
    except Exception:  # noqa: BLE001 - an answer in a shape that nobody expected
        return None, "no_answer", 0


PASSING = {"overloaded_error", "rate_limit_error", "api_error", "timeout_error"}


def _seconds(header: str | None) -> float:
    try:
        return min(max(float(header or 0), 0), 3_600)
    except ValueError:
        return 0


def _add(settings: ModelSettings, used: Used, answer, step: Call | None = None) -> int:
    """Adds what this answer cost, to the attempt and to its step, and returns how long the conversation now is."""
    new, out = answer.usage.input_tokens, answer.usage.output_tokens
    saved = answer.usage.cache_creation_input_tokens or 0
    cached = answer.usage.cache_read_input_tokens or 0
    price = price_of(settings.name, new + saved + cached)
    dollars = (new * price.new + saved * price.saved + cached * price.cached + out * price.out) / 1e6
    for each in (used, step) if step is not None else (used,):
        each.tokens_new += new
        each.tokens_saved += saved
        each.tokens_cached += cached
        each.tokens_out += out
        each.dollars += dollars
    return new + saved + cached + out


def _room(settings: ModelSettings, used: Used, prompt: int) -> int:
    """How many tokens of answer the money left can pay for, if none of the prompt comes from the cache."""
    price = price_of(settings.name, prompt)
    return int(((settings.dollars_max - used.dollars) * 1e6 - prompt * price.saved) / price.out)


def _checked(tool: Tool, given: object) -> BaseModel:
    try:
        # As JSON, because that is what it was. A strict shape would refuse a list where it wants a tuple
        return tool.takes.model_validate_json(json.dumps(given))
    except ValidationError as error:
        faults = error.errors(include_input=False, include_url=False, include_context=False)
        known = _names(tool.takes.model_json_schema())
        lines = {
            f"{'.'.join(str(p) if isinstance(p, int) or p in known else '(unknown)' for p in f['loc'])}: "
            f"{f['type'].replace('_', ' ')}"
            for f in faults[:20]
        }
        raise ToolRefused("Not run. " + "; ".join(sorted(lines))) from None


def _names(schema: object) -> set[str]:
    if isinstance(schema, dict):
        return set(schema.get("properties", ())).union(*map(_names, schema.values()))
    return set().union(*map(_names, schema)) if isinstance(schema, list) else set()


def _result(call_id: str, text: str, settings: ModelSettings, failed: bool = False) -> dict:
    if len(text) > settings.result_chars_max:
        text = text[: settings.result_chars_max] + "\n(cut off here: ask for less)"
    return {"type": "tool_result", "tool_use_id": call_id, "content": text, "is_error": failed}
