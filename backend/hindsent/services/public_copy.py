"""Its public copy: its own site, read-only, for the link in its public post (Pim, Jan 1).

Its chat page as its own site draws it, opening with its latest morning note, with questions it really answered in
its chat, which a visitor picks and watches it answer again. Its sessions are its latest days, each opening with that
day's 8 AM note and then that day's real chats (Pim, Jan 1), with a + that starts a new chat. What's coming, its
questions and what it remembers are open to read; a button there that would change something opens the waitlist. It
is made by its own site's code (`owner.py`) from a record of its demo account, invented data only, and calls no model:
nothing a visitor types reaches it.

Two steps, so the public site never opens `owner.db` (architecture.md, Services):

- `record` reads `owner.db` on the main Sprite, read-only, as its own user: the latest notes, the turns in `TURNS` and
  `SHOWN`, and its three open pages as its site draws them. It keeps no link to the sheets, and refuses a record that
  holds a link, an email address, a long number or a sheet's ID.
- `make` draws the pages from a record into a folder the public site serves at `/try/`.

    python -m hindsent.services.public_copy record --owner-db data/owner/owner.db --out F
    python -m hindsent.services.public_copy make F --out ../frontend/public/try
"""

import argparse
import html
import json
import re
import sqlite3
import sys
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from types import SimpleNamespace

from hindsent.domain import fleur, sheet_edit
from hindsent.domain.brief import Brief
from hindsent.infrastructure.db.engine import open_db
from hindsent.services import owner

FILES = Path(__file__).with_name("public_files")  # its own script and styles, beside the site's
ROOT = "/try"  # where the public site serves the copy
NOTES = owner.SESSIONS_SHOWN  # its latest morning notes, each opening a day's session
NEVER = date(
    1900, 1, 1
)  # a "today" no day shown is near, so each is named by its date: the copy is read for days
ASSETS = (
    "/iphone.css",
    "/memory.css",
    "/site.css",
    "/site.js",
    *sorted(n for n in owner.TYPES if n.startswith("/fonts/")),
)
OWN = ("/try.css", "/try.js")


@dataclass(frozen=True)
class Turn:
    id: str
    then: str | None = None  # a turn offered once this one has played: the question it led to


# The turns it replays, in the order they are offered, each a question it answered in its chat on the demo account
# (invented data): what a trip costs, from a tab with amounts typed as text; a receipt from its mail; a change to the
# plan; an edit card; a note the owner told it to keep, then a question that finds it; and what it has learned.
TURNS = (
    Turn("ct_6c102b67b3774df7b3c2"),
    Turn("ct_5c960a3312a6466fbb12"),
    Turn("ct_c302e0113c8a4a94a7b1"),
    Turn("ct_ded0042b5ddd4ed1847e"),
    Turn("ct_fed8d1b6caa14d79959b", then="ct_a1bef5e0c1cc4996893b"),
    Turn("ct_a1bef5e0c1cc4996893b"),
    Turn("ct_f2fa4df6269e4836864a"),
)
FOLLOWS = {t.then for t in TURNS if t.then}  # offered only after the turn that leads to it
# More of its real chats on those days, shown in their day's session and never offered to replay. Greetings, tests and
# questions its chat couldn't yet act on are left out
SHOWN = (
    "ct_1aaeb49ae5004ce69ca4",  # days until the Baguio trip, and what the Japan trip still needs
    "ct_ff48f77302a649a19fd1",  # what is left of the Groceries budget
    "ct_a6d5dae0e902455cbb9f",  # the top three expenses
    "ct_16ae65077e15466e97f3",  # the Rent budget, and the planner's lower price
    "ct_642b7440ff5a41228333",  # its thoughts on the budget's style
    "ct_082a4f57f6bf4a17a59b",  # hobbies, guessed from the planner
)
ALL = (*(t.id for t in TURNS), *SHOWN)
# The pages it keeps open to read, as its site draws them: the page, its title, the line under it and its place
OPEN = {
    "coming": (fleur.COMING_TITLE, fleur.COMING_TAG, "/coming"),
    "checkins": (fleur.CHECKINS_TITLE, fleur.CHECKINS_TAG, "/checkins"),
    "memory": (fleur.MEMORY_TITLE, "Fleur's notes", "/memory"),
}
BRIEF = ("day", "made_at", "sent_at", "job_id", "outcome", "trouble", "logged", "logged_pesos", "not_logged",
         "looked_ahead", "coming", "asks", "nudge_days", "items", "state")  # fmt: skip
