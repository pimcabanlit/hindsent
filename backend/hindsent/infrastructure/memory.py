"""The only code that calls Pinecone, her memory's search (docs/architecture.md, Her memory). On the main Sprite only.

Pinecone holds each note as a record: its ID, its sentence (`text`, which Pinecone's own model, `llama-text-embed-v2`,
turns into numbers) and its kind, source and day to filter by. The index, `fleur-memory`, was made for that model, so
this uses Pinecone's records calls (API version 2026-10): upsert and search by text, and delete by ID.

    put      saves records, at most BATCH_MAX in one call. A record saved again under its ID replaces it.
    search   the IDs of the records most like a text, at most `top_k_max`, perhaps only some kinds or days.
    delete   deletes records by their IDs, and only by IDs.

Fly's connector lets through a delete of everything in a namespace, because it is the same address as a delete by ID
(docs/safety.md, Pinecone). So this module has no way to send one: `delete` sends `ids` and `namespace` and nothing
else, and refuses an empty list. `notes` in owner.db stays the source of truth the index is rebuilt from.

Every call goes through Fly's gateway, which adds the key, and counts against the job's `calls_max`. A busy or silent
answer gets another try: each of these calls can be sent again safely, since a record is saved under its own ID and a
delete by ID that already happened changes nothing. A refusal is never tried again. No error made here holds a note's
words.
"""

import http.client
import json
import re
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from hindsent.domain.notes import NAMESPACES, TEXT_MAX, Record

BATCH_MAX = 96  # records with text in one upsert (Pinecone's limit for its own embedding model)
DELETE_MAX = 1_000  # IDs in one delete
_ID = re.compile(r"^[A-Za-z0-9_.:!#-]{1,80}$")
_FIELD = re.compile(r"^[a-z_]{1,40}$")


class MemorySettings(BaseSettings):
    """Which connector and which index. None is a secret, and they are set on the main Sprite only."""

    model_config = SettingsConfigDict(
        env_prefix="HINDSENT_MEMORY_", extra="ignore", hide_input_in_errors=True
    )

    connector: str = Field(pattern=r"^pinecone/[A-Za-z0-9_-]+$")  # it goes into the gateway's address
    index: str = Field("fleur-memory", pattern=r"^[a-z0-9-]{1,45}$")
    # Put before each namespace, for a live test that must stay out of her own: "test-" gives "test-owner"
    prefix: str = Field("", pattern=r"^(?:[a-z0-9]{1,20}-)?$")
    api_version: str = Field("2026-10", pattern=r"^\d{4}-\d{2}$")

    calls_max: int = Field(200, ge=1, le=2_000)  # one job's (architecture.md, Limits)
    top_k_max: int = Field(10, ge=1, le=50)  # memory results in one task
    tries: int = Field(3, ge=1, le=5)
    timeout_seconds: float = 30
    answer_bytes_max: int = 4_000_000  # Pinecone's own cap on one search's result


class MemoryFault(Exception):
    """The job goes on without her memory, or stops, as its caller decides. The words are ours."""


class Refused(MemoryFault):
    """Fly or Pinecone said no. Never tried again."""


class Unavailable(MemoryFault):
    """No proper answer, after every try."""


class TooMuch(MemoryFault):
    """A limit of ours was reached."""


@dataclass(frozen=True)
class Hit:
    id: str
    score: float


@dataclass
class Used:
    """What this job's calls used, for the diary: counts only."""

    calls: int = 0
    embed_tokens: int = 0
    read_units: int = 0


Answer = tuple[int, Mapping[str, str], bytes]
Send = Callable[[str, str, bytes], Answer]  # (path under the index, content type, body)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def sprite_gateway(settings: MemorySettings) -> Send:
    """Sends through Fly's gateway, which adds the key. Works only on the main Sprite."""
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect)
    base = f"http://sprite.internal/v1/gateway/{settings.connector}/indexes/{settings.index}"

    def send(path: str, content_type: str, body: bytes) -> Answer:
        headers = {"Content-Type": content_type, "X-Pinecone-Api-Version": settings.api_version}
        request = urllib.request.Request(f"{base}/{path}", body, headers, method="POST")
        try:
            with opener.open(request, timeout=settings.timeout_seconds) as answer:
                return answer.status, answer.headers, answer.read(settings.answer_bytes_max + 1)
        except urllib.error.HTTPError as error:
            with error:
                return error.code, error.headers, error.read(10_000)

    return send


