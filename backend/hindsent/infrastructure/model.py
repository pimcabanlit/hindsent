"""The only code that calls Claude. It runs on the rehearsal Sprite, behind Fly's gateway, and holds no key.

`attempt` gives Claude an instruction and our own tools, and runs the tools it asks for until one that ends the
attempt succeeds. It stops at a limit on steps, length, time and money. Anything else than a clean finish is a
`ModelFault`, never an empty answer: a check that couldn't finish has no result (docs/safety.md, rule 21).

Claude has tools of its own that can fetch a web page from inside a locked Sprite. Fly can't refuse them, so `_body`
is the only place a request is made, and a test reads every request for them (docs/safety.md, rule 2).
"""

import json
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal

import anthropic
from pydantic import BaseModel, ValidationError

from hindsent.core.settings import ModelSettings, price_of

GATEWAY = "http://sprite.internal/v1/gateway/anthropic"
FALLBACK = "server-side-fallback-2026-07-01"
ROOM_TO_ANSWER = 2_000  # with money for fewer tokens than this left, an answer would only be cut off
CHARS_PER_TOKEN = 2  # fewer than English needs, so a guess made with it is on the high side

Reason = Literal[
    "refused", "cut_off", "no_answer", "too_many_steps", "too_long", "too_slow", "too_expensive", "unavailable",
    "rejected",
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
class Used:
    """What an attempt used. Counts only, so it can be logged and shown."""

    steps: int = 0
    tokens_new: int = 0
    tokens_saved: int = 0
    tokens_cached: int = 0
    tokens_out: int = 0
    dollars: float = 0.0
    seconds: float = 0.0
    models: list[str] = field(default_factory=list)  # every model that answered, a fallback included
    refused_input: int = 0
    last_step_uncounted: bool = False  # the connection broke, so what that step cost isn't known


def client(settings: ModelSettings) -> anthropic.Anthropic:
    if not settings.connector:
        raise ValueError("HINDSENT_MODEL_CONNECTOR isn't set")
    # The gateway puts the real key in. The SDK only needs something to send.
    return anthropic.Anthropic(
        base_url=f"{GATEWAY}/{settings.connector}", api_key="set-by-the-gateway", max_retries=2
    )


def attempt(
    claude: anthropic.Anthropic,
    settings: ModelSettings,
    instruction: str,
    opening: str,
    tools: Sequence[Tool],
    clock: Callable[[], float] = time.monotonic,
) -> tuple[Any, Used]:
    """`instruction` is ours alone. Words from an email may appear only in `opening` and in tool results."""
    by_name = {t.name: t for t in tools}
    if len(by_name) != len(tools) or not any(t.ends for t in tools):
        raise ValueError("tools need different names, and one of them has to end the attempt")
    messages: list[dict] = [{"role": "user", "content": opening}]
    used, started, waiting, prompt = Used(), clock(), len(instruction) + len(opening), 0
    waiting += sum(len(json.dumps(_tool(t))) for t in tools)

    while True:
        used.seconds = clock() - started
        if used.steps >= settings.steps_max:
            raise ModelFault("too_many_steps", used)
        prompt += waiting // CHARS_PER_TOKEN
        if prompt > settings.prompt_tokens_max:
            raise ModelFault("too_long", used)
        if used.seconds >= settings.seconds_max:
            raise ModelFault("too_slow", used)
        room = _room(settings, used, prompt)
        if room < ROOM_TO_ANSWER:
            raise ModelFault("too_expensive", used)

        used.steps += 1
        body = _body(settings, instruction, tools, messages, room)
        answer = _ask(claude, body, used, clock, started + settings.seconds_max)
        prompt = _add(used, answer)
        used.seconds = clock() - started
        if answer.stop_reason == "refusal":
            raise ModelFault("refused", used)
        if answer.stop_reason in ("max_tokens", "model_context_window_exceeded"):
            raise ModelFault("cut_off", used)
        # It must go back exactly as it came, thinking included, or the next request is refused
        messages.append({"role": "assistant", "content": answer.content})
        if answer.stop_reason == "end_turn":
            # Said something instead of finishing. One more step, with a reminder, and the step limit still holds
            enders = " or ".join(t.name for t in tools if t.ends)
            reminder = f"Nothing has been handed in yet. Finish by calling {enders}."
            messages.append({"role": "user", "content": reminder})
            waiting = len(reminder)
            continue
        if answer.stop_reason != "tool_use":
            raise ModelFault("no_answer", used)
        calls = [b for b in answer.content if b.type == "tool_use"]
        if not calls:
            raise ModelFault("no_answer", used)
        results, waiting = [], 0
        for call in calls:
            tool = by_name.get(call.name)
            try:
                if tool is None:
                    raise ToolRefused("There is no such tool.")
                result = tool.run(_checked(tool, call.input))
            except ToolRefused as refusal:
                used.refused_input += 1
                results.append(_result(call.id, str(refusal), settings, failed=True))
            else:
                if tool.ends:
                    return result, used
                results.append(_result(call.id, result, settings))
            waiting += len(results[-1]["content"])
        messages.append({"role": "user", "content": results})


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
    body = {
        "model": settings.name,
        "max_tokens": min(settings.answer_tokens_max, room),
        "system": instruction,
        "tools": [_tool(t) for t in tools],
        "messages": messages,
        "output_config": {"effort": settings.effort},
        "cache_control": {"type": "ephemeral"},
    }
    if settings.name != "claude-haiku-5-5":  # it has no fallback
        body |= {"fallbacks": "default", "betas": [FALLBACK]}
    return body


def _ask(claude: anthropic.Anthropic, body: dict, used: Used, clock: Callable[[], float], deadline: float):
    used.last_step_uncounted = True
    try:
        with claude.beta.messages.stream(**body, timeout=max(1.0, min(deadline - clock(), 600))) as stream:
            for _ in stream:
                if clock() > deadline:
                    raise ModelFault("too_slow", used)
            answer = stream.get_final_message()
    except (anthropic.APIConnectionError, anthropic.RateLimitError):
        raise ModelFault("unavailable", used) from None
    except anthropic.APIStatusError as error:
        raise ModelFault("unavailable" if error.status_code >= 500 else "rejected", used) from None
    except (anthropic.AnthropicError, ValueError):  # a broken stream, or JSON that doesn't end
        raise ModelFault("no_answer", used) from None
    if answer.stop_reason is None:  # it ended before its own end, and so before its bill
        raise ModelFault("no_answer", used)
    used.last_step_uncounted = False
    return answer


def _add(used: Used, answer) -> int:
    """Adds what this answer cost, and returns how long the conversation now is."""
    rounds = [r for r in (getattr(answer.usage, "iterations", None) or []) if hasattr(r, "input_tokens")]
    for part in rounds or [answer.usage]:
        model = getattr(part, "model", None) or answer.model
        new, out = part.input_tokens, part.output_tokens
        saved, cached = part.cache_creation_input_tokens or 0, part.cache_read_input_tokens or 0
        price = price_of(model, new + saved + cached)
        used.tokens_new += new
        used.tokens_saved += saved
        used.tokens_cached += cached
        used.tokens_out += out
        used.dollars += (
            new * price.new + saved * price.saved + cached * price.cached + out * price.out
        ) / 1e6
    if answer.model not in used.models:
        used.models.append(answer.model)
    last = answer.usage
    return (
        last.input_tokens
        + (last.cache_creation_input_tokens or 0)
        + (last.cache_read_input_tokens or 0)
        + last.output_tokens
    )


def _room(settings: ModelSettings, used: Used, prompt: int) -> int:
    """How many tokens of answer the money left can pay for, if none of the prompt comes from the cache."""
    price = price_of(settings.name, prompt)
    return int(((settings.dollars_max - used.dollars) * 1e6 - prompt * price.saved) / price.out)


def _checked(tool: Tool, given: object) -> BaseModel:
    try:
        return tool.takes.model_validate(given)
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