LINK = re.compile(r"https?://|www\.|docs\.google|[\w.+-]+@[\w-]+\.[\w.]+", re.IGNORECASE)
LONG_NUMBER = re.compile(r"\d[\d -]{11,}\d")  # a card or account number, whole
SHEET_ID = re.compile(
    r"(?=[\w-]*[A-Z])(?=[\w-]*[a-z])[A-Za-z0-9_-]{40,}"
)  # a Google file's ID; a hash is lowercase


class NotARecord(ValueError):
    """A record that can't be drawn, or that holds what must never reach the public site."""


# Reading owner.db (the main Sprite, read-only)


def _time(text: str | None) -> str | None:
    return None if text is None else datetime.fromisoformat(text).replace(tzinfo=UTC).isoformat()


def record(db_path: Path, now: datetime) -> dict:
    """What the copy shows, read from `owner.db` without changing it. The reply of each turn loses its `sheets`, the
    only part that names the owner's files, so no link to a sheet is made."""
    db = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    db.row_factory = sqlite3.Row
    try:
        briefs = db.execute(
            f"SELECT {', '.join(BRIEF)} FROM briefs WHERE state = 'sent' ORDER BY day DESC LIMIT ?", (NOTES,)
        ).fetchall()
        notes = []
        for row in reversed(briefs):
            b = dict(row)
            b["made_at"], b["sent_at"] = _time(b["made_at"]), _time(b["sent_at"])
            b["items"] = json.loads(b["items"])
            notes.append(b)
        turns = []
        for turn_id in ALL:
            row = db.execute(
                "SELECT id, text, asked_at, ended_at, reply FROM chat_turns WHERE id = ? AND state = 'answered'",
                (turn_id,),
            ).fetchone()
            if row is None:
                raise NotARecord(f"turn {turn_id} isn't answered in this owner.db")
            shown = json.loads(row["reply"])
            shown.pop("sheets", None)
            steps = [
                [s["tool"], s["file"], s["tab"]]
                for s in db.execute(
                    "SELECT tool, file, tab FROM chat_steps WHERE turn_id = ? ORDER BY n", (turn_id,)
                )
            ]
            edit = None
            if isinstance(shown.get("edit"), str):
                found = db.execute("SELECT body FROM sheet_edits WHERE id = ?", (shown["edit"],)).fetchone()
                edit = None if found is None else json.loads(found["body"])
            turns.append(
                {"id": row["id"], "text": row["text"], "asked_at": _time(row["asked_at"]),
                 "ended_at": _time(row["ended_at"]), "shown": shown, "steps": steps, "edit": edit}
            )  # fmt: skip
    finally:
        db.close()
    out = {"made_at": now.isoformat(), "notes": notes, "turns": turns, "pages": _open_pages(db_path, now)}
    check(out)
    return out


def _open_pages(db_path: Path, now: datetime) -> dict[str, str]:
    """Its three open pages as its own site draws them now, each page's own part only, with no form's token."""
    engine = open_db(db_path, read_only=True)
    try:
        pages = {
            "coming": owner.coming_page(owner.Looks(engine)),
            "checkins": owner.checkins_page(engine, owner.Briefs(engine), now, lambda: "", None),
            "memory": owner.memory_page(
                owner.MemoryPage(engine), owner.Notes(engine).marked_old(), lambda: "", 1, None
            ),
        }
    finally:
        engine.dispose()
    return {name: _short_ids(_own_part(page)) for name, page in pages.items()}


def _short_ids(part: str) -> str:
    """Each note's ID as a short one of this page only: its own ID means nothing here, and its digits can look like
    a long number to `check`."""
    found: dict[str, str] = {}
    return owner.NOTE_ID.sub(lambda m: found.setdefault(m[0], f"n{len(found) + 1}"), part)


OWN_PART = re.compile(
    r'<main class="memory" id="page">.*?<div class="head">.*?</div>(.*)</main></div>$', re.DOTALL
)


def _own_part(page: bytes) -> str:
    found = OWN_PART.search(page.decode())
    if found is None:
        raise NotARecord("a page of its site isn't drawn as the copy knows")
    return found[1]


