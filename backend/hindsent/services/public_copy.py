"""Its public copy: its own site, read-only, for the link in its public post (Pim, Jan 1).

Its chat page as its own site draws it, with its latest morning notes and the sessions of its latest daily runs, each
run's page with every line of its diary, and questions it really answered in its chat, which a visitor picks and
watches it answer again. It is made by its own site's code (`owner.py`) from a record of its demo account, invented
data only, and calls no model: nothing a visitor types reaches it.

Two steps, so the public site never opens `owner.db` (architecture.md, Services):

- `record` reads `owner.db` on the main Sprite, read-only, as its own user: the latest notes and runs, and the turns in
  `TURNS`. It keeps no link to the sheets, and refuses a record that holds a link, an email address or a long number.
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
from hindsent.infrastructure.db.owner.repository import DiaryLine
from hindsent.services import owner

FILES = Path(__file__).with_name("public_files")  # its own script and styles, beside the site's
ROOT = "/try"  # where the public site serves the copy
NOTES = 3  # its latest morning notes, oldest first
RUNS = owner.SESSIONS_SHOWN  # its latest daily runs, as its site lists them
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
BRIEF = ("day", "made_at", "sent_at", "job_id", "outcome", "trouble", "logged", "logged_pesos", "not_logged",
         "looked_ahead", "coming", "asks", "nudge_days", "items", "state")  # fmt: skip
DIARY = ("at", "event", "started_by", "job_id", "counts", "ids", "tokens_in", "tokens_out", "cost", "outcome")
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
        runs = []
        for run in db.execute(
            "SELECT job_id FROM diary WHERE event = 'wake_up' ORDER BY at DESC, id DESC LIMIT ?", (RUNS,)
        ).fetchall():
            lines = []
            for row in db.execute(
                f"SELECT {', '.join(DIARY)} FROM diary WHERE job_id = ? ORDER BY at, id", (run["job_id"],)
            ):
                line = dict(row)
                line["at"] = _time(line["at"])
                line["counts"], line["ids"] = json.loads(line["counts"]), json.loads(line["ids"])
                lines.append(line)
            runs.append({"job_id": run["job_id"], "lines": lines})
        turns = []
        for t in TURNS:
            row = db.execute(
                "SELECT id, text, asked_at, ended_at, reply FROM chat_turns WHERE id = ? AND state = 'answered'",
                (t.id,),
            ).fetchone()
            if row is None:
                raise NotARecord(f"turn {t.id} isn't answered in this owner.db")
            shown = json.loads(row["reply"])
            shown.pop("sheets", None)
            steps = [
                [s["tool"], s["file"], s["tab"]]
                for s in db.execute(
                    "SELECT tool, file, tab FROM chat_steps WHERE turn_id = ? ORDER BY n", (t.id,)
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
    out = {"made_at": now.isoformat(), "notes": notes, "runs": runs, "turns": turns}
    check(out)
    return out


def check(rec: dict) -> None:
    """Refuses a record that holds a link, an email address, a long number or a sheet's ID, anywhere."""
    for text in _strings(rec):
        if LINK.search(text) or LONG_NUMBER.search(text) or SHEET_ID.search(text):
            raise NotARecord("the record holds a link, an email address, a long number or a sheet's ID")
    if {t.id for t in TURNS} != {t["id"] for t in rec.get("turns", [])}:
        raise NotARecord("the record's turns aren't the ones the copy replays")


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


class _Diary:
    """Its runs as the site's sessions and run pages ask for them."""

    def __init__(self, runs: list[dict]):
        self.lines = {
            r["job_id"]: [DiaryLine(**(x | {"at": _at(x["at"])})) for x in r["lines"]] for r in runs
        }
        self.order = [r["job_id"] for r in runs]

    def runs(self, limit: int) -> list[DiaryLine]:
        out = []
        for job in self.order[:limit]:
            out += [x for x in self.lines[job] if x.event == "wake_up"][:1]
        return out

    def jobs_with_details(self, jobs: list[str]) -> set[str]:
        return {j for j in jobs if len(self.lines.get(j, [])) > 1}

    def of_job(self, job_id: str) -> list[DiaryLine]:
        return self.lines.get(job_id, [])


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
        f'<h3 id="eh-{card.card_id}">{html.escape(fleur.CHAT_EDIT)}</h3>'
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
        f'<h3 id="rh-{turn_id}">{html.escape(fleur.CHAT_REMEMBER)}</h3>'
        f'<ul class="notes asks" id="rr-{turn_id}">{rows}</ul>'
        f'<p class="meta" role="status">{html.escape(fleur.CHAT_REMEMBER_ASK)}</p>{button}</section>'
    )
    return _inert(section, {"/chat/remember": fleur.CHAT_REMEMBER_DONE})


