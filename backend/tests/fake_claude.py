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


def answer(*blocks: dict, stop="tool_use", model="claude-opus-5-6", **used) -> dict:
    return {"blocks": blocks, "stop": stop, "model": model, "usage": usage(**used)}


def _events(a: dict):
    message = {"id": "msg_1", "type": "message", "role": "assistant", "model": a["model"], "content": [],
               "stop_reason": None, "stop_sequence": None, "usage": usage(a["usage"]["input_tokens"], 1)}  # fmt: skip
    yield {"type": "message_start", "message": message}
    for i, block in enumerate(a["blocks"]):
        if block["type"] == "tool_use":
            start, delta = (
                block | {"input": {}},
                {"type": "input_json_delta", "partial_json": json.dumps(block["input"])},
            )
        elif block["type"] == "thinking":
            start, delta = (
                block | {"signature": ""},
                {"type": "signature_delta", "signature": block["signature"]},
            )
        else:
            start, delta = block | {"text": ""}, {"type": "text_delta", "text": block["text"]}
        yield {"type": "content_block_start", "index": i, "content_block": start}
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


class FakeClaude:
    """`answers` holds what `answer` makes, or a status code for a request that fails."""

    def __init__(self, *answers):
        self.answers, self.requests, self.urls = list(answers), [], []
        self.client = anthropic.Anthropic(
            base_url="http://claude.test", api_key="none", max_retries=0,
            http_client=anthropic.DefaultHttpxClient(transport=httpx2.MockTransport(self._reply)),
        )  # fmt: skip

    def _reply(self, request) -> httpx2.Response:
        self.requests.append(json.loads(request.content))
        self.urls.append(str(request.url))
        a = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        if isinstance(a, int):
            return httpx2.Response(
                a, json={"type": "error", "error": {"type": "api_error", "message": "zebra"}}
            )
        body = "".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in _events(a))
        return httpx2.Response(200, headers={"content-type": "text/event-stream"}, text=body)