def check(rec: dict) -> None:
    """Refuses a record that holds a link, an email address, a long number or a sheet's ID, anywhere."""
    for text in _strings(rec):
        if LINK.search(text) or LONG_NUMBER.search(text) or SHEET_ID.search(text):
            raise NotARecord("the record holds a link, an email address, a long number or a sheet's ID")
    if set(ALL) != {t["id"] for t in rec.get("turns", [])}:
        raise NotARecord("the record's turns aren't the ones the copy shows")
    if set(OPEN) != set(rec.get("pages", {})):
        raise NotARecord("the record's pages aren't the ones the copy keeps open")


def _strings(x: object):
    if isinstance(x, str):
        yield x
    elif isinstance(x, dict):
        for k, v in x.items():
            yield str(k)
            yield from _strings(v)
    elif isinstance(x, list | tuple):
        for v in x:
            yield from _strings(v)


# Drawing the pages


def _at(text: str) -> datetime:
    return datetime.fromisoformat(text)


def _brief(row: dict) -> Brief:
    return Brief.from_row(row | {"day": date.fromisoformat(row["day"])})


def _day(moment: datetime) -> str:
    at = owner._manila(moment)
    return f'<li class="day"><p>{html.escape(fleur.when(at.date(), NEVER, at.hour, at.minute))}</p></li>'


def _note(row: dict) -> str:
    return _day(_at(row["sent_at"] or row["made_at"])) + (
        f'<li class="her note"><p class="who">{html.escape(fleur.CHAT_ME)}</p>'
        f'<div class="text note">{owner._lines(_brief(row))}</div></li>'
    )


BUTTON_FORM = re.compile(r'<form method="post" action="([^"]+)">(?:<input type="hidden"[^>]*>)*')


def _inert(card: str, then: dict[str, str]) -> str:
    """A card's forms as buttons that replay what happened: each names the line the card then showed."""

    def button(m: re.Match) -> str:
        return f'<div class="form" data-then="{html.escape(then.get(m[1], ""))}">'

    out = BUTTON_FORM.sub(button, card).replace("</form>", "</div>").replace('type="submit"', 'type="button"')
    if "<form" in out:
        raise NotARecord("a card kept a form")
    return out


def _edit_card(edit: dict) -> str:
    card = sheet_edit.from_json(json.dumps(edit))
    fields = ""
    about = f"ei-{card.card_id}"
    buttons = (
        f'<div class="row">{owner._form("/chat/edit/approve", {}, fleur.edit_button(len(card.edits)), True, about)}'
        f"{owner._form('/chat/edit/decline', {}, fleur.CHANGES_NOT_NOW, about=about)}</div>"
    )
    section = (
        f'<section class="card edit" id="e-{card.card_id}" aria-labelledby="eh-{card.card_id}">'
        f'<h2 id="eh-{card.card_id}">{html.escape(fleur.CHAT_EDIT)}</h2>'
        f'<ol class="notes asks" id="{about}">{owner._edit_items(card)}</ol>'
        f'<p class="meta" role="status">{html.escape(fleur.CHAT_EDIT_WAITING)}</p>{buttons}{fields}</section>'
    )
    return _inert(
        section, {"/chat/edit/approve": fleur.CHAT_EDIT_DONE, "/chat/edit/decline": fleur.CHAT_EDIT_DECLINED}
    )


def _remember(turn_id: str, shown: dict) -> str:
    told = owner._to_keep(turn_id, shown)
    if not told:
        return ""
    rows = "".join(
        f"<li>{owner._said(fleur.chat_remember_row(k.about, k.said), owner.SHOWN_WHOLE)}</li>"
        for _, k in told
    )
    button = owner._form("/chat/remember", {}, fleur.CHAT_REMEMBER_YES, True, about=f"rr-{turn_id}")
    section = (
        f'<section class="card remember" id="r-{turn_id}" aria-labelledby="rh-{turn_id}">'
        f'<h2 id="rh-{turn_id}">{html.escape(fleur.CHAT_REMEMBER)}</h2>'
        f'<ul class="notes asks" id="rr-{turn_id}">{rows}</ul>'
        f'<p class="meta" role="status">{html.escape(fleur.CHAT_REMEMBER_ASK)}</p>{button}</section>'
    )
    return _inert(section, {"/chat/remember": fleur.CHAT_REMEMBER_DONE})


def _reply_of(t: dict) -> str:
    """Its reply as its chat showed it: how long it worked, folded over its steps, its words, where each number came
    from, and its card."""
    shown = t["shown"]
    steps = [tuple(s) for s in t["steps"]]
    turn = SimpleNamespace(asked_at=_at(t["asked_at"]), ended_at=_at(t["ended_at"]))
    body = owner._worked(turn, steps) + owner._reply(shown)
    if t.get("edit"):
        body += _edit_card(t["edit"])
    return body + _remember(t["id"], shown)


