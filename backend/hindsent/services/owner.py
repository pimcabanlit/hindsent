"""The owner's own site, on the main Sprite's private address behind Fly's sign-in (docs/architecture.md, Services and
Signing in). So far: the 8 AM note, for the Chrome add-on and the iPhone web app, and the iPhone's sign-up for it.

    GET  /note.json             today's note as {title, body, prepared_at}: what the add-on shows at 8:00
    GET  /  /panel  /iphone     today's note as a page; /panel may sit in the add-on's side panel, nothing else may
                                frame any page; /iphone also signs the phone up for notes
    GET  the iPhone app's files its settings file (manifest), its helper (service worker), its script, styles and icons
    POST /push/subscribe        saves the phone's push address, only from this site's own page

It reads and writes owner.db and nothing else: it never loads the mail, model, sprites or push modules, and it can't
read the push signing key, so it can't send a note itself; the 8:00 sender does (`services/note.py`). On the Sprite it
runs as the data's own user with no network of its own and no sight of Fly's socket or the key (setup.md). Every text
on a page is escaped: a planner entry's title is the owner's own words, shown as a quote. Nothing here logs a request.

Run it from backend/: `uvicorn hindsent.services.owner:app --factory --fd 3` under systemd, or `--port 8080` to try it.
"""

import base64
import binascii
import html
import json
import re
from datetime import UTC, datetime
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import Response
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from hindsent.core.settings import Settings
from hindsent.domain import fleur
from hindsent.domain.brief import Brief
from hindsent.domain.receipts import MANILA
from hindsent.infrastructure.db.engine import open_db
from hindsent.infrastructure.db.owner.migrate import owner_db, upgrade_owner
from hindsent.infrastructure.db.owner.repository import Briefs, PushSubscriptions
from hindsent.infrastructure.db.owner.tables import PUSH_HOST

FILES = Path(__file__).with_name("owner_files")
TYPES = {
    "/iphone.js": "text/javascript; charset=utf-8",
    "/iphone.css": "text/css; charset=utf-8",
    "/sw.js": "text/javascript; charset=utf-8",
    "/manifest.webmanifest": "application/manifest+json",
    "/icon-180.png": "image/png",
    "/icon-192.png": "image/png",
    "/icon-512.png": "image/png",
}
B64URL = re.compile(r"^[A-Za-z0-9_-]+={0,2}$")
NONE = "default-src 'none'; frame-ancestors 'none'"
PAGE = (
    "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; manifest-src 'self'; "
    "connect-src 'self'; worker-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors {frame}"
)
BODY_MAX = 4096


class OwnerSettings(BaseSettings):
    """Where the owner's site lives, and who may frame its panel. None is a secret."""

    model_config = SettingsConfigDict(env_prefix="HINDSENT_OWNER_", extra="ignore")

    site: str = Field("", pattern=r"^(https://[a-z0-9-]+\.sprites\.app|http://localhost:[0-9]{2,5})?$")
    add_on: str = Field(
        "chrome-extension://hedkjfhamljdmngabjnijfmipdgkbngg", pattern=r"^chrome-extension://[a-p]{32}$"
    )
    public_key: Path = Path(
        "/var/lib/fleur-note/vapid-public.txt"
    )  # the push key's public half, which anyone may see


def _key(path: Path) -> str:
    try:
        key = path.read_text().strip()
        if len(key) == 87 and B64URL.match(key) and len(base64.urlsafe_b64decode(key + "=")) == 65:
            return key
    except (OSError, ValueError, binascii.Error):
        pass
    return ""


def subscription(raw: bytes) -> tuple[str, str, str]:
    """The push address the phone gave, checked field by field: Apple's push service over https, and two keys of the
    right size. Anything else in the body is dropped."""
    data = json.loads(raw)
    endpoint, keys = data["endpoint"], data["keys"]
    if not isinstance(endpoint, str) or not 30 <= len(endpoint) <= 1024:
        raise ValueError("endpoint")
    if not endpoint.startswith(f"https://{PUSH_HOST}/") or not re.fullmatch(
        r"[A-Za-z0-9_.~:/?#@!$&()*+,;=%-]+", endpoint
    ):
        raise ValueError("endpoint")
    out = []
    for name, size in (("p256dh", 65), ("auth", 16)):
        value = keys[name]
        if not (isinstance(value, str) and B64URL.match(value)):
            raise ValueError("keys")
        bare = value.rstrip("=")
        if len(base64.urlsafe_b64decode(bare + "=" * (-len(bare) % 4))) != size:
            raise ValueError("keys")
        out.append(bare)
    return endpoint, out[0], out[1]


def note_json(brief: Brief | None, made_at: datetime | None = None) -> dict | None:
    if brief is None:
        return None
    title, body = fleur.note(brief)
    when = "" if made_at is None else _manila(made_at).strftime("%Y-%m-%d %H:%M Manila")
    return {"title": title, "body": body, "prepared_at": when}


def _manila(moment: datetime) -> datetime:
    """SQLite gives times back without their zone; the owner's tables keep UTC."""
    return (moment if moment.tzinfo else moment.replace(tzinfo=UTC)).astimezone(MANILA)


def _lines(brief: Brief | None) -> str:
    if brief is None:
        return "<p>No note yet today. I write it at 7:00, and it comes at 8:00.</p>"
    out = []
    for said in fleur.brief(brief):
        quote = "" if said.quote is None else f'<span class="quote">{html.escape(said.quote[:80])}</span>'
        out.append(f"<p>{html.escape(said.text)}{quote}</p>")
    return "".join(out)


