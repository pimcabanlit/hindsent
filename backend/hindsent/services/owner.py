"""The owner's own site, on the main Sprite's private address behind Fly's sign-in (docs/architecture.md, Services and
Signing in). So far: the 8 AM note, for the Chrome add-on and the iPhone web app, and the iPhone's sign-up for it.

    GET  /note.json             today's note as {title, body, prepared_at}: what the add-on shows at 8:00
    GET  /  /iphone             today's note as a page; /iphone also signs the phone up for notes
    GET  /panel                 the add-on's side panel: the note and links to her pages, each opened in a tab. The
                                only page that may sit in a frame, and only in our add-on's; it has no script and no form
    GET  the iPhone app's files its settings file (manifest), its helper (service worker), its script, styles and icons
    POST /push/subscribe        saves the phone's push address, only from this site's own page
    POST /push/unsubscribe      the off switch: deletes that phone's push address, so no note goes to it again
    GET  /memory                every note she keeps, where it came from, and the clashes to settle (?page=N)
    GET  /memory/forget         asks once more before a note is forgotten (?note=ID)
    POST /memory/forget         forgets a note: out of use at once, out of the index at the next sync, by ID
    POST /memory/settle         settles a clash: the note set aside goes back in use, or is forgotten
    GET  /budget                this month's standing as the daily run last counted it from the sheet (?month=YYYY-MM)
    GET  /coming                her last look-ahead: the costs in the next two months with no budget line
    GET  /checkins              her questions waiting, each by its ID (#c_...), with a form to answer it
    POST /checkins/answer       the owner's reason for a correction she asked about, or none: the question is cleared
    POST /checkins/nothing      clears a nudge or a follow-up: nothing to add
    GET  /diary                 every line of her diary, newest first, by Manila day, in counts (?page=N), a run's
                                steps and calls aside
    GET  /diary/run             one run, step by step: every line of its job in the order written (?job=ID)
    GET  /diary/proof           only the owner's yes and not now, what the worker did with each, and what was
                                refused or held back, each with why and its safety rule (?page=N)
    GET  /changes               the change to her plan waiting for the owner's yes, what became of each yes, and her
                                log by day
    POST /changes/approve       the owner's yes on the proposal's fingerprint as the page showed it: a job for the worker
    POST /changes/decline       not now: the proposal is left, and nothing changes
    POST /changes/finish        a job to write the rest of a change that stopped halfway
    POST /changes/undo          a job to put an applied change back
    GET  /changes/undo-day      asks once more before a day of her logging is undone (?day=YYYY-MM-DD)
    POST /changes/undo-day      a job to undo every write of hers on that Manila day
    GET  /chat                  our chat: each message and her reply, every number in it with where it came from; while
                                she works, the page looks again every few seconds
    POST /chat/send             the owner's message: kept as a turn waiting, for the chat's service (services/chat.py)
    GET  /limits                her pause, what her work used today against each limit, and the runs a limit or the
                                pause stopped, each linked to its steps
    POST /limits/pause          pauses her: her next daily run, and one already going, does nothing more
    POST /limits/resume         sets her working again, from her next run

The pause is a row in `pauses` and nothing else: her site can't reach Fly to pause the 7:00 automation, so the run
reads the switch before it does anything (services/limits.py). A yes, a finish or an undo writes a job in `jobs` and
nothing else: the worker on the main Sprite reads the sheet,
checks the fingerprint again and writes (services/worker.py, services/apply.py), so this site still never reaches the
sheet. A change comes only from her own page (safety promise 17): the site's own `Origin`, `Sec-Fetch-Site: same-origin` when
the browser sends it, and a one-time form token that the page carried (`FormTokens`). The memory pages send their
referrer to this site only, because a browser sends `Origin: null` for a form on a page that sends none. Forgetting
and settling change notes in owner.db and nothing else: the next sync of her memory, in her daily run, deletes the
records from Pinecone by ID (`services/memory.py`), so this site never calls Pinecone.

Her pages share one row of links (PAGES), which the add-on's panel may read too. The budget page shows what the daily
run counted (services/site_copy.py), since this site can't read the sheet, and says when it was counted.

It reads and writes owner.db and nothing else: it never loads the mail, model, sprites or push modules, and it can't
read the push signing key, so it can't send a note itself; the 8:00 sender does (`services/note.py`). On the Sprite it
runs as the data's own user with no network of its own and no sight of Fly's socket or the key (setup.md). Every text
on a page is escaped: a planner entry's title is the owner's own words, shown as a quote. Nothing here logs a request.

Run it from backend/: `uvicorn hindsent.services.owner:app --factory --fd 3` under systemd, or `--port 8080` to try it.
"""

import base64
import binascii
import hashlib
import html
import json
import re
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from urllib.parse import parse_qs, urlencode

from fastapi import FastAPI, Request
from fastapi.responses import Response
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from hindsent.core.settings import Settings
from hindsent.domain import chat, fleur, lookahead, schedule, sheet_edit
from hindsent.domain import notes as notes_
from hindsent.domain.brief import Brief, as_now
from hindsent.domain.checkins import NUDGE
from hindsent.domain.logbook import NotARow
from hindsent.domain.planner import Event
from hindsent.domain.receipts import MANILA
from hindsent.infrastructure.db.engine import open_db
from hindsent.infrastructure.db.owner.migrate import owner_db, upgrade_owner
from hindsent.infrastructure.db.owner.repository import (
    DETAIL,
    EDIT_ID,
    Approvals,
    Briefs,
    Chats,
    ChatTurn,
    Checkins,
    Clash,
    Diary,
    DiaryLine,
    Edits,
    FormTokens,
    Full,
    LogWrites,
    Looks,
    MemoryPage,
    Notes,
    Pauses,
    Proposed,
    PushSubscriptions,
    Standings,
    refusal,
)
from hindsent.infrastructure.db.owner.tables import PUSH_HOST
from hindsent.services import corrections as correcting
from hindsent.services import limits as limiting

FILES = Path(__file__).with_name("owner_files")
TYPES = {
    "/iphone.js": "text/javascript; charset=utf-8",
    "/iphone.css": "text/css; charset=utf-8",
    "/sw.js": "text/javascript; charset=utf-8",
    "/memory.css": "text/css; charset=utf-8",
    "/site.css": "text/css; charset=utf-8",
    "/panel.css": "text/css; charset=utf-8",
    "/manifest.webmanifest": "application/manifest+json",
    "/fleur.svg": "image/svg+xml",
    "/chat.js": "text/javascript; charset=utf-8",
    "/site.js": "text/javascript; charset=utf-8",
    "/fonts/nunito-sans-latin.woff2": "font/woff2",
    "/fonts/nunito-sans-latin-ext.woff2": "font/woff2",
    "/fonts/grandstander-800-latin.woff2": "font/woff2",
    "/icon-180.png": "image/png",
    "/icon-192.png": "image/png",
    "/icon-512.png": "image/png",
}
# Her site's own design files, which hold nothing of the owner's: a page names each with its version (`asset`), and the
# browser keeps that version, so a page loads its styles, fonts, drawing and scripts once rather than each time from
# Virginia (Pim, Dec 28: "everything is taking some time to load"). The helper, the manifest and the icons are never
# kept, so a phone always has the current ones; a page and every other answer is never kept either
KEPT = frozenset(
    p for p in TYPES if p.endswith((".css", ".woff2", ".svg")) or p in ("/chat.js", "/site.js", "/iphone.js")
)
KEEP = "private, max-age=31536000, immutable"  # a year, in this browser only: a new version is a new address
FONT_URL = re.compile(r'url\("(/fonts/[a-z0-9-]+\.woff2)"\)')


def _static() -> dict[str, tuple[bytes, str]]:
    """Each file as served and its version, read once at the start: they are part of the code. A style names its fonts
    with their versions too, so a new font is a new style."""
    out: dict[str, tuple[bytes, str]] = {}
    for name in sorted(TYPES, key=lambda n: n.endswith(".css")):  # the fonts before the styles that name them
        body = (FILES / name.lstrip("/")).read_bytes()
        if name.endswith(".css"):
            body = FONT_URL.sub(lambda m: f'url("{m[1]}?v={out[m[1]][1]}")', body.decode()).encode()
        out[name] = (body, hashlib.sha256(body).hexdigest()[:16])
    return out


STATIC = _static()


def asset(name: str) -> str:
    """A design file's address with its version, which the browser may keep."""
    return f"{name}?v={STATIC[name][1]}"


B64URL = re.compile(r"^[A-Za-z0-9_-]+={0,2}$")
NONE = "default-src 'none'; frame-ancestors 'none'"
PAGE = (
    "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; font-src 'self'; manifest-src 'self'; "
    "connect-src 'self'; worker-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors {frame}"
)
# The add-on's panel: no script and no form; only the add-on may frame it. Its links open her pages in a tab, which
# refuse every frame, so a yes is only ever given on her own page, with its own check
PANEL = (
    "default-src 'none'; style-src 'self'; img-src 'self'; font-src 'self'; base-uri 'none'; form-action 'none'; "
    "frame-ancestors {frame}"
)
# Her pages: scripts of her own site's only, /site.js, which folds her side column, and in her chat /chat.js, so Enter
# sends and Shift+Enter starts a new line (Pim, Dec 28); forms that post only to this site
MEMORY = (
    "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; font-src 'self'; base-uri 'none'; "
    "form-action 'self'; frame-ancestors 'none'"
)
# Her chat's page may also fetch from this site alone: /chat.js sends the message box's own form and looks at /chat
# again while she answers, without loading the page (Pim, Dec 29: the tab spun every two seconds)
CHAT_POLICY = MEMORY.replace("base-uri 'none';", "connect-src 'self'; base-uri 'none';")
BODY_MAX = 4096
FORM_MAX = 512  # a memory form: a token, one or two note IDs and a choice
PER_PAGE = 100
NOTE_ID = re.compile(r"n_[0-9a-f]{24}")
JOB_ID = re.compile(r"[A-Za-z0-9_.:!#-]{1,80}")  # as a diary line's job
CHECKIN_ID = re.compile(r"c_[0-9a-f]{20}")
ANSWER_MAX = 1024  # a token, a question's ID and a reason of WHY_MAX characters, each sent as up to 9 bytes
TITLES_FROM = 14  # days of notes looked back through for a follow-up's planner entry
MONTH = re.compile(r"(20[0-9]{2})-(0[1-9]|1[0-2])")
PROPOSAL_ID = re.compile(r"pr_[0-9a-f]{20}")
APPROVAL_ID = re.compile(r"ap_[0-9a-f]{20}")
WRITE_ID = re.compile(r"w_[0-9a-f]{20}")
TURN_ID = re.compile(r"ct_[0-9a-f]{20}")
FINGERPRINT = re.compile(r"[0-9a-f]{64}")
DAY = re.compile(r"(20[0-9]{2})-(0[1-9]|1[0-2])-(0[1-9]|[12][0-9]|3[01])")
LOG_DAYS = 7  # days of her log her site offers to undo
SHOWN_WHOLE = (
    400  # characters of the owner's words shown under her reply for Log it or Remember it: all of them
)
REMEMBER_LASTS = timedelta(hours=24)  # how long after her reply the owner may keep what it holds to remember
DECIDED_SHOWN = 10  # changes answered, shown under the one waiting
REFUSED_FORMS_A_DAY = (
    50  # refused forms kept in her diary in a Manila day, so a flood of them can't bury the rest
)
FORM_NAME = re.compile(r"[a-z_]{1,35}")
# Her pages, in the order of the row of links on each: the address and its name
PAGES = (
    ("/", "This morning's note"),
    ("/chat", fleur.CHAT_TITLE),
    ("/budget", fleur.BUDGET_TITLE),
    ("/coming", fleur.COMING_TITLE),
    ("/checkins", fleur.CHECKINS_TITLE),
    ("/diary", fleur.DIARY_TITLE),
    ("/memory", fleur.MEMORY_TITLE),
    ("/changes", fleur.CHANGES_TITLE),
    ("/limits", fleur.LIMITS_TITLE),
)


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


def _endpoint(endpoint: object) -> str:
    """A push address of Apple's push service, over https, as the database would take it. Raises ValueError."""
    if not isinstance(endpoint, str) or not 30 <= len(endpoint) <= 1024:
        raise ValueError("endpoint")
    if not endpoint.startswith(f"https://{PUSH_HOST}/") or not re.fullmatch(
        r"[A-Za-z0-9_.~:/?#@!$&()*+,;=%-]+", endpoint
    ):
        raise ValueError("endpoint")
    return endpoint


def subscription(raw: bytes) -> tuple[str, str, str]:
    """The push address the phone gave, checked field by field: Apple's push service over https, and two keys of the
    right size. Anything else in the body is dropped."""
    data = json.loads(raw)
    endpoint, keys = _endpoint(data["endpoint"]), data["keys"]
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


def leaving(raw: bytes) -> str:
    """The push address of a phone turning its notes off: `{"endpoint": ...}`, the one field. Raises ValueError."""
    data = json.loads(raw)
    if not isinstance(data, dict) or set(data) != {"endpoint"}:
        raise ValueError("fields")
    return _endpoint(data["endpoint"])


def note_json(brief: Brief | None, made_at: datetime | None = None) -> dict | None:
    if brief is None:
        return None
    title, body = fleur.note(brief)
    when = "" if made_at is None else _manila(made_at).strftime("%Y-%m-%d %H:%M Manila")
    return {"title": title, "body": body, "prepared_at": when}


def _manila(moment: datetime) -> datetime:
    """SQLite gives times back without their zone; the owner's tables keep UTC."""
    return (moment if moment.tzinfo else moment.replace(tzinfo=UTC)).astimezone(MANILA)


def brief_now(brief: Brief, quiet: Checkins, now: datetime) -> Brief:
    """This morning's note as things stand (brief.as_now): what her page, the panel and the add-on's notification show."""
    waiting = {checkin for checkin, kind, _, _ in quiet.waiting(now) if kind != NUDGE}
    return as_now(brief, waiting, quiet.waiting_nudge())


def _lines(brief: Brief | None) -> str:
    if brief is None:
        return "<p>No note yet today. I write it at 7:00, and it comes at 8:00.</p>"
    out = []
    for said in fleur.brief(brief):
        out.append(f"<p>{_with_quote(said)}</p>")
    return "".join(out)


def _with_quote(s: fleur.Said, most: int = 80) -> str:
    """Her sentence and the owner's words it is about, both escaped: the words as a title above it when they lead, or
    quoted under it, up to `most` characters."""
    text = html.escape(s.text)
    if s.quote is None:
        return text
    if s.quote_first:
        return f'<span class="about">{html.escape(s.quote[:most])}</span>{text}'
    return f'{text}<span class="quote">{html.escape(s.quote[:most])}</span>'