def _answer(t: dict) -> str:
    """A reply kept in a template until the visitor asks the question, with the lines it shows while it works."""
    body = _reply_of(t)
    steps = [tuple(s) for s in t["steps"]]
    now = [fleur.CHAT_NOW_OPENING] + [fleur.chat_now(*s) for s in steps if s[0] not in fleur.CHAT_NOW_HIDDEN]
    return (
        f'<template id="a-{t["id"]}" data-now="{html.escape(json.dumps(now))}">'
        f'<p class="who">{html.escape(fleur.CHAT_ME)}</p>{body}</template>'
    )


def _asks(turns: list[dict]) -> str:
    by_id = {t["id"]: t for t in turns}
    items = "".join(
        f'<li{" hidden" if t.id in FOLLOWS else ""}><button type="button" class="try" data-turn="{t.id}"'
        f"{f' data-then={json.dumps(t.then)}' if t.then else ''}>{html.escape(by_id[t.id]['text'])}</button></li>"
        for t in TURNS
    )
    return (
        f'<div class="tries" id="tries"><p class="lead" id="tries-lead">{html.escape(fleur.TRY_LEAD)}</p>'
        f'<ul aria-labelledby="tries-lead">{items}</ul></div>'
    )


def _waitlist() -> str:
    return (
        f'<dialog class="wait" id="waitlist" aria-labelledby="wait-title"{_words()}>'
        f'<h2 id="wait-title">{html.escape(fleur.TRY_WAIT_TITLE)}</h2>'
        '<p class="why" id="wait-why" hidden></p>'
        f'<form id="wait-form" class="asks" novalidate><p>{html.escape(fleur.TRY_WAIT_TEXT)}</p>'
        f'<label for="wait-email">{html.escape(fleur.TRY_WAIT_EMAIL)}</label>'
        '<input type="email" id="wait-email" name="email" autocomplete="email" maxlength="254" required '
        'aria-describedby="wait-kept wait-said">'
        # a field no person sees or fills: a form that fills it was sent by a program, and is kept nowhere
        '<p class="trap" aria-hidden="true"><label for="wait-site">Website</label>'
        '<input type="text" id="wait-site" name="website" tabindex="-1" autocomplete="off"></p>'
        f'<p class="meta" id="wait-kept">{html.escape(fleur.TRY_WAIT_KEPT)}</p>'
        '<p class="said" id="wait-said" role="status"></p>'
        f'<div class="row"><button type="submit" class="solid">{html.escape(fleur.TRY_JOIN)}</button>'
        f'<button type="button" class="pill" data-close>{html.escape(fleur.TRY_WAIT_NOT_NOW)}</button></div></form>'
        f'<div id="wait-done" hidden><p class="said" role="status" id="wait-thanks"></p>'
        f'<div class="row"><button type="button" class="pill" data-close>{html.escape(fleur.TRY_WAIT_CLOSE)}</button>'
        "</div></div></dialog>"
    )


def _words() -> str:
    """The fixed words its script shows, as data on the page."""
    words = {
        "you": fleur.CHAT_YOU, "me": fleur.CHAT_ME, "own": fleur.TRY_OWN, "yours": fleur.TRY_YOURS,
        "card": fleur.TRY_CARD, "act": fleur.TRY_ACT, "thanks": fleur.TRY_WAIT_THANKS, "already": fleur.TRY_WAIT_ALREADY,
        "bad": fleur.TRY_WAIT_BAD, "failed": fleur.TRY_WAIT_FAILED, "full": fleur.TRY_WAIT_FULL,
    }  # fmt: skip
    return "".join(f' data-{k}="{html.escape(v)}"' for k, v in words.items())


def _compose() -> str:
    label = f'<label for="message">{html.escape(fleur.CHAT_LABEL)}</label>'
    arrow = f"{owner._SVG.format(owner.SEND)}<span>{html.escape(fleur.CHAT_SEND)}</span>"
    return (
        f'<section class="compose"><form class="box asks" id="ask">{label}'
        f'<textarea id="message" name="text" rows="1" maxlength="2000" enterkeyhint="send" '
        f'placeholder="{html.escape(fleur.CHAT_PLACEHOLDER)}"></textarea>'
        f'<button type="submit" class="send">{arrow}</button></form>'
        f'<p class="replays">{html.escape(fleur.TRY_REPLAYS)} '
        f'<button type="button" class="link" data-join>{html.escape(fleur.TRY_JOIN)}</button></p></section>'
    )


