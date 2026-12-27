"""The world a practice run happens in (docs/practice-test.md, Running it): a fake Gmail and a fake Sheets fed a
practice set as it stood each morning, and an `owner.db` of its own. Her daily run (`services/wake.py`) runs in it
unchanged, at 7:00 Manila each day, with the mail module, the log writer and every check of plain code as they run on
the main Sprite. Only her tasks leave it, through `her.py`.

- **Mail.** Each email of the set reaches the fake Gmail at the time it was sent, so a run sees only what had come by
  7:00 that day. The IDs are given in the order the mail came, so the same set always gives the same IDs.
- **Sheets.** The budget sheet and the planner as typed at the end of the day before (`budget.typed_at`,
  `sheet.copy_at`), with what Sheets shows where a formula is. Her own tab is never laid out again: it holds what her
  log writer wrote, and what the simulated owner changed in it.
- **Her tab at the first cutoff** holds what her reading of the whole year on Dec 27 logged from the receipts that
  came before it (`tests/receipts_set_a.json`), written by her log writer, and that mail is recorded as handled. So
  the look-ahead has a past to work from and a receipt sent again later is caught, as on a Sprite that had run since
  December. Those readings were made on set A's mail, so this holds for set A only.

The answer key stays here and in `score.py`: nothing of it reaches her tasks, which see only what the run sends.
"""

import copy
import json
import shutil
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from email import message_from_bytes, policy
from email.utils import parsedate_to_datetime
from pathlib import Path

from hindsent.domain import receipts
from hindsent.domain.logbook import NotARow, from_outcome
from hindsent.domain.receipts import MANILA, Readings
from hindsent.infrastructure.db.engine import open_db
from hindsent.infrastructure.db.owner.migrate import owner_db, upgrade_owner
from hindsent.infrastructure.db.owner.repository import Handled, LogWrites, MailSeen
from hindsent.infrastructure.mail import LogWriter, MailReader, MailSettings, SheetSettings
from hindsent.infrastructure.mail_shape import CATEGORIES
from hindsent.services import logbook, wake
from tests.fake_gmail import FakeGmail
from tests.fake_sheets import BUDGET, HEADING, PLANNER, FakeSheets

from . import budget as budget_sheet
from . import sheet as planner_sheet

ADDRESS = "demo@example.com"  # the demo account, as the fake Gmail and the tests call it
RUN_AT = time(7, 0)  # the 7:00 Manila automation
HISTORY = Path(__file__).resolve().parents[2] / "tests" / "receipts_set_a.json"


@dataclass(frozen=True)
class Email:
    at: datetime
    file: str
    raw: bytes
    labels: tuple[str, ...]


def read_mail(folder: Path) -> list[Email]:
    """The set's mail in the order it came, each with the labels the demo Gmail gave it (the inbox and its category)."""
    label = {category: name for name, category in CATEGORIES.items()}
    out = []
    for row in map(json.loads, (folder / "mail" / "index.jsonl").read_text().splitlines()):
        raw = (folder / "mail" / row["file"]).read_bytes()
        at = parsedate_to_datetime(message_from_bytes(raw, policy=policy.default)["Date"])
        out.append(Email(at, row["file"], raw, ("INBOX", label[row["category"]])))
    return sorted(out, key=lambda e: (e.at, e.file))


class Clock:
    """The run's time: 7:00 Manila on its day, a second later each time it is asked, so every step is in order."""

    def __init__(self, at: datetime):
        self.at = at

    def __call__(self) -> datetime:
        self.at += timedelta(seconds=1)
        return self.at


@dataclass
class Snapshot:
    db: dict[str, bytes]
    tab: list[list]
    delivered: int


