"""A stand-in for her index behind Fly's Pinecone connector, shaped like the real one (API version 2026-10, tried on Dec
27): records saved as NDJSON, searched by text, and deleted by ID. It refuses what Fly refuses (any call outside the
index, listing or deleting a namespace) and, like Fly, lets a delete of everything through, so a test can see whether
our code ever sends one. Its "embedding" counts shared words, so a search is the same for the same records, as
Pinecone's own model is."""

import json
import math
import re
from collections import Counter

ALLOWED = re.compile(
    r"^(?:records/namespaces/[A-Za-z0-9_-]+/(?:upsert|search)|vectors/delete|vectors/fetch)$"
)
WORD = re.compile(r"[a-z0-9]+")


def words(text: str) -> Counter:
    return Counter(WORD.findall(text.lower()))


def cosine(a: Counter, b: Counter) -> float:
    shared = sum(a[w] * b[w] for w in a.keys() & b.keys())
    size = math.sqrt(sum(v * v for v in a.values())) * math.sqrt(sum(v * v for v in b.values()))
    return shared / size if size else 0.0


def matches(fields: dict, where: dict) -> bool:
    for name, rule in where.items():
        value = fields.get(name)
        for op, wanted in rule.items():
            if op == "$in" and value not in wanted:
                return False
            if op == "$lt" and not (isinstance(value, int) and value < wanted):
                return False
            if op not in ("$in", "$lt"):
                raise AssertionError(f"a filter we don't send: {op}")
    return True


class FakePinecone:
    def __init__(self):
        self.spaces: dict[str, dict[str, dict]] = {}
        self.calls: list[tuple[str, str, bytes]] = []
        self.fail: list[int] = []  # statuses to answer, one per call, before answering properly
        self.slept: list[float] = []

    def send(self, path, content_type, body):
        self.calls.append((path, content_type, body))
        if not ALLOWED.fullmatch(path):
            return 403, {}, b'{"error":"endpoint is not in allowed list"}'
        if self.fail:
            status = self.fail.pop(0)
            return status, {}, b'{"error":"could not resolve the upstream target"}'
        if path.endswith("/upsert"):
            assert content_type == "application/x-ndjson"
            space = self.spaces.setdefault(path.split("/")[2], {})
            for line in body.decode().split("\n"):
                record = json.loads(line)
                assert set(record) >= {"_id", "text"}
                space[record["_id"]] = record
            return 201, {}, b""
        request = json.loads(body)
        if path.endswith("/search"):
            space = self.spaces.get(path.split("/")[2], {})
            query = request["query"]
            asked = words(query["inputs"]["text"])
            scored = [
                (round(cosine(asked, words(r["text"])), 9), i, r)
                for i, r in space.items()
                if matches(r, query.get("filter", {}))
            ]
            scored.sort(key=lambda s: (-s[0], s[1]))
            hits = [
                {"_id": i, "_score": score, "fields": {f: r[f] for f in request.get("fields", []) if f in r}}
                for score, i, r in scored[: query["top_k"]]
            ]
            usage = {"read_units": 1, "embed_total_tokens": sum(asked.values())}
            return 200, {}, json.dumps({"result": {"hits": hits}, "usage": usage}).encode()
        if path == "vectors/delete":
            space = self.spaces.get(request.get("namespace", "__default__"), {})
            if request.get("deleteAll") or request.get("delete_all"):
                space.clear()  # Fly lets this through: only our code stops it
            for i in request.get("ids", []):
                space.pop(i, None)
            return 200, {}, b"{}"
        return 400, {}, b"{}"

    def deletes(self) -> list[dict]:
        return [json.loads(body) for path, _, body in self.calls if path == "vectors/delete"]