OPEN_LINK = re.compile(r'<a href="/(coming|checkins|memory)"')
NAV_LINK = re.compile(r'<a href="(/(?:budget|limits|changes|diary(?:/proof)?))"')
ASSET = re.compile(r'(href|src)="(/(?:[a-z-]+\.(?:css|js|png)|fonts/[a-z0-9-]+\.woff2))\?v=([0-9a-f]{16})"')
FORM = re.compile(r'<form method="post" action="[^"]+">(.*?)</form>', re.DOTALL)
HIDDEN = re.compile(r'<input type="hidden"[^>]*>')
FORGET = re.compile(r'<a class="pill" href="/memory/forget\?[^"]*"( aria-describedby="[^"]*")>([^<]*)</a>')


def _public(page: bytes) -> str:
    """Its site's page as the copy serves it: its design files from the copy's own folder, its open pages at their
    own addresses, and every other page of its own, which reads the owner's own sheets, a door to the waitlist."""
    text = page.decode()
    text = ASSET.sub(lambda m: f'{m[1]}="{ROOT}{m[2]}?v={m[3]}"', text)
    text = text.replace('href="/icon-180.png"', f'href="{ROOT}/icon-180.png"')
    text = OPEN_LINK.sub(lambda m: f'<a href="{ROOT}/{m[1]}/"', text)
    text = NAV_LINK.sub(r'<a href="#waitlist" data-yours', text)
    text = text.replace('<a href="/chat"', f'<a href="{ROOT}/"')
    text = text.replace('href="/diary"', 'href="#waitlist" data-yours')
    head = f'<link rel="stylesheet" href="{ROOT}/try.css?v={_version("/try.css")}"><script src="{ROOT}/try.js?v={_version("/try.js")}" defer></script>'
    text = text.replace("<title>", f"{head}<title>", 1)
    if re.search(r'(href|src|action)="/(?!try/)', text) or "<form method" in text:
        raise NotARecord("a page of the copy kept a form or a link to its own site")
    return text


def _doors(part: str) -> str:
    """An open page's buttons that would change something, as doors to the waitlist: a form's button, with its
    hidden fields gone, and a link to forget a note."""

    def door(m: re.Match) -> str:
        return HIDDEN.sub("", m[1]).replace('type="submit"', 'type="button" data-door')

    return FORGET.sub(r'<button type="button" class="pill" data-door\1>\2</button>', FORM.sub(door, part))


def _version(name: str) -> str:
    import hashlib

    return hashlib.sha256((FILES / name.lstrip("/")).read_bytes()).hexdigest()[:16]


# Its sessions: its latest days, newest first, each with its note and that day's chats


def _on(moment: str) -> date:
    return owner._manila(_at(moment)).date()


def _days(rec: dict) -> list[tuple[date, dict, list[dict]]]:
    """Each day with a note, newest first, with the turns asked that day in the order they were asked."""
    turns = sorted(rec["turns"], key=lambda t: t["asked_at"])
    return [
        (
            date.fromisoformat(n["day"]),
            n,
            [t for t in turns if _on(t["asked_at"]) == date.fromisoformat(n["day"])],
        )
        for n in reversed(rec["notes"])
    ]


def _where(day: date, latest: date) -> str:
    return f"{ROOT}/" if day == latest else f"{ROOT}/day/{day.isoformat()}/"


def _sessions(rec: dict, here: date | None) -> str:
    days = _days(rec)
    latest = days[0][0]
    items = []
    for day, _, turns in days:
        what = turns[0]["text"] if turns else fleur.TRY_SESSION_NOTE
        current = ' aria-current="page"' if day == here else ""
        items.append(
            f'<li class="run">{owner._SVG.format(owner.ICONS["/chat"])}<a href="{_where(day, latest)}"{current}>'
            f'<span class="what">{html.escape(what)}</span>'
            f'<span class="when">{html.escape(fleur.try_session_when(day, len(turns)))}</span></a></li>'
        )
    return owner.session_list(items, fleur.SESSIONS_EMPTY, new_chat=f"{ROOT}/")