def page(brief: Brief | None, key: str, phone: bool) -> bytes:
    day = "" if brief is None else f" for {fleur.day(brief.day)}"
    setup = (
        "<section><h2>Notes on this phone</h2><dl>"
        '<dt>iOS</dt><dd id="ios">Checking…</dd><dt>Opened</dt><dd id="mode">Checking…</dd>'
        '<dt>Notes</dt><dd id="perm">Checking…</dd><dt>Set up</dt><dd id="sub">Checking…</dd></dl>'
        '<p><button id="allow" type="button" disabled>Allow notifications</button></p>'
        '<p id="said" role="status"></p>'
        '<p class="small">I save this phone\'s push address on my Sprite, and nothing else. '
        "Removing the icon from the Home Screen stops the notes.</p></section>"
        if phone
        else ""
    )
    script = '<script src="/iphone.js" defer></script>' if phone else ""
    return (
        f'<!doctype html><html lang="en" data-key="{html.escape(key)}"><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">'
        "<title>Fleur</title>"
        '<link rel="manifest" href="/manifest.webmanifest" crossorigin="use-credentials">'
        '<meta name="apple-mobile-web-app-capable" content="yes"><meta name="mobile-web-app-capable" content="yes">'
        '<meta name="apple-mobile-web-app-title" content="Fleur"><meta name="theme-color" content="#f4efe6">'
        '<link rel="apple-touch-icon" href="/icon-180.png"><link rel="stylesheet" href="/iphone.css">'
        f"{script}"
        '<header><img src="/icon-180.png" alt=""><div><h1>Fleur</h1>'
        f'<p class="tag">This morning\'s note{html.escape(day)}</p></div></header>'
        f'<main><section class="note" aria-label="This morning\'s note">{_lines(brief)}</section>{setup}</main>'
    ).encode()


def app(config: OwnerSettings | None = None, data_dir: Path | None = None) -> FastAPI:
    config = config or OwnerSettings()
    path = owner_db(data_dir or Settings().data_dir)
    upgrade_owner(path)
    engine = open_db(path)
    notes, phones = Briefs(engine), PushSubscriptions(engine)
    api = FastAPI(title="Fleur", docs_url=None, redoc_url=None, openapi_url=None)

    def answer(body: bytes, kind: str, policy: str = NONE, status: int = 200) -> Response:
        return Response(
            body, status, media_type=kind,
            headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer",
                     "Content-Security-Policy": policy, "Cross-Origin-Opener-Policy": "same-origin"},
        )  # fmt: skip

    def todays_row() -> dict | None:
        return notes.get(datetime.now(UTC).astimezone(MANILA).date())

    def today() -> Brief | None:
        row = todays_row()
        return None if row is None else Brief.from_row(row)

    @api.get("/note.json")
    def note() -> Response:
        row = todays_row()
        found = None if row is None else note_json(Brief.from_row(row), row["made_at"])
        if found is None:
            return answer(b'{"detail":"no note yet today"}', "application/json", status=404)
        return answer(json.dumps(found, ensure_ascii=False).encode(), "application/json")

    @api.get("/")
    @api.get("/iphone")
    def iphone() -> Response:
        return answer(page(today(), _key(config.public_key), True), "text/html", PAGE.format(frame="'none'"))

    @api.get("/panel")
    def panel() -> Response:
        return answer(page(today(), "", False), "text/html", PAGE.format(frame=config.add_on))

    def served(file: Path, kind: str):
        body = file.read_bytes()  # read once, at the start: they are part of the code

        def serve() -> Response:
            return answer(body, kind)

        return serve

    for name, kind in TYPES.items():
        api.get(name)(served(FILES / name.lstrip("/"), kind))

    @api.post("/push/subscribe")
    async def subscribe(request: Request) -> Response:
        # Only her own page may save an address: same site, JSON, small
        if not config.site or request.headers.get("origin") != config.site:
            return answer(b"not from her page", "text/plain", status=403)
        if request.headers.get("sec-fetch-site", "same-origin") != "same-origin":
            return answer(b"not from her page", "text/plain", status=403)
        size = request.headers.get("content-length", "")
        kind = request.headers.get("content-type", "").split(";")[0].strip()
        if kind != "application/json" or not size.isdigit() or not 0 < int(size) <= BODY_MAX:
            return answer(b"not a push address", "text/plain", status=400)
        raw = await request.body()
        try:
            if len(raw) > BODY_MAX:
                raise ValueError("too big")
            endpoint, p256dh, auth = subscription(raw)
            phones.add(endpoint, p256dh, auth, datetime.now(UTC))
        except (ValueError, KeyError, TypeError, binascii.Error):
            return answer(b"not a push address", "text/plain", status=400)
        return answer(b"", "text/plain", status=204)

    @api.exception_handler(Exception)
    async def our_fault(request: Request, error: Exception):
        return answer(b"Something went wrong here.", "text/plain", status=500)

    @api.exception_handler(404)
    async def not_found(request: Request, error: Exception):
        return answer(b"not found", "text/plain", status=404)

    @api.exception_handler(405)
    async def not_allowed(request: Request, error: Exception):
        return answer(b"not allowed", "text/plain", status=405)

    return api