# Fleur's drawing on its ring, still: a picture, so it never moves (her moving drawings need inline SVG, which her
# pages' policy refuses). Beside her name, so it says nothing itself.
FACE = f'<span class="face"><img src="{asset("/fleur.svg")}" alt="" width="48" height="46"></span>'
# At the top of her pages she moves, as Pim approved on Dec 26 and asked for on Dec 29: her all-clear loop drawn in the
# page, with its motion in site.css, so that a computer set to reduce motion keeps her still (look-and-feel.md, Fleur)
MOVING = f'<span class="face">{(FILES / "fleur-moving.svg").read_text().strip()}</span>'


def page(brief: Brief | None, key: str, phone: bool) -> bytes:
    day = "" if brief is None else f" for {fleur.day(brief.day)}"
    setup = (
        "<section><h2>Notes on this phone</h2><dl>"
        '<dt>iOS</dt><dd id="ios">Checking…</dd><dt>Opened</dt><dd id="mode">Checking…</dd>'
        '<dt>Notes</dt><dd id="perm">Checking…</dd><dt>Set up</dt><dd id="sub">Checking…</dd></dl>'
        '<p><button id="allow" type="button" disabled>Allow notifications</button>'
        '<button id="off" class="quiet" type="button" hidden>Turn notifications off</button></p>'
        '<p id="said" role="status"></p>'
        '<p class="small">I keep this phone\'s push address on my Sprite, and nothing else. Turning notifications '
        "off here deletes it, so no note can come. Removing the icon from the Home Screen stops them too.</p></section>"
        if phone
        else ""
    )
    script = f'<script src="{asset("/iphone.js")}" defer></script>' if phone else ""
    memory = (
        '<nav aria-label="Fleur\'s pages">'
        + "".join(f'<p class="back"><a href="{href}">{html.escape(name)}</a></p>' for href, name in PAGES[1:])
        + "</nav>"
        if phone
        else ""
    )
    return (
        f'<!doctype html><html lang="en" data-key="{html.escape(key)}"><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">'
        "<title>Fleur</title>"
        '<link rel="manifest" href="/manifest.webmanifest" crossorigin="use-credentials">'
        '<meta name="apple-mobile-web-app-capable" content="yes"><meta name="mobile-web-app-capable" content="yes">'
        '<meta name="apple-mobile-web-app-title" content="Fleur"><meta name="theme-color" content="#fbfaf7">'
        f'<link rel="apple-touch-icon" href="/icon-180.png"><link rel="stylesheet" href="{asset("/iphone.css")}">'
        f"{script}"
        f"<header>{FACE}<div><h1>Fleur</h1>"
        f'<p class="tag">This morning\'s note{html.escape(day)}</p></div></header>'
        f'<main><section class="note" aria-label="This morning\'s note">{_lines(brief)}</section>{setup}{memory}</main>'
    ).encode()


def panel_page(brief: Brief | None, links: tuple[tuple[str, str], ...] | None = None) -> bytes:
    """The side panel's narrow view: the phone's layout, the note and links to her pages. Each link opens a tab
    (`target="_blank"`), because her pages refuse to sit in a frame; the add-on's panel stays on this page."""
    day = "" if brief is None else f" for {fleur.day(brief.day)}"
    links = PAGES[1:] if links is None else links  # her pages but the note, which the panel shows itself
    items = "".join(
        f'<li><a href="{html.escape(route)}" target="_blank" rel="noopener">{html.escape(label)}</a></li>'
        for route, label in links
    )
    return (
        '<!doctype html><html lang="en"><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        f'<title>Fleur</title><link rel="stylesheet" href="{asset("/iphone.css")}">'
        f'<link rel="stylesheet" href="{asset("/panel.css")}">'
        f"<header>{FACE}<div><h1>Fleur</h1>"
        f'<p class="tag">This morning\'s note{html.escape(day)}</p></div></header>'
        f'<main class="panel"><section class="note" aria-label="This morning\'s note">{_lines(brief)}</section>'
        f'<nav aria-labelledby="pages"><h2 id="pages">My pages</h2><ul>{items}</ul>'
        '<p class="small">Each opens in a new tab.</p></nav></main>'
    ).encode()


# The memory page. Every text a note holds is escaped; its sentence quotes what the owner typed (notes.text_of).


def _when(moment: datetime) -> str:
    d = _manila(moment).date()
    return f"{d:%b} {d.day}, {d.year}"


def _note_item(n: notes_.Note, repeats: int, old: bool, token: str | None = None, button: str = "") -> str:
    meta = [fleur.MEMORY_SOURCES.get(n.source, "From somewhere I can't name"), f"made {_when(n.made_at)}"]
    if n.used_at is not None:
        meta.append(f"last used {_when(n.used_at)}")
    extra = ""
    if repeats:
        extra += f'<p class="meta">{html.escape(fleur.memory_repeats(repeats))}</p>'
    if old:
        extra += f'<p class="meta">{html.escape(fleur.MEMORY_OLD)}</p>'
    return (
        f'<p class="text" id="t-{n.id}">{html.escape(notes_.text_of(n))}</p>'
        f'<p class="meta">{html.escape(" · ".join(meta))}</p>{extra}{button}'
    )


def _forget_link(n: notes_.Note) -> str:
    return (
        f'<p><a class="pill" href="/memory/forget?{urlencode({"note": n.id})}" aria-describedby="t-{n.id}">'
        "Forget</a></p>"
    )


def _settle_form(token: str, clash: Clash, use_it: bool, label: str, about: str) -> str:
    fields = {"token": token, "note": clash.set_aside.id,
              "current": "" if clash.current is None else clash.current.id, "keep": "use" if use_it else "drop"}  # fmt: skip
    hidden = "".join(f'<input type="hidden" name="{k}" value="{html.escape(v)}">' for k, v in fields.items())
    return (
        f'<form method="post" action="/memory/settle">{hidden}'
        f'<button type="submit" class="pill" aria-describedby="t-{about}">{html.escape(label)}</button></form>'
    )


# Each of her pages' icon in the row of links: one line weight, drawn as SVG, never an emoji (look-and-feel.md)
ICONS = {
    "/": '<path d="M4 6h16v12H4z"/><path d="M4 7l8 6 8-6"/>',
    "/chat": '<path d="M4 5h16v11H9l-5 4z"/>',
    "/budget": '<path d="M12 6c-2-1.5-5-2-8-1.5V19c3-.5 6 0 8 1.5 2-1.5 5-2 8-1.5V4.5c-3-.5-6 0-8 1.5zM12 6v14.5"/>',
    "/coming": '<rect x="4" y="5" width="16" height="15" rx="2"/><path d="M4 10h16M9 3v4M15 3v4"/>',
    "/checkins": '<circle cx="12" cy="12" r="8"/><path d="M9.5 9.5a2.5 2.5 0 1 1 3.5 2.3c-.7.3-1 .9-1 1.7M12 16.5v.5"/>',
    "/diary": '<path d="M4 12h4l2-6 4 12 2-6h4"/>',
    "/memory": '<rect x="5" y="5" width="14" height="14" rx="3" stroke-dasharray="3 2"/><path d="M9 12h6"/>',
    "/changes": '<path d="M5 12l4 4 10-10"/>',
    "/limits": '<path d="M12 3l7 3v6c0 4-3 7-7 9-4-2-7-5-7-9V6z"/>',
}
_SVG = (
    '<svg aria-hidden="true" focusable="false" width="20" height="20" viewBox="0 0 24 24" fill="none" '
    'stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">{}</svg>'
)


# Her side column (Pim, Dec 28, after Claude Duet and Grok): the pages she works in at the top, her latest runs as
# sessions under them, and her records in a menu at the foot, in the order Pim gave. What she remembers joined the
# pages at the top, after her questions (Pim, Jan 1)
MAIN_PAGES = ("/chat", "/coming", "/checkins", "/memory")
RECORD_PAGES = ("/budget", "/limits", "/changes", "/diary")
SIDE_PAGES = MAIN_PAGES + RECORD_PAGES
SESSIONS_SHOWN = 5  # her latest runs at the side
RUN = '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>'  # one of her daily runs, at the side
CHAT_NOTES = 7  # her morning notes shown among the chat's turns, the latest
SEND = '<path d="M12 19V5M6 11l6-6 6 6"/>'  # her chat's send button: an arrow up, as in Claude Duet
SIDE = '<rect x="3" y="4" width="18" height="16" rx="3"/><path d="M9 4v16"/>'  # fold the side column, as in ChatGPT
COPY = (
    '<rect x="9" y="9" width="11" height="11" rx="2"/><path d="M5 15V6a2 2 0 0 1 2-2h9"/>'  # copy her reply
)
TICK = '<path d="M5 12l4 4 10-10"/>'  # copied
FROM = '<circle cx="12" cy="12" r="9"/><path d="M12 11v6M12 7.5v.01"/>'  # where her numbers came from
# Her pages' head: their styles, the two fonts every page shows first, and the script that folds her side column, which
# comes before the page is drawn, so a folded column never shows for a moment
SITE_HEAD = (
    f'<link rel="stylesheet" href="{asset("/iphone.css")}"><link rel="stylesheet" href="{asset("/memory.css")}">'
    f'<link rel="stylesheet" href="{asset("/site.css")}">'
    + "".join(
        f'<link rel="preload" href="{asset(f)}" as="font" type="font/woff2" crossorigin>'
        for f in ("/fonts/nunito-sans-latin.woff2", "/fonts/grandstander-800-latin.woff2")
    )
    + f'<script src="{asset("/site.js")}"></script>'
)
SESSIONS_SLOT = "<!--sessions-->"  # where her site puts her runs, as each page is answered (with_sessions)
GRID = (
    '<rect x="4" y="4" width="6" height="6" rx="1"/><rect x="14" y="4" width="6" height="6" rx="1"/>'
    '<rect x="4" y="14" width="6" height="6" rx="1"/><path d="M17 14v6M14 17h6"/>'
)  # her records' menu: four squares, one of them a plus


def _page_links(hrefs: tuple[str, ...], here: str, named: bool = False) -> str:
    """Links to her pages, each with its icon; the page open now is named, not linked. `named` puts each page's name on
    hover too, for the column's row of icons when it is folded (Pim, Dec 29)."""
    names = dict(PAGES)
    hover = (lambda href: f' title="{html.escape(names[href])}"') if named else (lambda _href: "")
    return "".join(
        f'<li>{_SVG.format(ICONS[href])}<span aria-current="page"{hover(href)}>{html.escape(names[href])}</span></li>'
        if href == here
        else f'<li>{_SVG.format(ICONS[href])}<a href="{href}"{hover(href)}>{html.escape(names[href])}</a></li>'
        for href in hrefs
    )


def _nav(here: str) -> str:
    """Her pages at the top of the side column, then her sessions, then the menu of her records at its foot. A phone
    shows her sessions in that menu."""
    records = (
        f'<details class="more{" here" if here in RECORD_PAGES else ""}">'
        f'<summary title="{html.escape(fleur.RECORDS)}">{_SVG.format(GRID)}<span>{html.escape(fleur.RECORDS)}</span></summary>'
        f'<div class="menu"><nav class="records" aria-label="{html.escape(fleur.RECORDS)}">'
        f"<ul>{_page_links(RECORD_PAGES, here)}</ul></nav>"
        f'<div class="sessions narrow">{SESSIONS_SLOT}</div></div></details>'
    )
    return (
        f'<nav class="site" aria-label="Fleur\'s pages"><ul>{_page_links(MAIN_PAGES, here, named=True)}</ul></nav>'
        f'<div class="sessions wide">{SESSIONS_SLOT}</div>{records}'
    )


def sessions(diary: Diary, now: datetime) -> str:
    """Her latest daily runs, newest first, each linked to its steps when it has some to follow, or to her diary."""
    runs = diary.runs(SESSIONS_SHOWN)
    today = _manila(now).date()
    followed = diary.jobs_with_details([r.job_id for r in runs if r.job_id])
    items = []
    for r in runs:
        at = _manila(r.at)
        link = f"/diary/run?{urlencode({'job': r.job_id})}" if r.job_id in followed else "/diary"
        items.append(
            f'<li class="run">{_SVG.format(RUN)}<a href="{html.escape(link)}">'
            f'<span class="what">{html.escape(fleur.DIARY_EVENTS["wake_up"])}</span>'
            f'<span class="when">{html.escape(fleur.run_line(at.date(), today, at.hour, at.minute, r.outcome))}'
            "</span></a></li>"
        )
    return session_list(items, fleur.SESSIONS_EMPTY)


PLUS = '<path d="M12 5v14M5 12h14"/>'  # a new chat, beside its sessions (Pim, Jan 1)


def session_list(items: list[str], empty: str, new_chat: str | None = None) -> str:
    """Her sessions at the side: each item a `li`, newest first, with a + that starts a new chat when `new_chat` names
    where it opens."""
    body = f"<ul>{''.join(items)}</ul>" if items else f'<p class="none">{html.escape(empty)}</p>'
    plus = (
        f'<a class="new" href="{html.escape(new_chat)}" title="{html.escape(fleur.TRY_NEW_CHAT)}">{_SVG.format(PLUS)}'
        f"<span>{html.escape(fleur.TRY_NEW_CHAT)}</span></a>"
        if new_chat
        else ""
    )
    label = f"<span>{html.escape(fleur.SESSIONS)}</span>{plus}" if plus else html.escape(fleur.SESSIONS)
    return f'<section aria-label="{html.escape(fleur.SESSIONS)}"><p class="group">{label}</p>{body}</section>'


def with_sessions(page: bytes, runs: str) -> bytes:
    """Her runs put in their places in a page's side column, which comes before the page's own parts."""
    head, sep, rest = page.partition(b'<main class="memory" id="page">')
    return head.replace(SESSIONS_SLOT.encode(), runs.encode()) + sep + rest


def _shell(title: str, body: str, tag: str = "Fleur's notes", here: str = "/memory", head: str = "") -> bytes:
    """Her pages' frame, design E (look-and-feel.md, Her site): her name, her pages, her sessions and her records at
    the side on a wide screen and across the top on a phone, her drawing at the top of the page, then the page's title
    and what it holds above its parts. In her chat the title is for a screen reader only, her drawing stays in view
    as the chat scrolls and so does the message box, after Claude Duet (Pim, Dec 28)."""
    kind = " talk" if here == "/chat" else ""
    return (
        '<!doctype html><html lang="en"><meta charset="utf-8">'
        f"{head}"
        '<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">'
        f"<title>{html.escape(title)} · Fleur</title>"
        '<meta name="theme-color" content="#fbfaf7"><link rel="apple-touch-icon" href="/icon-180.png">'
        f"{SITE_HEAD}"
        f'<body class="site{kind}"><a class="skip" href="#page">{html.escape(fleur.SKIP_TO_PAGE)}</a>'
        f'<div class="frame"><header class="side" id="side"><div class="me">'
        f'<p class="name">{html.escape(fleur.NOTE_TITLE)}</p>'
        f'<button type="button" class="fold" id="fold" aria-controls="side" aria-expanded="true" hidden>'
        f"{_SVG.format(SIDE)}<span>{html.escape(fleur.SIDE_COLUMN)}</span></button>"
        f"</div>{_nav(here)}</header>"
        f'<main class="memory" id="page"><div class="mark">{MOVING}</div><div class="head"><h1>{html.escape(title)}</h1>'
        f'<p class="tag">{html.escape(tag)}</p></div>{body}</main></div>'
    ).encode()