def _answer(t: dict) -> str:
    """Its reply as its chat showed it: how long it worked, folded over its steps, its words, where each number came
    from, and its card. Kept in a template until the visitor asks the question."""
    shown = t["shown"]
    steps = [tuple(s) for s in t["steps"]]
    turn = SimpleNamespace(asked_at=_at(t["asked_at"]), ended_at=_at(t["ended_at"]))
    body = owner._worked(turn, steps) + owner._reply(shown)
    if t.get("edit"):
        body += _edit_card(t["edit"])
    body += _remember(t["id"], shown)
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
        "card": fleur.TRY_CARD, "thanks": fleur.TRY_WAIT_THANKS, "already": fleur.TRY_WAIT_ALREADY,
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


NAV_LINK = re.compile(r'<a href="(/(?:coming|checkins|budget|limits|memory|changes|diary(?:/proof)?))"')
RUN_LINK = re.compile(r'href="/diary/run\?job=(j_[0-9a-f]{20})"')
ASSET = re.compile(r'(href|src)="(/(?:[a-z-]+\.(?:css|js|png)|fonts/[a-z0-9-]+\.woff2))\?v=([0-9a-f]{16})"')


def _public(page: bytes) -> str:
    """Its site's page as the copy serves it: its design files from the copy's own folder, a run's page at its own
    address, and every other page of its own, which reads the owner's own sheets, a door to the waitlist."""
    text = page.decode()
    text = ASSET.sub(lambda m: f'{m[1]}="{ROOT}{m[2]}?v={m[3]}"', text)
    text = text.replace('href="/icon-180.png"', f'href="{ROOT}/icon-180.png"')
    text = RUN_LINK.sub(lambda m: f'href="{ROOT}/run/{m[1]}/"', text)
    text = NAV_LINK.sub(r'<a href="#waitlist" data-yours', text)
    text = text.replace('<a href="/chat"', f'<a href="{ROOT}/"')
    text = text.replace('href="/diary"', 'href="#waitlist" data-yours')
    head = f'<link rel="stylesheet" href="{ROOT}/try.css?v={_version("/try.css")}"><script src="{ROOT}/try.js?v={_version("/try.js")}" defer></script>'
    text = text.replace("<title>", f"{head}<title>", 1)
    if re.search(r'(href|src|action)="/(?!try/)', text) or "<form method" in text:
        raise NotARecord("a page of the copy kept a link to its own site")
    return text


def _version(name: str) -> str:
    import hashlib

    return hashlib.sha256((FILES / name.lstrip("/")).read_bytes()).hexdigest()[:16]


def chat_page(rec: dict) -> str:
    runs = owner.sessions(_Diary(rec["runs"]), datetime.combine(NEVER, datetime.min.time(), UTC))
    items = "".join(_note(n) for n in rec["notes"])
    answers = "".join(_answer(t) for t in rec["turns"])
    body = (
        f'<div id="talk"><section aria-label="{html.escape(fleur.CHAT_TITLE)}"><ol class="chat" id="chat">{items}'
        f"</ol>{_asks(rec['turns'])}</section>{answers}{_compose()}</div>{_waitlist()}"
    )
    page = owner._shell(fleur.CHAT_TITLE, body, fleur.CHAT_TAG, "/chat")
    return _public(owner.with_sessions(page, runs))


def run_page(rec: dict, job_id: str) -> str | None:
    diary = _Diary(rec["runs"])
    page = owner.diary_run(diary, job_id)
    if page is None:
        return None
    runs = owner.sessions(diary, datetime.combine(NEVER, datetime.min.time(), UTC))
    text = _public(owner.with_sessions(page, runs))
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
    for r in rec["runs"]:
        page = run_page(rec, r["job_id"])
        if page is not None:
            put(f"run/{r['job_id']}/index.html", page)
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
                    f"recorded {len(rec['notes'])} notes, {len(rec['runs'])} runs, {len(rec['turns'])} turns"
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