class Memory:
    """Her one index, within one job's calls."""

    def __init__(self, settings: MemorySettings, send: Send, sleep: Callable[[float], None] = time.sleep):
        self.settings = settings
        self._send = send
        self._sleep = sleep
        self.used = Used()

    def _namespace(self, namespace: str) -> str:
        if namespace not in NAMESPACES:
            raise ValueError("a namespace we don't have")
        return self.settings.prefix + namespace

    def put(self, records: Sequence[Record]) -> None:
        """Saves the records, all in one namespace, at most BATCH_MAX. A record saved again replaces the one before."""
        if not records:
            return
        if len(records) > BATCH_MAX:
            raise TooMuch(f"at most {BATCH_MAX} records in one save")
        namespaces = {r.namespace for r in records}
        if len(namespaces) != 1:
            raise ValueError("one namespace in one save")
        lines = []
        for r in records:
            if not _ID.fullmatch(r.id) or not 1 <= len(r.text) <= TEXT_MAX:
                raise ValueError("a record out of shape")
            if not all(
                _FIELD.fullmatch(k) and k != "text" and isinstance(v, (str, int))
                for k, v in r.metadata.items()
            ):
                raise ValueError("a record's fields out of shape")
            lines.append(json.dumps({"_id": r.id, "text": r.text, **r.metadata}, ensure_ascii=False))
        path = f"records/namespaces/{self._namespace(namespaces.pop())}/upsert"
        self._post(path, "application/x-ndjson", "\n".join(lines).encode())

    def search(
        self,
        namespace: str,
        text: str,
        top_k: int,
        kinds: Sequence[str] | None = None,
        before_day: int | None = None,
    ) -> list[Hit]:
        """The records most like `text`, best first. `kinds` keeps only those kinds, and `before_day` (as
        notes.day_number gives it) only notes about an earlier day."""
        if not 1 <= top_k <= self.settings.top_k_max:
            raise TooMuch(f"at most {self.settings.top_k_max} results in one search")
        text = text.strip()[:TEXT_MAX]
        if not text:
            raise ValueError("a search with nothing to search for")
        query: dict[str, Any] = {"inputs": {"text": text}, "top_k": top_k}
        where: dict[str, Any] = {}
        if kinds is not None:
            if not kinds or not all(_FIELD.fullmatch(k) for k in kinds):
                raise ValueError("kinds out of shape")
            where["kind"] = {"$in": list(kinds)}
        if before_day is not None:
            where["day"] = {"$lt": int(before_day)}
        if where:
            query["filter"] = where
        body = json.dumps({"query": query, "fields": ["kind"]}).encode()
        answer = self._post(
            f"records/namespaces/{self._namespace(namespace)}/search", "application/json", body
        )
        hits = (answer.get("result") or {}).get("hits") if isinstance(answer.get("result"), dict) else None
        if not isinstance(hits, list):
            raise Unavailable("a search answered out of shape")
        found = []
        for h in hits[:top_k]:
            if not isinstance(h, dict) or not isinstance(h.get("_id"), str) or not _ID.fullmatch(h["_id"]):
                continue  # not a record we could have saved
            score = h.get("_score")
            found.append(Hit(h["_id"], float(score) if isinstance(score, (int, float)) else 0.0))
        return found

    def delete(self, namespace: str, ids: Sequence[str]) -> None:
        """Deletes records by their IDs, and in no other way."""
        ids = list(ids)
        if not ids:
            raise ValueError("a delete names the records it deletes")
        if len(ids) > DELETE_MAX:
            raise TooMuch(f"at most {DELETE_MAX} records in one delete")
        if not all(isinstance(i, str) and _ID.fullmatch(i) for i in ids):
            raise ValueError("a record's ID out of shape")
        body = json.dumps({"ids": ids, "namespace": self._namespace(namespace)}).encode()
        self._post("vectors/delete", "application/json", body)

    def _post(self, path: str, content_type: str, body: bytes) -> dict:
        for attempt in range(1, self.settings.tries + 1):
            if self.used.calls >= self.settings.calls_max:
                raise TooMuch(f"this job used its {self.settings.calls_max} calls to her memory")
            self.used.calls += 1
            try:
                status, _, raw = self._send(path, content_type, body)
            except (OSError, http.client.HTTPException):
                status, raw = 0, b""
            if len(raw) > self.settings.answer_bytes_max:
                raise TooMuch("an answer from her memory was too large")
            if 200 <= status < 300:
                answer = _json(raw)
                self._count(answer.get("usage"))
                return answer
            if 400 <= status < 500 and status != 429:
                raise Refused(f"her memory refused a call ({status})")
            if attempt < self.settings.tries:
                self._sleep(min(2.0**attempt, 30))
        raise Unavailable("her memory gave no proper answer")

    def _count(self, usage: object) -> None:
        if isinstance(usage, dict):
            for key, field in (("embed_total_tokens", "embed_tokens"), ("read_units", "read_units")):
                if isinstance(usage.get(key), int) and usage[key] >= 0:
                    setattr(self.used, field, getattr(self.used, field) + usage[key])


def _json(raw: bytes) -> dict:
    try:
        answer = json.loads(raw) if raw.strip() else {}
    except ValueError:
        return {}
    return answer if isinstance(answer, dict) else {}