def memory_page(
    book: MemoryPage, old: set[str], mint: Callable[[], str], page: int, said: str | None
) -> bytes:
    """`mint` makes the page's one-time token, called only when the page holds a form."""
    states = book.states()
    kept_n = states.get("kept", 0)
    shown = book.kept((page - 1) * PER_PAGE, PER_PAGE)
    repeats = book.repeats([n.id for n in shown])
    clashes = book.clashes() if page == 1 else []
    token = mint() if clashes else ""
    out = []
    if said in fleur.MEMORY_SAID:
        out.append(f'<p class="said" role="status">{html.escape(fleur.MEMORY_SAID[said])}</p>')
    totals = fleur.memory_counts(kept_n, states.get("forgotten", 0), states.get("merged", 0),
                                 states.get("clashing", 0))  # fmt: skip
    intro = fleur.MEMORY_INTRO if kept_n or states.get("clashing") else fleur.MEMORY_EMPTY
    out.append(f'<section><p>{html.escape(intro)}</p><p class="meta">{html.escape(totals)}</p></section>')
    if clashes:
        items = []
        for c in clashes:
            a = c.set_aside
            if c.current is None:
                items.append(
                    f'<li class="clash"><p>{html.escape(fleur.MEMORY_CLASH_ALONE)}</p>'
                    f'<div class="pick">{_note_item(a, 0, False)}'
                    f'<div class="row">{_settle_form(token, c, True, "Use it again", a.id)}'
                    f"{_settle_form(token, c, False, 'Forget it', a.id)}</div></div></li>"
                )
                continue
            k = c.current
            items.append(
                f'<li class="clash"><p>{html.escape(fleur.MEMORY_CLASH)}</p>'
                f'<div class="pick"><p class="label">In use, the newer</p>{_note_item(k, 0, k.id in old)}'
                f"{_settle_form(token, c, False, 'Keep this one', k.id)}</div>"
                f'<div class="pick"><p class="label">Set aside, the older</p>{_note_item(a, 0, False)}'
                f"{_settle_form(token, c, True, 'Use this one instead', a.id)}</div></li>"
            )
        out.append(
            f'<section aria-labelledby="settle"><h2 id="settle">To settle</h2><ul class="notes">{"".join(items)}</ul></section>'
        )
    sections: list[tuple[str, list[str]]] = []
    for n in shown:
        heading = "About you" if n.namespace == "owner" else "My own lessons"
        if not sections or sections[-1][0] != heading:
            sections.append((heading, []))
        kind = fleur.MEMORY_KINDS.get(n.kind, fleur.MEMORY_OTHER_KIND)
        group = sections[-1][1]
        if not group or group[-1][0] != kind:
            group.append((kind, []))
        group[-1][1].append(
            f"<li>{_note_item(n, repeats.get(n.id, 0), n.id in old, button=_forget_link(n))}</li>"
        )
    for i, (heading, groups) in enumerate(sections):
        parts = "".join(
            f'<h3>{html.escape(kind)}</h3><ul class="notes">{"".join(items)}</ul>' for kind, items in groups
        )
        out.append(
            f'<section aria-labelledby="s{i}"><h2 id="s{i}">{html.escape(heading)}</h2>{parts}</section>'
        )
    pages = max(1, -(-kept_n // PER_PAGE))
    if pages > 1:
        links = []
        if page > 1:
            links.append(f'<a href="/memory?page={page - 1}">Previous {PER_PAGE}</a>')
        links.append(f"<span>Page {page} of {pages}</span>")
        if page < pages:
            links.append(f'<a href="/memory?page={page + 1}">Next {PER_PAGE}</a>')
        out.append(f'<nav class="pages" aria-label="Pages of notes">{"".join(links)}</nav>')
    return _shell(fleur.MEMORY_TITLE, "".join(out))


def forget_page(n: notes_.Note, token: str) -> bytes:
    form = (
        '<form method="post" action="/memory/forget">'
        f'<input type="hidden" name="token" value="{html.escape(token)}">'
        f'<input type="hidden" name="note" value="{html.escape(n.id)}">'
        f'<div class="row"><button type="submit" class="solid">Forget it</button>'
        '<a class="pill" href="/memory">Keep it</a></div></form>'
    )
    body = (
        f'<section aria-labelledby="ask"><h2 id="ask">{html.escape(fleur.MEMORY_FORGET)}</h2>'
        f'<div class="pick">{_note_item(n, 0, False)}</div>{form}</section>'
    )
    return _shell("Forget a note", body)


def refused_page(line: str, back: str = "/memory", label: str = "Back to my notes") -> bytes:
    return _shell(
        "Nothing changed",
        f'<section><p>{html.escape(line)}</p><p><a href="{back}">{html.escape(label)}</a></p></section>',
    )


# The budget page. A line's name is the owner's own words from the sheet, escaped and shown as text.


def _pesos(centavos: int) -> str:
    return ("−" if centavos < 0 else "") + fleur.pesos(Decimal(centavos) / 100)


def _cell(column: int, text: str) -> str:
    """A number in the table, named by its heading so a phone can show it under the line's name."""
    return f'<td data-label="{html.escape(fleur.BUDGET_HEADINGS[column])}">{html.escape(text)}</td>'


def budget_page(standings: Standings, month: date | None, now: datetime) -> bytes:
    """The month asked for, or this Manila month, or the latest counted when this one isn't yet."""
    months = standings.months()
    today = now.astimezone(MANILA).date().replace(day=1)
    wanted = month or (today if today in months or not months else months[0])
    kept = standings.get(wanted)
    out = []
    if kept is None:
        line = fleur.BUDGET_NOT_KEPT if months else fleur.BUDGET_NONE
        out.append(f"<section><p>{html.escape(line)}</p></section>")
    else:
        at = _manila(kept.counted_at)
        over = sum(1 for x in kept.lines if x.spent > x.budget)
        said = fleur.budget_verdict(kept.verdict, kept.month, over, Decimal(kept.no_line) / 100)
        out.append(
            f'<section aria-labelledby="month"><h2 id="month">{kept.month:%B %Y}</h2>'
            f"<p>{html.escape(said)}</p>"
            f'<p class="meta">{html.escape(fleur.budget_counted(kept.month, at.date(), at.hour, at.minute))}</p>'
        )
        if kept.lines:
            heads = "".join(f'<th scope="col">{html.escape(h)}</th>' for h in fleur.BUDGET_HEADINGS)
            rows = []
            for x in kept.lines:
                left = fleur.budget_left(Decimal(x.budget - x.spent) / 100)
                mark = ' class="over"' if x.spent > x.budget else ""
                rows.append(
                    f'<tr{mark}><th scope="row">{html.escape(x.name)}</th>{_cell(1, _pesos(x.budget))}'
                    f"{_cell(2, _pesos(x.spent))}{_cell(3, left)}</tr>"
                )
            if kept.no_line:
                mark = ' class="over"' if kept.no_line > 0 else ""
                rows.append(
                    f'<tr{mark}><th scope="row">{html.escape(fleur.BUDGET_NO_LINE)}</th>{_cell(1, "")}'
                    f"{_cell(2, _pesos(kept.no_line))}{_cell(3, '')}</tr>"
                )
            out.append(
                f'<div class="table"><table><thead><tr>{heads}</tr></thead><tbody>{"".join(rows)}</tbody></table></div>'
            )
            if kept.pay is not None:
                total = Decimal(sum(x.budget for x in kept.lines)) / 100
                out.append(
                    f'<p class="meta">{html.escape(fleur.budget_pay(Decimal(kept.pay) / 100, total))}</p>'
                )
        out.append("</section>")
    others = [m for m in months if m != wanted]
    if others:
        links = "".join(f'<li><a href="/budget?month={m:%Y-%m}">{m:%B %Y}</a></li>' for m in others)
        out.append(
            f'<section aria-labelledby="others"><h2 id="others">{html.escape(fleur.BUDGET_OTHER_MONTHS)}</h2>'
            f'<ul class="months">{links}</ul></section>'
        )
    return _shell(fleur.BUDGET_TITLE, "".join(out), fleur.BUDGET_TAG, "/budget")


# The questions page. A shop, a line or a planner entry's title is quoted beside her sentence, as text.

CORRECTION_KINDS = (correcting.ASK_ROW, correcting.ASK_LINE)
NOTHING_KINDS = (NUDGE, *schedule.KINDS.values())  # what "Nothing to add" may clear


def _hidden(fields: dict[str, str]) -> str:
    return "".join(f'<input type="hidden" name="{k}" value="{html.escape(v)}">' for k, v in fields.items())


def _said(s: fleur.Said, most: int = 80) -> str:
    return f'<p class="text">{_with_quote(s, most)}</p>'


def checkins_page(engine, notes: Briefs, now: datetime, mint: Callable[[], str], said: str | None) -> bytes:
    """Each question waiting by now, the oldest first, as the note words it. `mint` is called only when one waits."""
    waiting = Checkins(engine).waiting(now)
    titles: dict[str, tuple[str, date, date]] = {}
    if any(kind in schedule.KINDS.values() for _, kind, _, _ in waiting):
        today = now.astimezone(MANILA).date()
        for back in range(TITLES_FROM):
            row = notes.get(date.fromordinal(today.toordinal() - back))
            for a in [] if row is None else Brief.from_row(row).asks_named:
                if a.title is not None and a.first is not None and a.last is not None:
                    titles.setdefault(a.checkin, (a.title, a.first, a.last))
    token = mint() if waiting else ""
    out = []
    if said in fleur.CHECKIN_SAID:
        out.append(f'<p class="said" role="status">{html.escape(fleur.CHECKIN_SAID[said])}</p>')
    intro = fleur.checkins_count(len(waiting)) if waiting else fleur.CHECKINS_NONE
    out.append(f"<section><p>{html.escape(intro)}</p></section>")
    items = []
    for checkin, kind, _, about_id in waiting:
        hidden = {"token": token, "checkin": checkin}
        if kind in CORRECTION_KINDS:
            a = correcting.ask(engine, checkin, kind, about_id)
            words = [fleur.why_changed(kind, a.title, a.first)]
            field = f"w-{checkin}"
            forms = (
                f'<form method="post" action="/checkins/answer">{_hidden(hidden)}'
                f'<label for="{field}">{html.escape(fleur.CHECKIN_WHY_LABEL)}</label>'
                f'<input id="{field}" name="why" type="text" maxlength="{notes_.WHY_MAX}" autocomplete="off">'
                f'<div class="row"><button type="submit" class="pill">{html.escape(fleur.CHECKIN_KEEP)}</button></div>'
                "</form>"
                f'<form method="post" action="/checkins/answer">{_hidden(hidden | {"why": ""})}'
                f'<button type="submit" class="pill">{html.escape(fleur.CHECKIN_NO_REASON)}</button></form>'
            )
        elif kind in NOTHING_KINDS:
            if kind == NUDGE:
                words = [fleur.Said(fleur.CHECKIN_NUDGE)]
            elif checkin in titles:
                title, first, last = titles[checkin]
                words = [fleur.follow_up(kind, Event("", "", first, last, title, None, (), None))]
            else:
                words = [fleur.Said(fleur.CHECKIN_UNKNOWN)]
            words.append(fleur.Said(fleur.CHECKIN_ADD_ROW))
            forms = (
                f'<form method="post" action="/checkins/nothing">{_hidden(hidden)}'
                f'<button type="submit" class="pill">{html.escape(fleur.CHECKIN_NOTHING)}</button></form>'
            )
        else:  # a kind this page doesn't know yet: shown, never answered here
            words, forms = [fleur.Said(fleur.CHECKIN_UNKNOWN)], ""
        items.append(f'<li id="{checkin}">{"".join(_said(w) for w in words)}{forms}</li>')
    if items:
        out.append(
            f'<section aria-label="{html.escape(fleur.CHECKINS_TITLE)}"><ul class="notes asks">{"".join(items)}</ul></section>'
        )
    return _shell(fleur.CHECKINS_TITLE, "".join(out), fleur.CHECKINS_TAG, "/checkins")


# Our chat. The owner's words and hers are shown as text; each number of hers is the value plain code read, and its
# source says where, in Fleur's words (fleur.chat_source).

CHAT_SHOWN = 20  # turns on the page, the latest last
CHAT_FORM_MAX = 6_000  # a token and a message of chat.MESSAGE_MAX characters, each sent as up to 9 bytes
CHAT_LOOK_AGAIN = 2  # seconds before a page with a turn still open looks again; its files are kept


def _source_words(s: dict) -> str:
    return fleur.chat_source(
        s["kind"], s["file"], s["tab"], s["place"], s["count"],
        s.get("places", ()), s.get("more", 0), s.get("typed", ()), s.get("rounded", False),
    )  # fmt: skip


_SHEET_ID = re.compile(r"[A-Za-z0-9_-]{20,128}")
_A1 = re.compile(r"[A-Z]{1,3}[1-9][0-9]{0,6}(:[A-Z]{1,3}[1-9][0-9]{0,6})?")


def _sheet_url(sheets: object, file: str, tab: str, at: str) -> str | None:
    """A link to a source's cells in Google Sheets, from the IDs kept with the turn, or None. Built here from checked
    parts only: the spreadsheet's ID, the tab's number and a range, never text from a cell or from her."""
    f = sheets.get(file) if isinstance(sheets, dict) else None
    tabs = f.get("tabs") if isinstance(f, dict) else None
    gid = tabs.get(tab) if isinstance(tabs, dict) else None
    sid = f.get("id") if isinstance(f, dict) else None
    if not (isinstance(sid, str) and _SHEET_ID.fullmatch(sid) and isinstance(gid, int) and not isinstance(gid, bool)
            and gid >= 0):  # fmt: skip
        return None
    url = f"https://docs.google.com/spreadsheets/d/{sid}/edit#gid={gid}"
    return url + f"&range={at}" if _A1.fullmatch(at or "") else url


def _links(s: dict, sheets: object) -> str:
    """A source's links to its cells: one, or one for each tab its value came from."""
    where = [(p[0], p[1], p[2][0] if p[2] else "") for p in s.get("places", ()) if len(p) == 3] or [
        (s.get("file", ""), s.get("tab", ""), s.get("place", ""))
    ]
    found = [(tab, url) for file, tab, at in where if (url := _sheet_url(sheets, file, tab, at))]
    return "".join(
        f' <a class="open" href="{html.escape(url)}" target="_blank" rel="noopener noreferrer">'
        f"{html.escape(fleur.CHAT_LINK if len(found) == 1 else fleur.CHAT_LINK_TAB.format(tab=tab))}</a>"
        for tab, url in found
    )


BOLD = re.compile(r"\*\*(?=\S)(.+?)(?<=\S)\*\*")  # **words**, within one line
LEAN = re.compile(r"(?<![*\w])\*(?=\S)([^*\n]+?)(?<=\S)\*(?![*\w])")  # *words*: shown plain, never in italics
BULLET = re.compile(r"^\s*(?:[-*•]|\d{1,2}[.)])\s+")  # a line of a list, as she may write one
HEADING = re.compile(r"^\s*#{1,6}\s+")


def _shaped(line: str) -> str:
    """One line of her reply, already escaped: **words** in bold, a heading in bold without its #s, *words* shown plain, and any star
    left over taken out, so no stars show (Pim, Dec 29: "not user friendly at all"). Her values carry no star."""
    heading = HEADING.match(line)
    line = BOLD.sub(r"<strong>\1</strong>", line[heading.end() :] if heading else line)
    line = LEAN.sub(r"\1", line).replace("**", "")
    return f"<strong>{line}</strong>" if heading and "<strong>" not in line else line


def _reply_text(shown: dict) -> str:
    """Her reply's words as the page shows them: her paragraphs, her lists as lists, her **words** in bold, and each
    number by its value in bold. Everything is escaped before it is shaped, so only <p>, <ul>, <li>, <strong> and the
    values' own <b> are ever made, and a value can't be shaped: its stars and line breaks are escaped first."""
    sources = shown["sources"]
    words = []
    for part in shown["parts"]:
        if "text" in part:
            words.append(html.escape(part["text"]))
            continue
        s = sources[part["source"] - 1]
        value = html.escape(" ".join(s["value"].split())).replace("*", "&#42;")
        kind = "num quote" if s.get("quote") else "num"
        words.append(f'<b class="{kind}">{value}</b>')
    blocks = []  # each a paragraph's lines or a list's items
    for line in "".join(words).split("\n"):
        item = BULLET.match(line)
        if not line.strip():
            blocks.append(None)
        elif item:
            if not blocks or not isinstance(blocks[-1], list):
                blocks.append([])
            blocks[-1].append(_shaped(line[item.end() :]))
        else:
            if not blocks or not isinstance(blocks[-1], str):
                blocks.append("")
                blocks[-1] = _shaped(line)
            else:
                blocks[-1] += "\n" + _shaped(line)
    shaped = [b for b in blocks if b]
    if len(shaped) == 1 and isinstance(shaped[0], str):
        return f'<p class="text">{shaped[0]}</p>'
    inner = "".join(
        f"<ul>{''.join(f'<li>{i}</li>' for i in b)}</ul>" if isinstance(b, list) else f"<p>{b}</p>"
        for b in shaped
    )
    return f'<div class="text">{inner}</div>'


def _reply(shown: dict) -> str:
    sources = shown["sources"]
    out = _reply_text(shown)
    # Under her reply, a row of icons, as in Gemini and ChatGPT (Pim, Dec 29): Copy, which /chat.js shows and does,
    # and where her numbers came from, a disclosure that needs no script, each number by its value rather than by a
    # small number beside it
    copy, done = html.escape(fleur.CHAT_COPY), html.escape(fleur.CHAT_COPIED)
    acts = (
        f'<button type="button" class="act copy" title="{copy}" data-done="{done}" hidden>'
        f'{_SVG.format(COPY)}{_SVG.format(TICK)}<span aria-live="polite">{copy}</span></button>'
    )
    if sources:
        items = "".join(
            f'<li><span class="value">{html.escape(s["value"])}</span> {html.escape(_source_words(s))}'
            f"{_links(s, shown.get('sheets'))}</li>"
            for s in sources
        )
        where = html.escape(fleur.CHAT_SOURCES)
        acts += (
            f'<details class="from"><summary class="act" title="{where}">{_SVG.format(FROM)}<span>{where}</span>'
            f'</summary><ul class="sources">{items}</ul></details>'
        )
    return out + f'<div class="acts">{acts}</div>'


def _card(
    book: Approvals, shown: dict, get_token: Callable[[], str], on_its_way: set[str]
) -> tuple[str, bool]:
    """Her card beside her reply, when she suggested a change: the proposal plain code made of it, as it stands now,
    with Approve and Not now while it waits, each for its fingerprint only, as on her changes page. Gives whether the
    worker is still on it. Nothing in her words can press a button: they are the site's, outside her reply."""
    if "card_refused" in shown:
        why = fleur.CHAT_CARD_REFUSED.get(str(shown["card_refused"]), fleur.CHAT_CARD_REFUSED_OTHER)
        return f'<p class="meta">{html.escape(why)}</p>', False
    found = shown.get("card")
    p = book.get(found) if isinstance(found, str) and PROPOSAL_ID.fullmatch(found) else None
    if p is None:
        return "", False
    if p.state == "waiting":
        body = (
            f'<p class="meta">{html.escape(fleur.CHAT_CARD_WAITING)}</p>{_again(book, p)}'
            f"{_waiting(p, get_token, '/chat')}"
        )
        busy = False
    else:
        line, buttons = _decided(book, p, on_its_way, get_token, "/chat")
        body = f'<p class="text">{html.escape(line)}</p>{_items(p)}{buttons}'
        yes = book.approval_of(p.id)
        busy = p.state == "approved" or (yes is not None and yes.id in on_its_way)
    return (
        f'<section class="card" id="c-{p.id}" aria-labelledby="h-{p.id}">'
        f'<h3 id="h-{p.id}">{html.escape(fleur.CHAT_CARD)}</h3>{body}</section>'
    ), busy


def _cells_table(head: list[str], rows: list[tuple[str, list[str]]], context: int = 0) -> str:
    """A small table of cells, every one the sheet's text or hers, shown as text. The first `context` rows are the
    sheet's as it is, in muted type, to show where the rest go."""
    th = "".join(f'<th scope="col">{html.escape(h)}</th>' for h in head)
    body = "".join(
        ('<tr class="was">' if n < context else "<tr>")
        + f'<th scope="row">{html.escape(name)}</th>'
        + "".join(
            f'<td data-label="{html.escape(h)}">{html.escape(x)}</td>'
            for h, x in zip(head[1:], xs, strict=False)
        )
        + "</tr>"
        for n, (name, xs) in enumerate(rows)
    )
    return f'<div class="table"><table><thead><tr>{th}</tr></thead><tbody>{body}</tbody></table></div>'


def _edit_items(card: sheet_edit.Card) -> str:
    """Each edit of a card, in fixed words with the tab's name, and the cells it changes: for a set, each cell from
    what it shows now to what it would hold; for new rows or a new tab, their cells; for rows taken out, what they
    show now. A formula is shown as it would be typed."""
    empty = fleur.CHAT_EDIT_EMPTY
    out = []
    for e, b in zip(card.edits, card.before, strict=True):
        count = len(e.values) if e.do == "insert_rows" else e.count
        line = f'<p class="text">{html.escape(fleur.edit_line(e.do, e.file, e.tab, e.row, count, e.range()))}</p>'
        if e.do == "set":
            rows = [
                (sheet_edit.place(e.row + dr, e.col + dc),
                 [(b.cells[dr][dc] if dr < len(b.cells) and dc < len(b.cells[dr]) else "") or empty, v.text or empty])
                for dr, r in enumerate(e.values) for dc, v in enumerate(r)
            ]  # fmt: skip
            table = _cells_table([fleur.CHAT_EDIT_CELL, fleur.CHAT_EDIT_NOW, fleur.CHAT_EDIT_AFTER], rows)
        else:
            grid = (
                [list(r) for r in b.cells]
                if e.do == "delete_rows"
                else [[v.text for v in r] for r in e.values]
            )
            first = e.row if e.do != "add_tab" else 1
            width = max((len(r) for r in grid), default=0)
            head = [fleur.CHAT_EDIT_ROW] + [sheet_edit.place(1, c)[:-1] for c in range(1, width + 1)]
            rows = [
                (str(first + i), [x or "" for x in r] + [""] * (width - len(r))) for i, r in enumerate(grid)
            ]
            above = list(b.cells[0])[:width] if e.do == "insert_rows" and e.row > 1 and b.cells else None
            if above is not None:  # the row they go under, as it shows now
                rows.insert(0, (str(e.row - 1), [x or "" for x in above] + [""] * (width - len(above))))
            table = _cells_table(head, rows, 1 if above is not None else 0) if width else ""
        out.append(f"<li>{line}{table}</li>")
    return "".join(out)


def _edit_card(book: Approvals, shown: dict, get_token: Callable[[], str]) -> tuple[str, bool]:
    """Her edit card beside her reply: every edit plain code made of what she gave, with what it changes, and Approve
    and Not now while it waits, each for its fingerprint only; then how it stands, with Undo once written. Gives
    whether the worker is still on it. Nothing in her words can press a button: they are the site's, outside her
    reply."""
    if "edit_refused" in shown:
        why = fleur.CHAT_EDIT_NOT_MADE.get(str(shown["edit_refused"]), fleur.CHAT_EDIT_NOT_MADE_OTHER)
        return f'<p class="meta">{html.escape(why)}</p>', False
    found = shown.get("edit")
    edits = Edits(book.engine)
    stored = edits.get(found) if isinstance(found, str) and EDIT_ID.fullmatch(found) else None
    if stored is None:
        return "", False
    try:
        card = stored.card
    except sheet_edit.NotAnEdit:
        return "", False
    busy, buttons = False, ""
    undoing = book.latest_about("undo_edit", stored.id)
    if stored.state == "waiting":
        line = fleur.CHAT_EDIT_WAITING + (
            " " + fleur.CHAT_EDIT_ROWS_GONE if any(e.do == "delete_rows" for e in card.edits) else ""
        )
        fields = {"token": get_token(), "edit": stored.id, "fingerprint": stored.fingerprint}
        about = f"ei-{stored.id}"
        buttons = (
            f'<div class="row">{_form("/chat/edit/approve", fields, fleur.edit_button(len(card.edits)), True, about)}'
            f"{_form('/chat/edit/decline', fields, fleur.CHANGES_NOT_NOW, about=about)}</div>"
        )
    elif stored.state == "replaced":
        line = fleur.CHAT_EDIT_REPLACED
    elif stored.state == "declined":
        line = fleur.CHAT_EDIT_DECLINED
    elif stored.state == "approved":
        busy, line = True, fleur.CHAT_EDIT_WRITING
    elif stored.state == "refused":
        line = fleur.CHAT_EDIT_REFUSED.get(stored.outcome or "", fleur.CHAT_EDIT_REFUSED_OTHER)
    elif undoing is not None and undoing.state in ("waiting", "running"):
        busy, line = True, fleur.CHAT_EDIT_UNDOING
    elif stored.state == "undone":
        kept = undoing.kept if undoing is not None else 0
        line = fleur.CHAT_EDIT_UNDONE + (" " + fleur.edit_kept(kept) if kept else "")
    else:  # applied, or stopped partway: either can be undone
        steps = edits.steps(stored.id)
        done = sum(1 for x in steps if x.state == "done")
        line = (
            fleur.CHAT_EDIT_DONE
            if stored.state == "applied"
            else fleur.CHAT_EDIT_STOPPED.format(done=done, total=len(card.edits))
        )
        if undoing is not None and undoing.state in ("stopped", "refused"):
            line = fleur.CHAT_EDIT_UNDO_FAILED
        buttons = _form("/chat/edit/undo", {"token": get_token(), "edit": stored.id}, fleur.CHAT_EDIT_UNDO,
                        about=f"ei-{stored.id}")  # fmt: skip
    return (
        f'<section class="card edit" id="e-{stored.id}" aria-labelledby="eh-{stored.id}">'
        f'<h3 id="eh-{stored.id}">{html.escape(fleur.CHAT_EDIT)}</h3>'
        f'<ol class="notes asks" id="ei-{stored.id}">{_edit_items(card)}</ol>'
        f'<p class="meta" role="status">{html.escape(line)}</p>{buttons}</section>'
    ), busy


def _log(book: Approvals, writes: LogWrites, turn_id: str, shown: dict,
         get_token: Callable[[], str]) -> tuple[str, bool]:  # fmt: skip
    """What the owner told her they paid, beside her reply: each expense as plain code checked it, and how the worker's
    writing of it stands, with Undo once it is in her log. Gives whether the worker is still on it. The shop and what
    it was are the owner's own words, shown as text; the button is the site's, outside her reply."""
    told = []
    for x in shown.get("log", ()):
        try:
            told.append(chat.Logged.from_json(x))
        except (ValueError, NotARow):
            continue
    if not told:
        return "", False
    rows = "".join(
        f"<li>{_said(fleur.chat_log_row(x.day, x.shop, x.what, x.amount, x.line), SHOWN_WHOLE)}</li>"
        for x in told
    )
    busy, button, line = False, "", fleur.CHAT_LOG_FAILED
    logging = book.latest_about("chat_log", turn_id)
    if logging is None or logging.state in ("stopped", "refused"):
        # nothing is logged until the owner says so here: her reply alone never asks the worker
        line = fleur.CHAT_LOG_ASK if logging is None else fleur.CHAT_LOG_FAILED
        button = _form("/chat/log", {"token": get_token(), "turn": turn_id}, fleur.CHAT_LOG_YES, True,
                       about=f"lr-{turn_id}")  # fmt: skip
    elif logging.state in ("waiting", "running"):
        busy, line = True, fleur.CHAT_LOG_WRITING
    elif logging is not None and logging.state == "done":
        mine = writes.of_turn(turn_id)
        w = mine[0] if mine else None
        undoing = book.latest_about("undo_log", w.id) if w is not None else None
        if w is None:
            line = fleur.CHAT_LOG_ALREADY
        elif undoing is not None and undoing.state in ("waiting", "running"):
            busy, line = True, fleur.CHAT_LOG_UNDOING
        elif w.state == "undone":
            line = fleur.CHAT_LOG_UNDONE + (" " + fleur.chat_log_kept(w.kept) if w.kept else "")
        elif w.state == "done":
            line = fleur.CHAT_LOG_UNDO_FAILED if undoing is not None else fleur.CHAT_LOG_DONE
            button = _form("/chat/undo-log", {"token": get_token(), "write": w.id}, fleur.CHAT_LOG_UNDO,
                           about=f"lr-{turn_id}")  # fmt: skip
    return (
        f'<section class="card log" id="l-{turn_id}" aria-labelledby="lh-{turn_id}">'
        f'<h3 id="lh-{turn_id}">{html.escape(fleur.CHAT_LOG)}</h3>'
        f'<ul class="notes asks" id="lr-{turn_id}">{rows}</ul>'
        f'<p class="meta" role="status">{html.escape(line)}</p>{button}</section>'
    ), busy


def _to_keep(turn_id: str, shown: dict) -> list[tuple[str, chat.Kept]]:
    """What her reply holds for the owner to keep, each with its source, the turn's ID and its number. One she
    couldn't have made is left out, and the others keep their numbers."""
    out = []
    held = shown.get("remember", ())
    for n, x in enumerate(held[: chat.REMEMBER_MAX] if isinstance(held, list) else (), 1):
        try:
            out.append((f"{turn_id}:{n}", chat.Kept.from_json(x)))
        except (ValueError, notes_.NotANote):
            continue
    return out


def _chat_note_id(source: str) -> str:
    return notes_.note_id("owner", "owner_said", "chat", source)


def _remember(book: Notes, t: ChatTurn, shown: dict, get_token: Callable[[], str], now: datetime) -> str:
    """What the owner told her to remember, beside her reply: each note quoting their words, with "Remember it" until
    they press it, within a day of her reply. A note they kept and then forgot on her memory page is never kept again
    from here: the same note is the same ID, and a forgotten one stays forgotten (Notes.add)."""
    told = _to_keep(t.id, shown)
    if not told:
        return ""
    # the owner's words whole, as the note will keep them: what they say yes to is all they see
    rows = "".join(
        f"<li>{_said(fleur.chat_remember_row(k.about, k.said), SHOWN_WHOLE)}</li>" for _, k in told
    )
    have = book.get([_chat_note_id(source) for source, _ in told])
    button, link = "", ""
    if any(n.state == "kept" for n in have.values()):
        line, link = (
            fleur.CHAT_REMEMBER_DONE,
            f'<p><a href="/memory">{html.escape(fleur.CHAT_REMEMBER_MEMORY)}</a></p>',
        )
    elif have:
        line = fleur.CHAT_REMEMBER_FORGOTTEN
    elif t.ended_at is None or not now - REMEMBER_LASTS <= t.ended_at <= now:
        line = fleur.CHAT_REMEMBER_LATE
    else:
        line = fleur.CHAT_REMEMBER_ASK
        button = _form("/chat/remember", {"token": get_token(), "turn": t.id}, fleur.CHAT_REMEMBER_YES, True,
                       about=f"rr-{t.id}")  # fmt: skip
    return (
        f'<section class="card remember" id="r-{t.id}" aria-labelledby="rh-{t.id}">'
        f'<h3 id="rh-{t.id}">{html.escape(fleur.CHAT_REMEMBER)}</h3>'
        f'<ul class="notes asks" id="rr-{t.id}">{rows}</ul>'
        f'<p class="meta" role="status">{html.escape(line)}</p>{button}{link}</section>'
    )


def _notes_among(notes: Briefs, turns: list[ChatTurn], now: datetime) -> list[tuple[datetime, str]]:
    """Her morning notes from the day of the first turn shown, or today, to today, at most CHAT_NOTES of the latest,
    each at the time it was sent (or made, before it was): the 8 AM note as her message in the chat (Pim, Dec 28).
    Today's is as things stand, as on her note's page."""
    today = _manila(now).date()
    first = min([_manila(t.asked_at).date() for t in turns] + [today])
    out = []
    for row in notes.between(first, today)[-CHAT_NOTES:]:
        brief = Brief.from_row(row)
        if row["day"] == today:
            brief = brief_now(brief, Checkins(notes.engine), now)
        out.append((row["sent_at"] or row["made_at"], _lines(brief)))
    return out


def _live(t: ChatTurn, steps: list[tuple[str, str | None, str | None]]) -> str:
    """While she works, as in ChatGPT (Pim, Dec 29): one line, what she is doing now, in place of the one before, from
    the moment you send (Pim, Dec 29: "the dot was showing for more than 5 seconds without saying anything"): waiting
    for the main Sprite, opening both files, then each line of her steps. Read to a screen reader as it changes; still
    where motion is reduced."""
    if t.state == "waiting":
        now = fleur.CHAT_NOW_AGAIN if t.tries else fleur.CHAT_NOW_WAITING
    elif not steps:
        now = fleur.CHAT_NOW_OPENING
    else:
        now = fleur.chat_now(*steps[-1])
    return f'<div class="live" role="status"><p class="now">{html.escape(now)}</p></div>'


def _worked(t: ChatTurn, steps: list[tuple[str, str | None, str | None]]) -> str:
    """Above her reply, how long she worked, folded, opening to each of her steps, as ChatGPT's "Worked for 10s". The
    lines of her start are left out: they say she was getting ready, not what she did."""
    steps = [x for x in steps if x[0] not in fleur.CHAT_NOW_HIDDEN]
    if not steps or t.ended_at is None:
        return ""
    took = fleur.chat_worked((t.ended_at - t.asked_at).total_seconds())
    lines = "".join(f"<li>{html.escape(fleur.chat_step(*x))}</li>" for x in steps)
    return f'<details class="worked"><summary>{html.escape(took)}</summary><ol class="steps">{lines}</ol></details>'


def _sent_words() -> str:
    """The words /chat.js shows the moment a message is sent, before the page comes back: the message under "You",
    and her working line under "Fleur", as the page then shows them. Fixed words, as data on the form."""
    words = {
        "you": fleur.CHAT_YOU,
        "me": fleur.CHAT_ME,
        "working": fleur.CHAT_NOW_WAITING,
        "busy": fleur.CHAT_BUSY,
    }
    return "".join(f' data-{k}="{html.escape(v)}"' for k, v in words.items())


def chat_page(
    chats: Chats, mint: Callable[[], str], book: Approvals | None = None, said: str | None = None,
    notes: Briefs | None = None, now: datetime | None = None,
) -> tuple[bytes, bool]:  # fmt: skip
    """The chat, oldest first, with each morning's note among the turns by its time and each day named, her cards
    with their buttons, and the form for the next message. Gives whether a turn is still open or a card's change is on
    its way, as the page then looks again by itself. `mint` is called once, for the page's one-time token."""
    now = now or datetime.now(UTC)
    turns = chats.latest(CHAT_SHOWN)
    morning = _notes_among(notes, turns, now) if notes is not None else []
    today = _manila(now).date()
    last_day: list[date] = []

    def day_of(moment: datetime, with_time: bool) -> str:
        """The day's name above its first message, and above each note with its time."""
        at = _manila(moment)
        if not with_time and last_day and last_day[-1] == at.date():
            return ""
        last_day.append(at.date())
        name = fleur.when(at.date(), today, *((at.hour, at.minute) if with_time else ()))
        return f'<li class="day"><p>{html.escape(name)}</p></li>'

    def notes_until(moment: datetime | None) -> list[str]:
        out = []
        while morning and (moment is None or _manila(morning[0][0]) <= _manila(moment)):
            at, lines = morning.pop(0)
            out.append(day_of(at, True))
            out.append(
                f'<li class="her note"><p class="who">{html.escape(fleur.CHAT_ME)}</p>'
                f'<div class="text note">{lines}</div></li>'
            )
        return out

    on_its_way = book.waiting_about() if book is not None else set()
    token, busy = "", False

    def get_token() -> str:
        nonlocal token
        token = token or mint()
        return token

    items = []
    for i, t in enumerate(turns):
        last = ' id="latest"' if i == len(turns) - 1 else ""
        items += notes_until(t.asked_at)
        items.append(day_of(t.asked_at, False))
        items.append(
            f'<li class="you"{last}><p class="who">{html.escape(fleur.CHAT_YOU)}</p>'
            f'<p class="text">{html.escape(t.text)}</p></li>'
        )
        if t.state in ("waiting", "working"):
            steps = chats.steps(t.id) if t.state == "working" else []
            body = _live(t, steps)
        elif t.state == "answered":
            shown = t.shown()
            body = _worked(t, chats.steps(t.id)) + _reply(shown)
            if book is not None:
                card, on_it = _card(book, shown, get_token, on_its_way)
                body, busy = body + card, busy or on_it
                card, on_it = _edit_card(book, shown, get_token)
                body, busy = body + card, busy or on_it
                log, on_it = _log(book, LogWrites(book.engine), t.id, shown, get_token)
                body, busy = body + log, busy or on_it
                body += _remember(Notes(book.engine), t, shown, get_token, datetime.now(UTC))
        else:
            body = f'<p class="text">{html.escape(fleur.CHAT_FAILED.get(t.why or "", fleur.CHAT_FAILED_OTHER))}</p>'
        items.append(f'<li class="her"><p class="who">{html.escape(fleur.CHAT_ME)}</p>{body}</li>')
    items += notes_until(None)
    items = [x for x in items if x]
    open_ = (bool(turns) and turns[-1].state in ("waiting", "working")) or busy
    if not items:  # an empty chat: what she can do, as her first message
        intro = html.escape(fleur.CHAT_INTRO)
        items = [
            f'<li class="her"><p class="who">{html.escape(fleur.CHAT_ME)}</p><p class="text">{intro}</p></li>'
        ]
    out = ['<div id="talk">']
    if said in fleur.CHANGES_SAID:
        out.append(f'<p class="said" role="status">{html.escape(fleur.CHANGES_SAID[said])}</p>')
    if items:
        out.append(
            f'<section aria-label="{html.escape(fleur.CHAT_TITLE)}"><ol class="chat">{"".join(items)}</ol></section>'
        )
    # The message box: Enter sends and Shift+Enter starts a new line, by /chat.js (Pim, Dec 28). While she answers it
    # stays in view, greyed and with no form, since a second message waits for the first
    label = f'<label for="message">{html.escape(fleur.CHAT_LABEL)}</label>'
    arrow = f"{_SVG.format(SEND)}<span>{html.escape(fleur.CHAT_SEND)}</span>"
    if open_:
        out.append(
            f'<section class="compose"><div class="box asks">{label}'
            f'<textarea id="message" rows="1" disabled placeholder="{html.escape(fleur.CHAT_BUSY)}"></textarea>'
            f'<button type="button" class="send" disabled>{arrow}</button></div></section>'
        )
    else:
        out.append(
            f'<section class="compose"><form method="post" action="/chat/send" class="box asks"{_sent_words()}>'
            f"{_hidden({'token': get_token()})}{label}"
            f'<textarea id="message" name="text" rows="1" maxlength="{chat.MESSAGE_MAX}" required '
            f'enterkeyhint="send" placeholder="{html.escape(fleur.CHAT_PLACEHOLDER)}"></textarea>'
            f'<button type="submit" class="send">{arrow}</button></form></section>'
        )
    out.append("</div>")
    # While she answers, /chat.js looks at /chat again and swaps in what changed, so the page never loads again (Pim,
    # Dec 29). With no script, the page loads again by itself: each look a new address, so the browser loads it rather
    # than only moving to #latest, as it does for an address that differs from the one shown by its # part alone
    look = int(now.timestamp())
    head = (
        f'<noscript><meta http-equiv="refresh" content="{CHAT_LOOK_AGAIN};url=/chat?look={look}#latest"></noscript>'
        if open_
        else ""
    )
    head += f'<script src="{asset("/chat.js")}" defer></script>'
    return _shell(fleur.CHAT_TITLE, "".join(out), fleur.CHAT_TAG, "/chat", head), open_


# What's coming: her last look-ahead's costs with no budget line, worded as on the note's page.


def coming_page(looks: Looks) -> bytes:
    """Her last look-ahead, when it read the planner, and each cost it found with no line, soonest first."""
    look = looks.latest()
    if look is None:
        return _shell(fleur.COMING_TITLE, f"<section><p>{html.escape(fleur.COMING_NONE)}</p></section>",
                      fleur.COMING_TAG, "/coming")  # fmt: skip
    at = _manila(look.read_at)
    read = fleur.coming_read(at.date(), at.hour, at.minute, lookahead.window_end(look.day))
    out = [
        f'<section><p>{html.escape(fleur.coming_count(look.coming))}</p><p class="meta">{html.escape(read)}</p>'
    ]
    items = [_said(fleur.coming_said(c.title, c.first, c.last, c.centavos, c.basis)) for c in look.costs]
    if items:
        out.append(f'<ul class="notes asks">{"".join(f"<li>{i}</li>" for i in items)}</ul>')
    if look.coming > len(look.costs):
        out.append(f'<p class="meta">{html.escape(fleur.coming_more(look.coming - len(look.costs)))}</p>')
    out.append("</section>")
    return _shell(fleur.COMING_TITLE, "".join(out), fleur.COMING_TAG, "/coming")


# The diary page: names of our code and numbers only, as the diary holds nothing else.

DIARY_PAGE = 100  # lines a page


def _diary_item(line: DiaryLine, follow: bool = False, in_run: bool = False) -> str:
    """One diary line: its time, what it was, what started it and how it ended, a summary, why it ended so with the
    safety rule behind it, its cost and every count. `follow` links a line to its run's own page, where its steps can
    be followed. `in_run` leaves out what started a step or a call, which the run's own line says."""
    at = _manila(line.at)
    event = fleur.DIARY_EVENTS.get(line.event, line.event)
    calls = (
        fleur.DIARY_CALL_OUTCOMES if line.event in DETAIL
        else fleur.DIARY_PROOF_OUTCOMES if line.event in fleur.DIARY_PROOF_EVENTS
        else {}
    )  # fmt: skip
    outcome = calls.get(line.outcome) or fleur.DIARY_OUTCOMES.get(line.outcome, line.outcome)
    started = fleur.DIARY_STARTED.get(line.started_by, line.started_by)
    if in_run and line.event in DETAIL:
        head = f"{fleur.clock(at.hour, at.minute)} · {event}: {outcome}."
    else:
        head = f"{fleur.clock(at.hour, at.minute)} · {event}, {started}: {outcome}."
    summary = fleur.diary_summary(line.event, line.counts)
    parts = [f'<p class="text">{html.escape(head)}</p>']
    if summary:
        parts.append(f'<p class="meta">{html.escape(summary)}</p>')
    for said, rule in fleur.diary_why(line.event, line.counts, line.outcome):
        parts.append(f'<p class="why">{html.escape(fleur.diary_said_why(said, rule))}</p>')
    if line.cost or line.tokens_in or line.tokens_out:
        parts.append(
            f'<p class="meta">{html.escape(fleur.diary_cost(line.cost, line.tokens_in, line.tokens_out))}</p>'
        )
    if follow and line.job_id:
        link = f"/diary/run?{urlencode({'job': line.job_id})}"
        parts.append(
            f'<p class="meta"><a href="{html.escape(link)}">{html.escape(fleur.DIARY_FOLLOW)}</a></p>'
        )
    if line.counts or line.ids:
        rows = "".join(f"<dt>{html.escape(k)}</dt><dd>{v:,}</dd>" for k, v in sorted(line.counts.items()))
        # a run's receipts and writes, a fork, a proposal, a yes and the fingerprint it was given for
        if line.ids:
            ids = "".join(f'<span class="id">{html.escape(i)}</span> ' for i in line.ids)
            rows += f"<dt>{html.escape(fleur.DIARY_IDS)}</dt><dd>{ids.strip()}</dd>"
        parts.append(
            f"<details><summary>{html.escape(fleur.DIARY_COUNTS)}</summary><dl>{rows}</dl></details>"
        )
    return f"<li>{''.join(parts)}</li>"


def diary_page(diary: Diary, page: int) -> bytes | None:
    """One page of the diary, or None past its last. A run's steps and calls are on its own page (`diary_run`)."""
    total = diary.count(details=False)
    pages = max(1, -(-total // DIARY_PAGE))
    if page > pages:
        return None
    out = [f"<section><p>{html.escape(fleur.DIARY_INTRO if total else fleur.DIARY_EMPTY)}</p></section>"]
    if total:
        out.append(f'<p class="meta"><a href="/diary/proof">{html.escape(fleur.DIARY_PROOF_LINK)}</a></p>')
    lines = diary.recent(DIARY_PAGE, (page - 1) * DIARY_PAGE, details=False)
    out += _diary_days(diary, lines)
    out += _diary_pages("/diary", page, pages)
    return _shell(fleur.DIARY_TITLE, "".join(out), fleur.DIARY_TAG, "/diary")


FOLLOWED = ("wake_up", *fleur.DIARY_PROOF_EVENTS)  # lines that link to their job's own page


def _diary_days(diary: Diary, lines: list[DiaryLine], proof: bool = False) -> list[str]:
    """The lines by Manila day. A run's line, an answer of the owner's and what became of it link to the job's own page
    when it has steps or calls to follow; on the proof's page, every line does, a refused call included."""
    followed = diary.jobs_with_details(sorted({line.job_id for line in lines if line.job_id}))
    days: list[tuple[date, list[str]]] = []
    for line in lines:
        at = _manila(line.at)
        if not days or days[-1][0] != at.date():
            days.append((at.date(), []))
        follow = (proof or line.event in FOLLOWED) and line.job_id in followed
        days[-1][1].append(_diary_item(line, follow))
    return [
        f'<section aria-labelledby="d{i}"><h2 id="d{i}">{day:%A}, {fleur.day(day)}</h2>'
        f'<ul class="notes">{"".join(items)}</ul></section>'
        for i, (day, items) in enumerate(days)
    ]


def _diary_pages(path: str, page: int, pages: int) -> list[str]:
    if pages <= 1:
        return []
    links = []
    if page > 1:
        links.append(f'<a href="{path}?page={page - 1}">Newer</a>')
    links.append(f"<span>Page {page} of {pages}</span>")
    if page < pages:
        links.append(f'<a href="{path}?page={page + 1}">Older</a>')
    return [f'<nav class="pages" aria-label="Pages of my diary">{"".join(links)}</nav>']


def proof_page(diary: Diary, page: int) -> bytes | None:
    """Only the owner's answers, what the worker did with each, and what was refused or held back, a run's steps and
    calls included, each with why (build plan, Phase 8, task 6). None past its last page."""
    events, reasons = fleur.DIARY_PROOF_EVENTS, fleur.DIARY_WHY_NAMES
    total = diary.proof_count(events, reasons)
    pages = max(1, -(-total // DIARY_PAGE))
    if page > pages:
        return None
    out = [
        (
            f"<section><p>{html.escape(fleur.DIARY_PROOF_INTRO if total else fleur.DIARY_PROOF_EMPTY)}</p>"
            f'<p class="meta">{html.escape(fleur.DIARY_PROOF_CAP.format(n=REFUSED_FORMS_A_DAY))}</p>'
            f'<p class="meta"><a href="/diary">{html.escape(fleur.DIARY_BACK)}</a></p></section>'
        )
    ]
    out += _diary_days(diary, diary.proof(events, reasons, DIARY_PAGE, (page - 1) * DIARY_PAGE), proof=True)
    out += _diary_pages("/diary/proof", page, pages)
    return _shell(fleur.DIARY_PROOF_TITLE, "".join(out), fleur.DIARY_PROOF_TAG, "/diary")


def _her_code(chats: Chats | None, job_id: str) -> str:
    """For a turn of our chat, the code she ran for it, kept with the turn (`services.chat.run_turn`)."""
    turn = chats.get(job_id) if chats is not None else None
    shown = turn.shown() if turn is not None else None
    if not shown or not shown.get("code"):
        return ""
    pieces = "".join(
        f'<li><p class="meta">{html.escape(fleur.DIARY_CODE_RESULT.format(n=int(c["result"])))}</p>'
        f'<pre class="code"><code>{html.escape(str(c["code"]))}</code></pre></li>'
        for c in shown["code"]
        if isinstance(c, dict) and isinstance(c.get("result"), int)
    )
    cut = f'<p class="meta">{html.escape(fleur.DIARY_CODE_CUT)}</p>' if shown.get("code_cut") else ""
    return (
        f'<section aria-labelledby="c0"><h2 id="c0">{html.escape(fleur.DIARY_CODE_TITLE)}</h2>'
        f'<p>{html.escape(fleur.DIARY_CODE_INTRO)}</p><ol class="notes">{pieces}</ol>{cut}</section>'
    )


def diary_run(diary: Diary, job_id: str, chats: Chats | None = None) -> bytes | None:
    """Every line of one run in the order it was written, or None when it has none (build plan, Phase 7, task 1). A
    turn of our chat also shows the code she ran for it."""
    lines = diary.of_job(job_id)
    if not lines:
        return None
    first = _manila(lines[0].at)
    body = (
        f"<section><p>{html.escape(fleur.DIARY_RUN_INTRO)}</p>"
        f'<p class="meta"><a href="/diary">{html.escape(fleur.DIARY_BACK)}</a></p></section>'
        f'<section aria-labelledby="r0"><h2 id="r0">{first:%A}, {fleur.day(first.date())}</h2>'
        f'<ol class="notes">{"".join(_diary_item(line, in_run=True) for line in lines)}</ol></section>'
        f"{_her_code(chats, job_id)}"
    )
    return _shell(fleur.DIARY_RUN_TITLE, body, fleur.DIARY_RUN_TAG, "/diary")


# Changes to the sheet: what waits for the owner's yes, what became of each, and her log by day. A line's name and a
# cell's text are the sheet's own, escaped and quoted beside her sentence.


def _form(action: str, fields: dict[str, str], label: str, solid: bool = False, about: str = "") -> str:
    described = f' aria-describedby="{about}"' if about else ""
    return (
        f'<form method="post" action="{action}">{_hidden(fields)}'
        f'<button type="submit" class="{"solid" if solid else "pill"}"{described}>{html.escape(label)}</button></form>'
    )


def _items(p: Proposed) -> str:
    out = []
    for item in p.proposal.items:
        said = fleur.change_item(item.before, Decimal(item.after))
        out.append(f"<li>{_said(fleur.Said(said.text, item.line))}</li>")
    return f'<ul class="notes asks" id="i-{p.id}">{"".join(out)}</ul>'


def _decided(book: Approvals, p: Proposed, on_its_way: set[str], get_token: Callable[[], str],
             at: str) -> tuple[str, str]:  # fmt: skip
    """How a change the owner answered stands, in Fleur's words, with the buttons it still has, which post to `at`
    (her changes page's own, or her chat's)."""
    yes = book.approval_of(p.id)
    rows = [] if yes is None else book.changes(yes.id)
    busy = yes is not None and yes.id in on_its_way
    buttons = ""
    if p.state == "approved":
        line = fleur.CHANGES_ON_ITS_WAY
    elif busy:  # a finish or an undo the worker hasn't done yet
        line = fleur.CHANGES_WORKING
    elif p.state == "applied":
        line = fleur.change_applied(p.cells, _manila(p.decided_at).date())
        buttons = _form(f"{at}/undo", {"token": get_token(), "approval": yes.id}, fleur.CHANGES_UNDO,
                        about=f"i-{p.id}")  # fmt: skip
    elif p.state == "stopped":
        line = fleur.change_stopped(sum(r.state == "done" for r in rows), p.cells)
        fields = {"token": get_token(), "approval": yes.id}
        buttons = (
            f'<div class="row">{_form(f"{at}/finish", fields, fleur.CHANGES_FINISH, about=f"i-{p.id}")}'
            f"{_form(f'{at}/undo', fields, fleur.CHANGES_UNDO, about=f'i-{p.id}')}</div>"
        )
    elif p.state == "undone":
        line = fleur.change_undone(len(rows), sum(r.kept for r in rows))
    elif p.state == "declined":
        line = fleur.change_declined(_manila(p.decided_at).date())
    elif p.state == "replaced":
        line = fleur.CHAT_CARD_REPLACED
    else:  # refused: the worker's word for why is on its job
        why = next((j.outcome for j in book.jobs(50) if j.about == (yes.id if yes else "")), None)
        line = fleur.CHANGES_REFUSED.get(why or "", fleur.CHANGES_REFUSED_OTHER)
    return line, buttons


def _again(book: Approvals, p: Proposed) -> str:
    """For a change waiting again: the owner's yes found the sheet unreadable, so nothing changed."""
    last = book.approval_of(p.id)
    if last is None or last.outcome != "unavailable":
        return ""
    return f'<p class="meta">{html.escape(fleur.CHANGES_AGAIN)}</p>'


def _waiting(p: Proposed, get_token: Callable[[], str], at: str) -> str:
    """A change waiting for the owner's yes: each line from what it gets now to what it would get, and the yes and
    the not now, each for this proposal's fingerprint only."""
    fields = {"token": get_token(), "proposal": p.id, "fingerprint": p.fingerprint}
    return (
        f"{_items(p)}"
        f'<div class="row">{_form(f"{at}/approve", fields, fleur.change_button(p.cells), True, f"i-{p.id}")}'
        f"{_form(f'{at}/decline', fields, fleur.CHANGES_NOT_NOW, about=f'i-{p.id}')}</div>"
    )


def changes_page(engine, mint: Callable[[], str], now: datetime, said: str | None) -> bytes:
    """`mint` makes the page's one-time token, called only when the page holds a form."""
    book, writes = Approvals(engine), LogWrites(engine)
    waiting, decided = book.waiting(), book.decided(DECIDED_SHOWN)
    on_its_way = book.waiting_about()
    days = writes.days(LOG_DAYS, now - timedelta(days=LOG_DAYS))
    token = ""

    def get_token() -> str:
        nonlocal token
        token = token or mint()
        return token

    out = ['<div id="talk">']
    if said in fleur.CHANGES_SAID:
        out.append(f'<p class="said" role="status">{html.escape(fleur.CHANGES_SAID[said])}</p>')
    if not waiting:
        out.append(f"<section><p>{html.escape(fleur.CHANGES_NONE)}</p></section>")
    for p in waiting:
        out.append(
            f'<section aria-labelledby="w-{p.id}"><h2 id="w-{p.id}">{html.escape(fleur.CHANGES_WAITING)}</h2>'
            f"{_again(book, p)}{_waiting(p, get_token, '/changes')}"
            f'<p class="meta">{html.escape(fleur.CHANGES_UNDO_LATER)}</p></section>'
        )
    if decided:
        items = []
        for p in decided:
            line, buttons = _decided(book, p, on_its_way, get_token, "/changes")
            items.append(f'<li><p class="text">{html.escape(line)}</p>{_items(p)}{buttons}</li>')
        out.append(
            f'<section aria-labelledby="decided"><h2 id="decided">{html.escape(fleur.CHANGES_DECIDED)}</h2>'
            f'<ul class="notes">{"".join(items)}</ul></section>'
        )
    log = [f"<p>{html.escape(fleur.CHANGES_LOG_INTRO)}</p>"]
    if not days:
        log.append(f'<p class="meta">{html.escape(fleur.CHANGES_LOG_NONE)}</p>')
    else:
        items = []
        for d, _, rows in days:
            if d.isoformat() in on_its_way:
                act = f'<p class="meta">{html.escape(fleur.CHANGES_UNDOING_DAY)}</p>'
            else:
                act = (
                    f'<p><a class="pill" href="/changes/undo-day?{urlencode({"day": d.isoformat()})}"'
                    f' aria-describedby="d-{d.isoformat()}">{html.escape(fleur.CHANGES_UNDO_DAY)}</a></p>'
                )
            items.append(
                f'<li><p class="text" id="d-{d.isoformat()}">{html.escape(fleur.log_day(d, rows))}</p>{act}</li>'
            )
        log.append(f'<ul class="notes">{"".join(items)}</ul>')
    out.append(
        f'<section aria-labelledby="log"><h2 id="log">{html.escape(fleur.CHANGES_LOG)}</h2>{"".join(log)}</section>'
    )
    return _shell(fleur.CHANGES_TITLE, "".join(out), fleur.CHANGES_TAG, "/changes")


def undo_day_page(on: date, rows: int, token: str) -> bytes:
    form = (
        '<form method="post" action="/changes/undo-day">'
        f"{_hidden({'token': token, 'day': on.isoformat()})}"
        f'<div class="row"><button type="submit" class="solid">{html.escape(fleur.CHANGES_UNDO_DAY)}</button>'
        f'<a class="pill" href="/changes">{html.escape(fleur.CHANGES_KEEP_DAY)}</a></div></form>'
    )
    body = f"<section><p>{html.escape(fleur.undo_day_ask(on, rows))}</p>{form}</section>"
    return _shell(fleur.CHANGES_UNDO_DAY, body, fleur.CHANGES_TAG, "/changes")


# Her limits and the pause (services/limits.py): the switch, the day's use against each limit, and the runs one stopped.
# Counts and our own words only

STOPS_SHOWN = 5  # runs a limit or the pause stopped, newest first
STOPS_LOOKED = 500  # diary lines looked back through for them, a run's steps and calls aside


def _stops(diary: Diary) -> list[tuple[DiaryLine, list[str]]]:
    """The latest runs that a limit or the pause stopped, each with what stopped it, in her words."""
    found = []
    for line in diary.recent(STOPS_LOOKED, details=False):
        if line.event != "wake_up":
            continue
        why = [said for count, said in fleur.LIMITS_STOPPED if line.counts.get(count)]
        if why:
            found.append((line, why))
        if len(found) == STOPS_SHOWN:
            break
    return found


def _limits_source(found: limiting.Read) -> str:
    if found.source == "file" and found.at is not None:
        at = _manila(found.at)
        return fleur.limits_from_file(at.date(), at.hour, at.minute)
    return fleur.LIMITS_REFUSED if found.source == "refused" else fleur.LIMITS_FROM_CODE


def limits_page(
    engine, mint: Callable[[], str], now: datetime, said: str | None, live: limiting.LiveLimits
) -> bytes:
    """`mint` makes the page's one-time token for its one form. `live` is read once for the page."""
    switch, used, found = Pauses(engine).now(), limiting.use(engine, now), live.read()
    limits = found.limits
    out = []
    if said in fleur.LIMITS_SAID:
        out.append(f'<p class="said" role="status">{html.escape(fleur.LIMITS_SAID[said])}</p>')
    if switch.paused and switch.at is not None:
        at = _manila(switch.at)
        line = fleur.limits_paused(at.date(), at.hour, at.minute, switch.by == "site")
        button = _form("/limits/resume", {"token": mint()}, fleur.LIMITS_RESUME, True, "p-does")
    else:
        line = fleur.LIMITS_WORKING
        button = _form("/limits/pause", {"token": mint()}, fleur.LIMITS_PAUSE, True, "p-does")
    out.append(
        f'<section aria-labelledby="sw"><h2 id="sw">{html.escape(fleur.LIMITS_SWITCH)}</h2>'
        f'<p>{html.escape(line)}</p><p class="meta" id="p-does">{html.escape(fleur.LIMITS_PAUSE_DOES)}</p>'
        f'<p class="meta">{html.escape(fleur.LIMITS_PAUSE_KEEPS)}</p>{button}</section>'
    )
    today = [
        fleur.limits_spent(used.spent_today, limits.dollars_a_day),
        fleur.limits_spent_hour(used.spent_this_hour, limits.dollars_an_hour),
        fleur.limits_calls(used.composio_today, limits.composio_a_day, "your email and sheets"),
        fleur.limits_calls(used.pinecone_today, limits.pinecone_a_day, "my memory"),
    ]
    if used.agentmail_today:  # only for an owner who forwards receipts to her own inbox
        today.append(
            fleur.limits_calls(used.agentmail_today, limits.agentmail_a_day, "the receipts you forward me")
        )
    items = "".join(f'<li><p class="text">{html.escape(t)}</p></li>' for t in today)
    out.append(
        f'<section aria-labelledby="today"><h2 id="today">{html.escape(fleur.LIMITS_TODAY)}</h2>'
        f'<ul class="notes">{items}</ul><p class="meta">{html.escape(fleur.LIMITS_ROOM)}</p>'
        f'<p class="meta">{html.escape(fleur.LIMITS_DAY)}</p>'
        f'<p class="meta">{html.escape(_limits_source(found))}</p></section>'
    )
    stops = []
    for run, why in _stops(Diary(engine)):
        at = _manila(run.at)
        follow = ""
        if run.job_id:
            link = f"/diary/run?{urlencode({'job': run.job_id})}"
            follow = (
                f'<p class="meta"><a href="{html.escape(link)}">{html.escape(fleur.LIMITS_FOLLOW)}</a></p>'
            )
        stops.append(
            f'<li><p class="text">{html.escape(fleur.limits_stopped(at.date(), at.hour, at.minute, why))}</p>'
            f"{follow}</li>"
        )
    body = f'<ul class="notes">{"".join(stops)}</ul>' if stops else f"<p>{html.escape(fleur.LIMITS_NONE)}</p>"
    out.append(
        f'<section aria-labelledby="stops"><h2 id="stops">{html.escape(fleur.LIMITS_STOPS)}</h2>{body}</section>'
    )
    return _shell(fleur.LIMITS_TITLE, "".join(out), fleur.LIMITS_TAG, "/limits")


def memory_form(raw: bytes, names: tuple[str, ...]) -> dict[str, str]:
    """A memory form's fields, each exactly once and nothing else. Raises ValueError."""
    fields = parse_qs(
        raw.decode("ascii"), keep_blank_values=True, strict_parsing=True, max_num_fields=len(names)
    )
    if set(fields) != set(names) or any(len(v) != 1 for v in fields.values()):
        raise ValueError("fields")
    return {k: v[0] for k, v in fields.items()}


def app(
    config: OwnerSettings | None = None,
    data_dir: Path | None = None,
    limits: limiting.LiveLimits | None = None,
) -> FastAPI:
    config = config or OwnerSettings()
    path = owner_db(data_dir or Settings().data_dir)
    upgrade_owner(path)
    engine = open_db(path)
    notes, phones = Briefs(engine), PushSubscriptions(engine)
    tokens, memory, book = FormTokens(engine), MemoryPage(engine), Notes(engine)
    standings, diary, looks = Standings(engine), Diary(engine), Looks(engine)
    # the numbers her daily run works under, read again for each page from the same file (services/limits.py)
    limits = limits or limiting.LiveLimits()
    api = FastAPI(title="Fleur", docs_url=None, redoc_url=None, openapi_url=None)

    def answer(
        body: bytes,
        kind: str,
        policy: str = NONE,
        status: int = 200,
        referrer: str = "no-referrer",
        location: str | None = None,
        cache: str = "no-store",
    ) -> Response:
        headers = {
            "Cache-Control": cache,
            "X-Content-Type-Options": "nosniff",
            "Referrer-Policy": referrer,
            "Content-Security-Policy": policy,
            "Cross-Origin-Opener-Policy": "same-origin",
        }
        if location is not None:
            headers["Location"] = location
        return Response(body, status, media_type=kind, headers=headers)  # fmt: skip

    def memory_answer(body: bytes, status: int = 200, policy: str = MEMORY) -> Response:
        # A form sends the site's own Origin only from a page whose referrer policy lets it (Fetch, Origin header)
        body = with_sessions(body, sessions(diary, datetime.now(UTC)))
        return answer(body, "text/html; charset=utf-8", policy, status, referrer="same-origin")

    def from_her_page(request: Request) -> bool:
        """The site's own Origin, and, when the browser says, a request from this site's own page."""
        return (
            bool(config.site)
            and request.headers.get("origin") == config.site
            and request.headers.get("sec-fetch-site", "same-origin") == "same-origin"
        )

    def a_page(request: Request) -> bool:
        """Opened as a page, not loaded by another site as an image, script or frame, which would only make tokens
        that push the owner's own out (FormTokens.MOST)."""
        return request.headers.get("sec-fetch-dest", "document") == "document"

    def her_script(request: Request) -> bool:
        """Fetched by her own page's script, as /chat.js looks at her chat again: the browser says so, and no other
        site can (Sec-Fetch headers are the browser's own)."""
        h = request.headers
        return (
            h.get("sec-fetch-dest") == "empty"
            and h.get("sec-fetch-site") == "same-origin"
            and h.get("sec-fetch-mode") in ("cors", "same-origin")
        )

    def refused_form(request: Request, why: str) -> None:
        """A form refused here, as a `refusal` line: which form, by its address, and why, as a word of ours. Never
        what it carried or where it came from. At most REFUSED_FORMS_A_DAY a Manila day, counted from the diary."""
        now = datetime.now(UTC)
        if diary.named_since("refusal", ("form_*",), limiting.day_start(now)) >= REFUSED_FORMS_A_DAY:
            return
        name = re.sub(r"[/-]", "_", request.url.path.strip("/"))
        refusal(engine, now, f"form_{name if FORM_NAME.fullmatch(name) else 'other'}", why, "browser")

    async def form(
        request: Request, names: tuple[str, ...], most: int = FORM_MAX, back: tuple[str, str] | None = None
    ) -> dict[str, str] | Response:
        """The form's fields once it came from her page with a token good for it, or the answer that refuses it, with
        its line in her diary. Her forms share one kind of token, "memory", from when the memory page's were the only
        ones."""

        def refused(line: str, status: int, why: str) -> Response:
            refused_form(request, why)
            return memory_answer(refused_page(line, *(back or ())), status)

        if not from_her_page(request):
            return refused(fleur.MEMORY_NOT_OURS, 403, "not_her_page")
        size = request.headers.get("content-length", "")
        kind = request.headers.get("content-type", "").split(";")[0].strip()
        if kind != "application/x-www-form-urlencoded" or not size.isdigit() or not 0 < int(size) <= most:
            return refused(fleur.MEMORY_NOT_OURS, 400, "not_a_form")
        raw = await request.body()
        try:
            if len(raw) > most:
                raise ValueError("too big")
            fields = memory_form(raw, names)
        except (ValueError, UnicodeDecodeError):
            return refused(fleur.MEMORY_NOT_OURS, 400, "not_a_form")
        if not tokens.use("memory", fields["token"], datetime.now(UTC)):
            return refused(fleur.MEMORY_STALE, 403, "stale")
        return fields

    def back(said: str) -> Response:
        return answer(b"", "text/plain", status=303, location=f"/memory?{urlencode({'said': said})}")

    def todays_row() -> dict | None:
        return notes.get(datetime.now(UTC).astimezone(MANILA).date())

    def today() -> Brief | None:
        row = todays_row()
        return None if row is None else brief_now(Brief.from_row(row), Checkins(engine), datetime.now(UTC))

    @api.get("/note.json")
    def note() -> Response:
        row = todays_row()
        found = None if row is None else note_json(today(), row["made_at"])
        if found is None:
            return answer(b'{"detail":"no note yet today"}', "application/json", status=404)
        return answer(json.dumps(found, ensure_ascii=False).encode(), "application/json")

    @api.get("/")
    @api.get("/iphone")
    def iphone() -> Response:
        return answer(page(today(), _key(config.public_key), True), "text/html", PAGE.format(frame="'none'"))

    @api.get("/panel")
    def panel() -> Response:
        return answer(panel_page(today()), "text/html", PANEL.format(frame=config.add_on))

    def served(name: str):
        body, version = STATIC[name]

        def serve(request: Request) -> Response:
            # kept only at its version's own address, so an old page never keeps a new file under an old name
            kept = name in KEPT and request.query_params.get("v") == version
            return answer(body, TYPES[name], cache=KEEP if kept else "no-store")

        return serve

    for name in TYPES:
        api.get(name)(served(name))

    async def push_body(request: Request) -> bytes | Response:
        """A push form's body once it came from her own page: same site, JSON, small. Or the answer that refuses it."""
        if not from_her_page(request):
            refused_form(request, "not_her_page")
            return answer(b"not from her page", "text/plain", status=403)
        size = request.headers.get("content-length", "")
        kind = request.headers.get("content-type", "").split(";")[0].strip()
        if kind != "application/json" or not size.isdigit() or not 0 < int(size) <= BODY_MAX:
            refused_form(request, "not_a_form")
            return answer(b"not a push address", "text/plain", status=400)
        raw = await request.body()
        if len(raw) > BODY_MAX:
            refused_form(request, "not_a_form")
            return answer(b"not a push address", "text/plain", status=400)
        return raw

    @api.post("/push/subscribe")
    async def subscribe(request: Request) -> Response:
        raw = await push_body(request)
        if isinstance(raw, Response):
            return raw
        try:
            endpoint, p256dh, auth = subscription(raw)
            phones.add(endpoint, p256dh, auth, datetime.now(UTC))
        except (ValueError, KeyError, TypeError, binascii.Error):
            return answer(b"not a push address", "text/plain", status=400)
        return answer(b"", "text/plain", status=204)

    @api.post("/push/unsubscribe")
    async def unsubscribe(request: Request) -> Response:
        # The off switch: the phone's address is deleted, so the 8:00 sender has nowhere to send. Done, even if it
        # was already gone, so the phone can always finish turning off.
        raw = await push_body(request)
        if isinstance(raw, Response):
            return raw
        try:
            phones.remove(leaving(raw))
        except (ValueError, TypeError):
            return answer(b"not a push address", "text/plain", status=400)
        return answer(b"", "text/plain", status=204)

    @api.get("/memory")
    def memory_list(request: Request, page: str = "1", said: str = "") -> Response:
        number = int(page) if page.isdigit() and 0 < len(page) <= 4 else 0
        if number < 1:
            return answer(b"not found", "text/plain", status=404)
        if not a_page(request):
            return memory_answer(refused_page(fleur.MEMORY_NOT_OURS), 403)
        mint = lambda: tokens.make("memory", datetime.now(UTC))
        return memory_answer(memory_page(memory, book.marked_old(), mint, number, said or None))

    @api.get("/budget")
    def budget(request: Request, month: str = "") -> Response:
        found = MONTH.fullmatch(month)
        if month and found is None:
            return answer(b"not found", "text/plain", status=404)
        if not a_page(request):
            return memory_answer(refused_page(fleur.MEMORY_NOT_OURS), 403)
        wanted = None if found is None else date(int(found[1]), int(found[2]), 1)
        return memory_answer(budget_page(standings, wanted, datetime.now(UTC)))

    @api.get("/coming")
    def coming(request: Request) -> Response:
        if not a_page(request):
            return memory_answer(refused_page(fleur.MEMORY_NOT_OURS), 403)
        return memory_answer(coming_page(looks))

    def to_questions(said: str) -> Response:
        return answer(b"", "text/plain", status=303, location=f"/checkins?{urlencode({'said': said})}")

    asked_back = ("/checkins", fleur.CHECKIN_BACK)

    @api.get("/checkins")
    def questions(request: Request, said: str = "") -> Response:
        if not a_page(request):
            return memory_answer(refused_page(fleur.MEMORY_NOT_OURS, *asked_back), 403)
        mint = lambda: tokens.make("memory", datetime.now(UTC))
        return memory_answer(checkins_page(engine, notes, datetime.now(UTC), mint, said or None))

    @api.post("/checkins/answer")
    async def answer_why(request: Request) -> Response:
        fields = await form(request, ("token", "checkin", "why"), ANSWER_MAX, asked_back)
        if isinstance(fields, Response):
            return fields
        checkin = fields["checkin"]
        if not CHECKIN_ID.fullmatch(checkin):
            return memory_answer(refused_page(fleur.MEMORY_NOT_OURS, *asked_back), 400)
        asked = Checkins(engine).get(checkin)
        if asked is None or asked[0] not in CORRECTION_KINDS or asked[3] != "waiting":
            return to_questions("changed")
        if len(notes_.plain(fields["why"], 10_000)) > notes_.WHY_MAX:
            return memory_answer(refused_page(fleur.CHECKIN_LONG, *asked_back), 400)
        try:
            kept = correcting.answer(engine, checkin, fields["why"], datetime.now(UTC))
        except correcting.NotAnAnswer as refusal:
            if "code, a password" in str(refusal):
                return memory_answer(refused_page(fleur.CHECKIN_HELD, *asked_back), 400)
            if "out of shape" in str(
                refusal
            ):  # the reason didn't fit her note: nothing kept, the question waits
                return memory_answer(refused_page(fleur.CHECKIN_ODD, *asked_back), 400)
            return to_questions("changed")
        return to_questions("kept" if kept else "cleared")

    @api.post("/checkins/nothing")
    async def answer_nothing(request: Request) -> Response:
        fields = await form(request, ("token", "checkin"), FORM_MAX, asked_back)
        if isinstance(fields, Response):
            return fields
        checkin = fields["checkin"]
        if not CHECKIN_ID.fullmatch(checkin):
            return memory_answer(refused_page(fleur.MEMORY_NOT_OURS, *asked_back), 400)
        now, quiet = datetime.now(UTC), Checkins(engine)
        shown = {
            c[0]: c[1] for c in quiet.waiting(now)
        }  # only a question asked by now: one booked ahead waits
        if shown.get(checkin) not in NOTHING_KINDS:
            return to_questions("changed")
        done = quiet.answer(checkin, "nothing", None, now)
        return to_questions("cleared" if done else "changed")

    @api.get("/diary")
    def diary_list(request: Request, page: str = "1") -> Response:
        number = int(page) if page.isdigit() and 0 < len(page) <= 4 else 0
        if number < 1:
            return answer(b"not found", "text/plain", status=404)
        if not a_page(request):
            return memory_answer(refused_page(fleur.MEMORY_NOT_OURS), 403)
        body = diary_page(diary, number)
        if body is None:
            return answer(b"not found", "text/plain", status=404)
        return memory_answer(body)

    @api.get("/diary/proof")
    def diary_proof(request: Request, page: str = "1") -> Response:
        if not a_page(request):
            return memory_answer(refused_page(fleur.MEMORY_NOT_OURS), 403)
        number = int(page) if page.isdigit() and 0 < len(page) <= 4 else 0
        body = proof_page(diary, number) if number > 0 else None
        if body is None:
            return answer(b"not found", "text/plain", status=404)
        return memory_answer(body)

    @api.get("/diary/run")
    def diary_of_a_run(request: Request, job: str = "") -> Response:
        if not JOB_ID.fullmatch(job):
            return answer(b"not found", "text/plain", status=404)
        if not a_page(request):
            return memory_answer(refused_page(fleur.MEMORY_NOT_OURS), 403)
        body = diary_run(diary, job, chats)
        if body is None:
            return answer(b"not found", "text/plain", status=404)
        return memory_answer(body)

    changed_back = ("/changes", fleur.CHANGES_BACK)

    def to_changes(said: str) -> Response:
        return answer(b"", "text/plain", status=303, location=f"/changes?{urlencode({'said': said})}")

    chat_back = ("/chat", fleur.CHAT_BACK)

    def to_chat(said: str, proposal_id: str | None) -> Response:
        at = f"#c-{proposal_id}" if proposal_id and PROPOSAL_ID.fullmatch(proposal_id) else "#latest"
        return answer(b"", "text/plain", status=303, location=f"/chat?{urlencode({'said': said})}{at}")

    def log_day(day: str) -> tuple[date, int] | None:
        """A day of her log her site offers to undo: one of the last LOG_DAYS with rows of hers, and how many."""
        found = DAY.fullmatch(day)
        if found is None:
            return None
        now = datetime.now(UTC)
        days = LogWrites(engine).days(LOG_DAYS, now - timedelta(days=LOG_DAYS))
        return next(((d, rows) for d, _, rows in days if d.isoformat() == day), None)

    @api.get("/changes")
    def changes(request: Request, said: str = "") -> Response:
        if not a_page(request):
            return memory_answer(refused_page(fleur.MEMORY_NOT_OURS, *changed_back), 403)
        mint = lambda: tokens.make("memory", datetime.now(UTC))
        return memory_answer(changes_page(engine, mint, datetime.now(UTC), said or None))

    async def proposal_form(
        request: Request, back: tuple[str, str] = changed_back
    ) -> dict[str, str] | Response:
        fields = await form(request, ("token", "proposal", "fingerprint"), FORM_MAX, back)
        if isinstance(fields, Response):
            return fields
        if not (PROPOSAL_ID.fullmatch(fields["proposal"]) and FINGERPRINT.fullmatch(fields["fingerprint"])):
            return memory_answer(refused_page(fleur.MEMORY_NOT_OURS, *back), 400)
        return fields

    @api.post("/changes/approve")
    async def approve(request: Request) -> Response:
        fields = await proposal_form(request)
        if isinstance(fields, Response):
            return fields
        yes = Approvals(engine).approve(fields["proposal"], fields["fingerprint"], datetime.now(UTC))
        return to_changes("approved" if yes else "changed")

    @api.post("/changes/decline")
    async def decline(request: Request) -> Response:
        fields = await proposal_form(request)
        if isinstance(fields, Response):
            return fields
        done = Approvals(engine).decline(fields["proposal"], fields["fingerprint"], datetime.now(UTC))
        return to_changes("declined" if done else "changed")

    async def change_job(request: Request, kind: str, said: str, chat_: bool = False) -> Response:
        back = chat_back if chat_ else changed_back
        fields = await form(request, ("token", "approval"), FORM_MAX, back)
        if isinstance(fields, Response):
            return fields
        if not APPROVAL_ID.fullmatch(fields["approval"]):
            return memory_answer(refused_page(fleur.MEMORY_NOT_OURS, *back), 400)
        book = Approvals(engine)
        asked = book.ask(kind, fields["approval"], datetime.now(UTC))
        if not chat_:
            return to_changes(said if asked else "changed")
        yes = book.approval(fields["approval"])
        return to_chat(said if asked else "changed", yes.proposal_id if yes else None)

    @api.post("/changes/finish")
    async def finish(request: Request) -> Response:
        return await change_job(request, "finish", "finishing")

    @api.post("/changes/undo")
    async def undo_change(request: Request) -> Response:
        return await change_job(request, "undo_change", "undoing")

    @api.get("/changes/undo-day")
    def undo_day_ask(request: Request, day: str = "") -> Response:
        if not a_page(request):
            return memory_answer(refused_page(fleur.MEMORY_NOT_OURS, *changed_back), 403)
        found = log_day(day)
        if found is None:
            return to_changes("changed")
        return memory_answer(undo_day_page(*found, tokens.make("memory", datetime.now(UTC))))

    @api.post("/changes/undo-day")
    async def undo_day(request: Request) -> Response:
        fields = await form(request, ("token", "day"), FORM_MAX, changed_back)
        if isinstance(fields, Response):
            return fields
        if not DAY.fullmatch(fields["day"]):
            return memory_answer(refused_page(fleur.MEMORY_NOT_OURS, *changed_back), 400)
        if log_day(fields["day"]) is None:
            return to_changes("changed")
        asked = Approvals(engine).ask("undo_day", fields["day"], datetime.now(UTC))
        return to_changes("undoing_day" if asked else "changed")

    limited_back = ("/limits", fleur.LIMITS_TITLE)

    chats = Chats(engine)

    @api.get("/chat")
    def chat_list(request: Request, said: str = "") -> Response:
        if not (a_page(request) or her_script(request)):
            return memory_answer(refused_page(fleur.MEMORY_NOT_OURS, *chat_back), 403)
        body, _ = chat_page(
            chats, lambda: tokens.make("memory", datetime.now(UTC)), Approvals(engine), said or None, notes
        )
        return memory_answer(body, policy=CHAT_POLICY)

    # Her cards: the owner's yes, not now, finish and undo on a change she suggested in the chat, through the same
    # checks and the same fingerprint as on her changes page, back to the card
    @api.post("/chat/approve")
    async def chat_approve(request: Request) -> Response:
        fields = await proposal_form(request, chat_back)
        if isinstance(fields, Response):
            return fields
        yes = Approvals(engine).approve(fields["proposal"], fields["fingerprint"], datetime.now(UTC))
        return to_chat("approved" if yes else "changed", fields["proposal"])

    @api.post("/chat/decline")
    async def chat_decline(request: Request) -> Response:
        fields = await proposal_form(request, chat_back)
        if isinstance(fields, Response):
            return fields
        done = Approvals(engine).decline(fields["proposal"], fields["fingerprint"], datetime.now(UTC))
        return to_chat("declined" if done else "changed", fields["proposal"])

    @api.post("/chat/finish")
    async def chat_finish(request: Request) -> Response:
        return await change_job(request, "finish", "finishing", chat_=True)

    @api.post("/chat/undo")
    async def chat_undo(request: Request) -> Response:
        return await change_job(request, "undo_change", "undoing", chat_=True)

    # Her edit card: the owner's yes and not now, each for the card's fingerprint only, and Undo, back to the card
    def to_edit(said: str, edit_id: str) -> Response:
        at = f"#e-{edit_id}" if EDIT_ID.fullmatch(edit_id) else "#latest"
        return answer(b"", "text/plain", status=303, location=f"/chat?{urlencode({'said': said})}{at}")

    async def edit_form(request: Request, names: tuple[str, ...]) -> dict[str, str] | Response:
        fields = await form(request, names, FORM_MAX, chat_back)
        if isinstance(fields, Response):
            return fields
        if not EDIT_ID.fullmatch(fields["edit"]) or (
            "fingerprint" in names and not FINGERPRINT.fullmatch(fields["fingerprint"])
        ):
            return memory_answer(refused_page(fleur.MEMORY_NOT_OURS, *chat_back), 400)
        return fields

    @api.post("/chat/edit/approve")
    async def chat_edit_approve(request: Request) -> Response:
        fields = await edit_form(request, ("token", "edit", "fingerprint"))
        if isinstance(fields, Response):
            return fields
        yes = Edits(engine).approve(fields["edit"], fields["fingerprint"], datetime.now(UTC))
        return to_edit("approved" if yes else "changed", fields["edit"])

    @api.post("/chat/edit/decline")
    async def chat_edit_decline(request: Request) -> Response:
        fields = await edit_form(request, ("token", "edit", "fingerprint"))
        if isinstance(fields, Response):
            return fields
        done = Edits(engine).decline(fields["edit"], fields["fingerprint"], datetime.now(UTC))
        return to_edit("declined_edit" if done else "changed", fields["edit"])

    @api.post("/chat/edit/undo")
    async def chat_edit_undo(request: Request) -> Response:
        fields = await edit_form(request, ("token", "edit"))
        if isinstance(fields, Response):
            return fields
        asked = Approvals(engine).ask("undo_edit", fields["edit"], datetime.now(UTC))
        return to_edit("undoing_edit" if asked else "changed", fields["edit"])

    def to_log(said: str, turn_id: str) -> Response:
        at = f"#l-{turn_id}" if TURN_ID.fullmatch(turn_id) else "#latest"
        return answer(b"", "text/plain", status=303, location=f"/chat?{urlencode({'said': said})}{at}")

    # What the owner told her they paid: logged only on their "Log it" under her reply, and undone there
    @api.post("/chat/log")
    async def chat_log(request: Request) -> Response:
        fields = await form(request, ("token", "turn"), FORM_MAX, chat_back)
        if isinstance(fields, Response):
            return fields
        if not TURN_ID.fullmatch(fields["turn"]):
            return memory_answer(refused_page(fleur.MEMORY_NOT_OURS, *chat_back), 400)
        asked = Approvals(engine).ask("chat_log", fields["turn"], datetime.now(UTC))
        return to_log("logging" if asked else "changed", fields["turn"])

    @api.post("/chat/undo-log")
    async def chat_undo_log(request: Request) -> Response:
        fields = await form(request, ("token", "write"), FORM_MAX, chat_back)
        if isinstance(fields, Response):
            return fields
        if not WRITE_ID.fullmatch(fields["write"]):
            return memory_answer(refused_page(fleur.MEMORY_NOT_OURS, *chat_back), 400)
        asked = Approvals(engine).ask("undo_log", fields["write"], datetime.now(UTC))
        try:
            turn_id = LogWrites(engine).get(fields["write"]).sources[0].split(":")[0]
        except (KeyError, IndexError):
            turn_id = ""
        return to_log("undoing_log" if asked else "changed", turn_id)

    # What the owner told her to remember: kept as notes only on their "Remember it" under her reply, by the site
    # itself, as her memory page forgets them. Only what her reply holds, made again by notes.make, within a day
    @api.post("/chat/remember")
    async def chat_remember(request: Request) -> Response:
        fields = await form(request, ("token", "turn"), FORM_MAX, chat_back)
        if isinstance(fields, Response):
            return fields
        turn_id, now = fields["turn"], datetime.now(UTC)
        if not TURN_ID.fullmatch(turn_id):
            return memory_answer(refused_page(fleur.MEMORY_NOT_OURS, *chat_back), 400)
        t = chats.get(turn_id)
        shown = t.shown() if t is not None and t.state == "answered" else None
        told = _to_keep(turn_id, shown) if isinstance(shown, dict) else []
        if not told:
            return to_remember("changed", turn_id)
        if t.ended_at is None or not now - REMEMBER_LASTS <= t.ended_at <= now:
            return to_remember("too_late", turn_id)
        made = []
        for source, k in told:
            try:
                made.append(k.note(source, now))
            except notes_.NotANote:
                return to_remember("changed", turn_id)
        try:
            added, _ = book.add(made)
        except Full:
            return to_remember("memory_full", turn_id)
        diary.write(DiaryLine(at=now, event="chat_remember", started_by="owner",
                              counts={"notes_added": len(added), "notes_had": len(made) - len(added),
                                      "why_remembered": 1},
                              ids=[turn_id, *(n.id for n in made)], outcome="done"))  # fmt: skip
        return to_remember("remembered", turn_id)

    def to_remember(said: str, turn_id: str) -> Response:
        return answer(
            b"", "text/plain", status=303, location=f"/chat?{urlencode({'said': said})}#r-{turn_id}"
        )

    @api.post("/chat/send")
    async def chat_send(request: Request) -> Response:
        fields = await form(request, ("token", "text"), CHAT_FORM_MAX, chat_back)
        if isinstance(fields, Response):
            return fields
        text = chat.message(fields["text"])
        if text is None:
            empty = not notes_.plain(fields["text"], chat.MESSAGE_MAX)
            return memory_answer(
                refused_page(fleur.CHAT_EMPTY if empty else fleur.CHAT_HELD, *chat_back), 400
            )
        if chats.ask(text, datetime.now(UTC)) is None:
            return memory_answer(refused_page(fleur.CHAT_OPEN, *chat_back), 409)
        return answer(b"", "text/plain", status=303, location="/chat#latest")

    def to_limits(said: str) -> Response:
        return answer(b"", "text/plain", status=303, location=f"/limits?{urlencode({'said': said})}")

    @api.get("/limits")
    def limits_list(request: Request, said: str = "") -> Response:
        if not a_page(request):
            return memory_answer(refused_page(fleur.MEMORY_NOT_OURS, *limited_back), 403)
        mint = lambda: tokens.make("memory", datetime.now(UTC))
        return memory_answer(limits_page(engine, mint, datetime.now(UTC), said or None, limits))

    async def turn(request: Request, paused: bool) -> Response:
        fields = await form(request, ("token",), FORM_MAX, limited_back)
        if isinstance(fields, Response):
            return fields
        turned = Pauses(engine).turn(paused, "site", datetime.now(UTC))
        return to_limits(("paused" if paused else "working") if turned else "changed")

    @api.post("/limits/pause")
    async def pause(request: Request) -> Response:
        return await turn(request, True)

    @api.post("/limits/resume")
    async def resume(request: Request) -> Response:
        return await turn(request, False)

    @api.get("/memory/forget")
    def memory_ask(request: Request, note: str = "") -> Response:
        if not a_page(request):
            return memory_answer(refused_page(fleur.MEMORY_NOT_OURS), 403)
        found = book.get([note]).get(note) if NOTE_ID.fullmatch(note) else None
        if found is None or found.state == "forgotten":
            return back("changed")
        return memory_answer(forget_page(found, tokens.make("memory", datetime.now(UTC))))

    @api.post("/memory/forget")
    async def memory_forget(request: Request) -> Response:
        fields = await form(request, ("token", "note"))
        if isinstance(fields, Response):
            return fields
        if not NOTE_ID.fullmatch(fields["note"]):
            return memory_answer(refused_page(fleur.MEMORY_NOT_OURS), 400)
        return back("forgot" if memory.forget(fields["note"], datetime.now(UTC)) else "changed")

    @api.post("/memory/settle")
    async def memory_settle(request: Request) -> Response:
        fields = await form(request, ("token", "note", "current", "keep"))
        if isinstance(fields, Response):
            return fields
        note, current, keep = fields["note"], fields["current"], fields["keep"]
        if (
            not NOTE_ID.fullmatch(note)
            or not (current == "" or NOTE_ID.fullmatch(current))
            or keep not in ("use", "drop")
        ):
            return memory_answer(refused_page(fleur.MEMORY_NOT_OURS), 400)
        done = memory.settle(note, current or None, keep == "use", datetime.now(UTC))
        return back(("used" if keep == "use" else "dropped") if done else "changed")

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