def _history(note: dict, turns: list[dict]) -> str:
    """A day as its chat showed it: its note, then each question and its reply."""
    items = [_note(note)]
    for t in turns:
        items.append(
            f'<li class="you"><p class="who">{html.escape(fleur.CHAT_YOU)}</p>'
            f'<p class="text">{html.escape(t["text"])}</p></li>'
            f'<li class="her"><p class="who">{html.escape(fleur.CHAT_ME)}</p>{_reply_of(t)}</li>'
        )
    return "".join(items)


def _talk(items: str, offered: str, answers: str) -> str:
    return (
        f'<div id="talk"><section aria-label="{html.escape(fleur.CHAT_TITLE)}"><ol class="chat" id="chat">{items}'
        f"</ol>{offered}</section>{answers}{_compose()}</div>{_waitlist()}"
    )


def chat_page(rec: dict) -> str:
    """A new chat: its latest note and that day's chats, then the questions to replay."""
    day, note, turns = _days(rec)[0]
    replays = [t for t in rec["turns"] if t["id"] in {x.id for x in TURNS}]
    body = _talk(_history(note, turns), _asks(replays), "".join(_answer(t) for t in replays))
    page = owner._shell(fleur.CHAT_TITLE, body, fleur.CHAT_TAG, "/chat")
    return _public(owner.with_sessions(page, _sessions(rec, day)))


def day_page(rec: dict, day: date) -> str:
    """An older day's session: its note and that day's chats, as they happened."""
    _, note, turns = next(d for d in _days(rec) if d[0] == day)
    page = owner._shell(fleur.CHAT_TITLE, _talk(_history(note, turns), "", ""), fleur.CHAT_TAG, "/chat")
    text = _public(owner.with_sessions(page, _sessions(rec, day)))
    # the session open is the one named at the side; Ask me leads to a new chat
    name = html.escape(fleur.CHAT_TITLE)
    return text.replace(
        f'<span aria-current="page" title="{name}">{name}</span>',
        f'<a href="{ROOT}/" title="{name}">{name}</a>',
        1,
    )


def open_page(rec: dict, name: str) -> str:
    """One of its open pages, as its site drew it, with its buttons as doors to the waitlist."""
    title, tag, here = OPEN[name]
    page = owner._shell(title, _doors(rec["pages"][name]), tag, here)
    text = _public(owner.with_sessions(page, _sessions(rec, None)))
    return text.replace("</main>", f"{_waitlist()}</main>", 1)


def make(rec: dict, out: Path) -> list[Path]:
    """Writes the copy's pages and files into `out`, and gives what it wrote."""
    check(rec)
    written = []

    def put(name: str, body: bytes | str) -> None:
        path = out / name.lstrip("/")
        path.parent.mkdir(parents=True, exist_ok=True)
        data = body.encode() if isinstance(body, str) else body
        if not path.is_file() or path.read_bytes() != data:
            path.write_bytes(data)
        written.append(path)

    put("index.html", chat_page(rec))
    for day, _, _ in _days(rec)[1:]:
        put(f"day/{day.isoformat()}/index.html", day_page(rec, day))
    for name in OPEN:
        put(f"{name}/index.html", open_page(rec, name))
    for name in ASSETS:
        body = owner.STATIC[name][0]
        if name.endswith(".css"):
            body = body.replace(b'url("/fonts/', f'url("{ROOT}/fonts/'.encode())
        put(name, body)
    put("/icon-180.png", (owner.FILES / "icon-180.png").read_bytes())
    for name in OWN:
        put(name, (FILES / name.lstrip("/")).read_bytes())
    return written


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m hindsent.services.public_copy", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    r = sub.add_parser("record", help="read owner.db, read-only, into a record")
    r.add_argument("--owner-db", type=Path, required=True)
    r.add_argument("--out", type=Path, required=True, help="a file, or - for the screen")
    m = sub.add_parser("make", help="draw the copy's pages from a record")
    m.add_argument("record", type=Path)
    m.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == "record":
            rec = record(args.owner_db, datetime.now(UTC))
            text = json.dumps(rec, indent=1, ensure_ascii=False) + "\n"
            if str(args.out) == "-":
                sys.stdout.write(text)
            else:
                args.out.write_text(text)
                print(
                    f"recorded {len(rec['notes'])} notes, {len(rec['turns'])} turns, {len(rec['pages'])} pages"
                )
        else:
            written = make(json.loads(args.record.read_text()), args.out)
            print(f"wrote {len(written)} files to {args.out}")
    except NotARecord as e:
        print(f"refused: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
