"""A stand-in for her index behind Fly's Pinecone connector, shaped like the real one: a document index on Pinecone's
Documents API (version 2026-10, tried through Fly on Dec 28), with documents saved as JSON, searched by meaning, by
words or by both fused, and deleted by ID. It refuses what Fly refuses (any call outside the index, listing or deleting
a namespace) and what Pinecone refuses (a field the index doesn't have as text, two rankings without `fusion`, a delete in a namespace
nothing was ever saved to), and,
like Fly, lets a delete of everything or of a filter through, so a test can see whether our code ever sends one.

Its "meaning" counts shared words of the sentence, and its "words" count shared words of the subject, so a search is
the same for the same documents, as Pinecone's own are. Fusion is reciprocal rank fusion with Pinecone's constant."""

import json
import math
import re
from collections import Counter

ALLOWED = re.compile(r"^namespaces/[A-Za-z0-9_-]+/documents/(?:upsert|search|delete|fetch)$")
WORD = re.compile(r"[a-z0-9]+")
STOP = {"a", "an", "and", "the", "to", "of", "in", "on", "for"}
RANK_CONSTANT = 60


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
        assert content_type == "application/json"
        request = json.loads(body)
        space_name = path.split("/")[1]
        if path.endswith("/upsert"):
            space = self.spaces.setdefault(space_name, {})
            documents = request["documents"]
            assert 1 <= len(documents) <= 96, "96 at most when the index embeds text"
            for document in documents:
                assert isinstance(document.get("text"), str) and document["text"], (
                    "the embedded field is needed"
                )
                space[document["_id"]] = document
            tokens = sum(sum(words(d["text"]).values()) for d in documents)
            return (
                202,
                {},
                json.dumps(
                    {"upserted_count": len(documents), "usage": {"embed_total_tokens": tokens}}
                ).encode(),
            )
        if path.endswith("/search"):
            return 200, {}, json.dumps(self._search(self.spaces.get(space_name, {}), request)).encode()
        if path.endswith("/delete"):
            if (
                space_name not in self.spaces
            ):  # as Pinecone answered on Dec 28, before anything was saved there
                return 404, {}, b'{"error":{"code":"NOT_FOUND","message":"Namespace not found"},"status":404}'
            space = self.spaces[space_name]
            if request.get("delete_all"):
                space.clear()  # Fly lets this through: only our code stops it
            if "filter" in request:
                for i in [i for i, d in space.items() if matches(d, request["filter"])]:
                    space.pop(i)  # and this
            for i in request.get("ids", []):
                space.pop(i, None)
            return 202, {}, b"{}"
        return 400, {}, b"{}"

    def _search(self, space: dict, request: dict) -> dict:
        clauses, top_k = request["score_by"], request["top_k"]
        if len(clauses) > 1:
            assert request.get("fusion") == {"type": "rrf"}, "two rankings need a fusion block"
        assert set(request) <= {"score_by", "fusion", "top_k", "filter", "include_fields"}
        pool = {i: d for i, d in space.items() if matches(d, request.get("filter", {}))}
        rankings, tokens = [], 0
        for c in clauses:
            if c["type"] == "embed":
                assert c["fields"] == ["text"], "only the sentence is embedded"
                asked, field = words(c["query"]), "text"
                tokens += sum(asked.values())
            else:
                assert c["type"] == "text" and c["fields"] == ["subject"], (
                    "only the subject is searched by words"
                )
                asked, field = (
                    Counter({w: n for w, n in words(c["query"]).items() if w not in STOP}),
                    "subject",
                )
            scored = [(round(cosine(asked, words(d[field])), 9), i) for i, d in pool.items()]
            if c["type"] == "text":
                scored = [s for s in scored if s[0] > 0]  # words find only what shares a word
            scored.sort(key=lambda s: (-s[0], s[1]))
            rankings.append(scored)
        if len(rankings) == 1:
            best = rankings[0][:top_k]
        else:
            fused: Counter = Counter()
            for ranking in rankings:
                for rank, (_, i) in enumerate(ranking, 1):
                    fused[i] += 1 / (RANK_CONSTANT + rank)
            best = sorted(((round(s, 9), i) for i, s in fused.items()), key=lambda s: (-s[0], s[1]))[:top_k]
        fields = request.get("include_fields", [])
        hits = [
            {"_id": i, "_score": score, **{f: pool[i][f] for f in fields if f in pool[i]}}
            for score, i in best
        ]
        usage = {"read_units": 1} | ({"embed_total_tokens": tokens} if tokens else {})
        return {"matches": hits, "namespace": "", "usage": usage}

    def deletes(self) -> list[dict]:
        """Each delete sent, with the namespace its address names."""
        return [
            {**json.loads(body), "namespace": path.split("/")[1]}
            for path, _, body in self.calls
            if path.endswith("/documents/delete")
        ]
