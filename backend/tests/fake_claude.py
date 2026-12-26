"""Stands in for Claude: gives prepared answers over the SDK's own connection, and keeps every request."""

import json

import anthropic
import httpx2


def usage(new=100, out=50, saved=0, cached=0, **more) -> dict:
    return {
        "input_tokens": new, "output_tokens": out, "cache_creation_input_tokens": saved, "cache_read_input_tokens": cached
    } | more  # fmt: skip


def says(text: str) -> dict:
    return {"type": "text", "text": text}


def calls(name: str, given: object, call_id="toolu_1") -> dict:
    return {"type": "tool_use", "id": call_id, "name": name, "input": given}


def raw_call(name: str, text: str, call_id="toolu_1") -> dict:
    """A call whose input arrives as this text, which may be no JSON at all."""
    return calls(name, {}, call_id) | {"raw": text}


def answer(*blocks: dict, stop="tool_use", model="claude-opus-5-6", **used) -> dict:
    return {"blocks": blocks, "stop": stop, "model": model, "usage": usage(**used)}


def _events(a: dict):
    message = {"id": "msg_1", "type": "message", "role": "assistant", "model": a["model"], "content": [],
               "stop_reason": None, "stop_sequence": None, "usage": usage(a["usage"]["input_tokens"], 1)}  # fmt: skip
    yield {"type": "message_start", "message": message}
    for i, block in enumerate(a["blocks"]):
        if block["type"] == "tool_use":
            text = block.pop("raw") if "raw" in (block := dict(block)) else json.dumps(block["input"])
            start, delta = block | {"input": {}}, {"type": "input_json_delta", "partial_json": text}
        elif block["type"] not in ("text", "thinking"):
            start, delta = block, None
        elif block["type"] == "thinking":
            start, delta = (
                block | {"signature": ""},
                {"type": "signature_delta", "signature": block["signature"]},
            )
        else:
            start, delta = block | {"text": ""}, {"type": "text_delta", "text": block["text"]}
        yield {"type": "content_block_start", "index": i, "content_block": start}
        if delta:
            yield {"type": "content_block_delta", "index": i, "delta": delta}
        yield {"type": "content_block_stop", "index": i}
    if a["stop"] == "BROKEN":
        return
    yield {
        "type": "message_delta",
        "delta": {"stop_reason": a["stop"], "stop_sequence": None},
        "usage": a["usage"],
    }
    yield {"type": "message_stop"}


def stream(*events: dict) -> httpx2.Response:
    body = "".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in events)
    return httpx2.Response(200, headers={"content-type": "text/event-stream"}, text=body)


class FakeClaude:
    """`answers` holds what `answer` makes, a status code for a request that fails, or a whole reply or an error."""

    def __init__(self, *answers):
        self.answers, self.requests, self.headers = list(answers), [], []
        self.client = anthropic.Anthropic(
            base_url="http://claude.test", api_key="none", max_retries=0,
            http_client=anthropic.DefaultHttpxClient(transport=httpx2.MockTransport(self._reply)),
        )  # fmt: skip

    def _reply(self, request) -> httpx2.Response:
        self.requests.append(json.loads(request.content))
        self.headers.append(dict(request.headers))
        a = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        if isinstance(a, int):
            return httpx2.Response(
                a, json={"type": "error", "error": {"type": "api_error", "message": "zebra"}}
            )
        if isinstance(a, Exception):
            raise a
        return a if isinstance(a, httpx2.Response) else stream(*_events(a))