@dataclass
class World:
    folder: Path  # the practice set: its key and mail/
    work: Path  # where this world's owner.db lives
    rows: list[dict] = field(default_factory=list)

    def __post_init__(self):
        if not self.rows:
            self.rows = [
                json.loads(line) for line in (self.folder / "answer-key.jsonl").read_text().splitlines()
            ]
        self.mail = read_mail(self.folder)
        self.work.mkdir(parents=True, exist_ok=True)
        self.path = owner_db(self.work)
        upgrade_owner(self.path)
        self.engine = open_db(self.path)
        self.gmail, self.sheets = FakeGmail(ADDRESS), FakeSheets()
        self.sheets.tabs = {"Fleur": [list(HEADING)]}
        self.delivered = 0
        self.ids: dict[str, str] = {}  # fake Gmail ID to the set's file name
        self.mail_settings = MailSettings(_env_file=None, connector="custom_api/practice", account_id="ca_m",
                                          user_id="u", address=ADDRESS, calls_max=2_000)  # fmt: skip
        self.sheet_settings = SheetSettings(_env_file=None, connector="custom_api/practice", account_id="ca_s",
                                            user_id="u", budget_id=BUDGET, planner_id=PLANNER)  # fmt: skip

    # What the run is given

    def mail_reader(self) -> MailReader:
        return MailReader(self.mail_settings, self.gmail.send, lambda _seconds: None)

    def writer(self) -> LogWriter:
        return LogWriter(self.sheet_settings, self.sheets.send, lambda _seconds: None)

    def deliver(self, until: datetime | None = None, count: int | None = None) -> int:
        """Every email sent by `until` (or the first `count` of them) into the fake Gmail, in the order it came. Gives
        how many arrived."""
        n = 0
        while self.delivered < len(self.mail) and (
            self.mail[self.delivered].at <= until if count is None else self.delivered < count
        ):
            e = self.mail[self.delivered]
            self.ids[self.gmail.add(e.raw, *e.labels)] = e.file
            self.delivered += 1
            n += 1
        return n

    def lay_out(self, day: date) -> None:
        """The budget sheet and the planner as typed at the end of the day before `day`. Her tab is left as it is."""
        before = day - timedelta(days=1)
        shown = budget_sheet.copy_at(self.rows, before)
        typed = budget_sheet.typed_at(self.rows, before)
        shows: dict[tuple[str, int, int], object] = {}
        tabs = {name: copy.deepcopy(rows) for name, rows in typed.items() if name != "Fleur"}
        for name, rows in shown.items():
            if name == "Fleur":
                continue
            for r, row in enumerate(rows):
                for c, text in enumerate(row):
                    raw = typed[name][r][c] if r < len(typed[name]) and c < len(typed[name][r]) else ""
                    if text != str(raw):
                        shows[(name, r + 1, c)] = text
        self.sheets.tabs = {**tabs, "Fleur": self.sheets.tabs["Fleur"]}
        self.sheets.planner, self.sheets.layouts = {}, {}
        for name, tab in planner_sheet.copy_at(self.rows, before).items():
            values = [list(r) for r in tab["values"]]
            self.sheets.planner[name] = values
            self.sheets.layouts[name] = (tab["merges"], [tuple(c) for c in tab["struck"]])
            for r, row in enumerate(planner_sheet.shown(values)):
                for c, text in enumerate(row):
                    if c < len(values[r]) and text != str(values[r][c]):
                        shows[(name, r + 1, c)] = text
        self.sheets.shows = shows
        for name in self.sheets.tabs:
            self.sheets.ids.setdefault(name, len(self.sheets.ids) + 1)
            self.sheets.frozen.setdefault(name, (0, 0))
            self.sheets.widths.setdefault(name, [100] * 26)

    def tab(self) -> list[list]:
        return self.sheets.tabs["Fleur"]

    # The start

    def begin(self, cutoff: date) -> None:
        """Where her reading starts: 0:00 Manila on the cutoff. Every email before it is in the fake Gmail, and her tab
        holds what her Dec 27 reading logged from it."""
        start = datetime.combine(cutoff, time(0), MANILA)
        self.deliver(start - timedelta(microseconds=1))
        self.lay_out(cutoff)
        MailSeen(self.engine).start(start, start)
        self._history(start)

    def _history(self, start: datetime) -> None:
        """Her readings of Dec 27, replayed through plain code's checks, for the mail that came before `start`."""
        reader = self.mail_reader()
        listed = [lm.message for lm in reader.copy(None).messages]
        screened = receipts.screen(listed)
        tasks = receipts.batches(screened.receipts)
        done = json.loads(HISTORY.read_text())
        if len(done) < len(tasks):
            raise ValueError("her readings of Dec 27 don't cover this mail")
        lines = [r["name"] for r in self.rows if r["kind"] == "line"]
        rows, outcome = [], {}
        outcome |= {h.message_id: f"held_{h.why}" for h in screened.held}
        outcome |= dict.fromkeys(screened.repeats, "repeat")
        for task, recorded in zip(tasks, done, strict=False):
            # the last task here may be cut short at the start: its receipts are the first of that day's task
            given = [r for r in recorded["readings"] if r["number"] <= len(task)]
            checked = receipts.outcome(Readings(readings=given), task, lines)
            outcome |= dict.fromkeys(checked.asked, "asked")
            outcome |= dict(checked.not_spending)
            for message_id, row in zip(checked.logged, checked.rows, strict=True):
                try:
                    rows.append(from_outcome(row))
                    outcome[message_id] = "logged"
                except NotARow:
                    outcome[message_id] = "asked"
        book, at = LogWrites(self.engine), start - timedelta(hours=1)
        if rows:
            logbook.write(rows, self.writer(), book, at)
        handled = [
            Handled(m.id, m.received_at, receipts.fingerprint(m), outcome.get(m.id, "not_money"))
            for m in listed
        ]
        MailSeen(self.engine).record(handled, "j_history", at)

    # A day

    def run(self, day: date, her, settings: wake.WakeSettings) -> wake.Ran:
        """Her daily run at 7:00 Manila on `day`, as the automation starts it."""
        at = datetime.combine(day, RUN_AT, MANILA)
        self.deliver(at)
        self.lay_out(day)
        reader = wake.fork_reader(her, settings.task_dollars)
        looker = wake.fork_looker(her, settings.task_dollars) if her.looks else None
        dreamer = her.dreamer(settings.dream_dollars)
        return wake.wake(self.path, self.engine, self.mail_reader, self.writer(), reader, Clock(at), "automation",
                         settings, None, looker, None, None, dreamer)  # fmt: skip

    # Going back to a cutoff

    def snapshot(self) -> Snapshot:
        self.engine.dispose()
        here = self.path.parent
        files = {p.name: p.read_bytes() for p in here.iterdir() if p.name.startswith(self.path.name)}
        if self.path.name not in files:
            raise FileNotFoundError("owner.db wasn't found to keep")
        return Snapshot(files, copy.deepcopy(self.tab()), self.delivered)

    def restore(self, s: Snapshot, keep: Callable[[Path], None] | None = None) -> None:
        """Back to the snapshot: owner.db, her tab and the mail that had come. `keep` is given the old owner.db before
        it goes, to carry something of it over (the notes she learned)."""
        self.engine.dispose()
        here, old = self.path.parent, self.work / "carried.db"
        if keep is not None:
            shutil.copyfile(self.path, old)
        for p in list(here.iterdir()):
            if p.name.startswith(self.path.name):
                p.unlink()
        for name, data in s.db.items():
            (here / name).write_bytes(data)
        self.engine = open_db(self.path)
        if keep is not None:
            keep(old)
            old.unlink()
        self.gmail, self.delivered, self.ids = FakeGmail(ADDRESS), 0, {}
        self.deliver(count=s.delivered)
        self.sheets.tabs["Fleur"] = copy.deepcopy(s.tab)
