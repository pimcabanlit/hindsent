"""The tables in owner.db: the owner's money and Fleur's work, as fixed fields (docs/architecture.md, Data).

Text from an email, a sheet or the planner is kept only where a person has to see it (a shop's name, a planner entry's
title, a note's subject and value), capped, and it is never read back as an instruction. The diary holds no text at all:
names of kinds, counts and IDs. SQLite itself refuses a row that breaks a rule below, whatever code wrote it. Its
length() and GLOB stop at a NUL character, so each rule on text also refuses one.
"""

import json
from datetime import date, datetime

from sqlalchemy import CheckConstraint, Index, Text, UniqueConstraint, text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from sqlalchemy.types import TypeDecorator

from hindsent.infrastructure.db.engine import UtcTime

SHORT = 80  # a shop, a subject, a title or an ID: what a person sees in a list
LONG = 200  # a note's value
NAME = 40  # a kind, a state, a template's name: small letters and _ only


class Base(DeclarativeBase):
    pass


def no_nul(column: str) -> str:
    return f"instr({column}, char(0)) = 0"


def name(column: str) -> CheckConstraint:
    """A word from our own code, never text from outside: small letters and _, 1 to NAME long."""
    return CheckConstraint(
        f"length({column}) BETWEEN 1 AND {NAME} AND {column} NOT GLOB '*[^a-z_]*' AND {no_nul(column)}",
        name=f"{column}_is_a_name",
    )


def an_id(column: str) -> CheckConstraint:
    """Ours or Gmail's: letters, digits and _.:!#- only, so never a sentence or an address."""
    return CheckConstraint(
        f"length({column}) BETWEEN 1 AND {SHORT} AND {column} NOT GLOB '*[^A-Za-z0-9_.:!#-]*' AND {no_nul(column)}",
        name=f"{column}_is_an_id",
    )


def capped(column: str, most: int) -> CheckConstraint:
    return CheckConstraint(f"length({column}) <= {most} AND {no_nul(column)}", name=f"{column}_capped")


def one_of(column: str, *values: str) -> CheckConstraint:
    return CheckConstraint(f"{column} IN ({', '.join(repr(v) for v in values)})", name=f"{column}_known")


def whole(column: str) -> CheckConstraint:
    """An amount in the currency's smallest unit (centavos for pesos), stored as a whole number."""
    return CheckConstraint(f"{column} IS NULL OR typeof({column}) = 'integer'", name=f"{column}_whole")


def currency(column: str) -> CheckConstraint:
    return CheckConstraint(
        f"length({column}) = 3 AND {column} NOT GLOB '*[^A-Z]*' AND {no_nul(column)}",
        name=f"{column}_is_a_currency",
    )


TIME = "[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9] [0-9][0-9]:[0-9][0-9]:[0-9][0-9].[0-9][0-9][0-9][0-9][0-9][0-9]"
DAY = "[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]"


def a_time(column: str) -> CheckConstraint:
    """As SQLAlchemy writes a time in SQLite, in UTC (engine.UtcTime)."""
    return CheckConstraint(f"{column} GLOB '{TIME}' AND {no_nul(column)}", name=f"{column}_a_time")


def a_day(column: str) -> CheckConstraint:
    return CheckConstraint(f"{column} GLOB '{DAY}' AND {no_nul(column)}", name=f"{column}_a_day")


def count(column: str) -> CheckConstraint:
    return CheckConstraint(f"typeof({column}) = 'integer' AND {column} >= 0", name=f"{column}_a_count")


class Compact(TypeDecorator):
    """JSON written with no spaces, so the diary's rules can say which characters it may hold."""

    impl = Text
    cache_ok = True

    def process_bind_param(self, value, dialect):
        return None if value is None else json.dumps(value, separators=(",", ":"))

    def process_result_value(self, value, dialect):
        return None if value is None else json.loads(value)


class GoalRow(Base):
    """A money goal: what it is, how much by when, and the budget line that feeds it, if any."""

    __tablename__ = "goals"
    __table_args__ = (
        an_id("id"), capped("title", SHORT), whole("target"), currency("currency"), capped("line", SHORT),
        one_of("state", "active", "reached", "dropped"),
        a_day("due"), a_time("added_at"),
    )  # fmt: skip

    id: Mapped[str] = mapped_column(primary_key=True)
    title: Mapped[str]
    target: Mapped[int]
    currency: Mapped[str]
    due: Mapped[date | None]
    line: Mapped[str | None]
    state: Mapped[str]
    added_at: Mapped[datetime] = mapped_column(UtcTime)


class ExpenseRow(Base):
    """One payment she logged: the day, the amount and currency, the shop, the line (none means no line covers it),
    where it came from and who logged it. The same source is logged once."""

    __tablename__ = "expenses"
    __table_args__ = (
        an_id("id"), whole("amount"), currency("currency"), whole("pesos"), capped("shop", SHORT),
        capped("line", SHORT), one_of("source", "receipt", "answer", "sheet"), capped("source_id", SHORT), name("logged_by"),
        one_of("state", "logged", "undone"),
        UniqueConstraint("source", "source_id", name="each_source_once"),
        a_day("paid_on"), a_time("logged_at"),
        Index("expenses_by_day", "paid_on", "id"),
    )  # fmt: skip

    id: Mapped[str] = mapped_column(primary_key=True)
    paid_on: Mapped[date]
    amount: Mapped[int]
    currency: Mapped[str]
    pesos: Mapped[int | None]  # in centavos, when the payment wasn't in pesos
    shop: Mapped[str]
    line: Mapped[str | None]
    source: Mapped[str]
    source_id: Mapped[
        str
    ]  # a receipt's Gmail ID; for an answer, the chat turn and the expense's number in it
    # (ct_...:1), or the check-in it came from; or a sheet row
    logged_by: Mapped[str]
    logged_at: Mapped[datetime] = mapped_column(UtcTime)
    state: Mapped[str]


class PlannerEventRow(Base):
    """A planner entry as she last read it, where it sits, and what she makes of it."""

    __tablename__ = "planner_events"
    __table_args__ = (
        an_id("id"), capped("title", SHORT), capped("place", SHORT), whole("cost"), currency("currency"),
        capped("line", SHORT), one_of("state", "planned", "crossed_out", "gone"),
        UniqueConstraint("place", name="one_event_a_place"),
        a_day("starts_on"), a_day("ends_on"), a_time("first_seen_at"), a_time("last_seen_at"),
        Index("events_by_day", "starts_on", "id"),
    )  # fmt: skip

    id: Mapped[str] = mapped_column(primary_key=True)
    place: Mapped[str]  # the tab and cell it was read from
    title: Mapped[str]
    starts_on: Mapped[date]
    ends_on: Mapped[date | None]
    cost: Mapped[int | None]
    currency: Mapped[str]
    line: Mapped[str | None]
    state: Mapped[str]
    first_seen_at: Mapped[datetime] = mapped_column(UtcTime)
    last_seen_at: Mapped[datetime] = mapped_column(UtcTime)


class CheckinRow(Base):
    """A question for the owner, what it is about, and when to ask. An answer in any place clears it everywhere, and
    becomes an expense or a note."""

    __tablename__ = "checkins"
    __table_args__ = (
        an_id("id"), name("kind"), name("about"), an_id("about_id"),
        one_of("state", "waiting", "answered", "dropped"), one_of("became", "expense", "note", "nothing"),
        an_id("became_id"),
        a_time("ask_at"), a_time("answered_at"),
        Index("checkins_waiting", "state", "ask_at"),
    )  # fmt: skip

    id: Mapped[str] = mapped_column(primary_key=True)
    kind: Mapped[str]  # which question, by its template's name
    about: Mapped[str]  # planner_event, expense, goal or none
    about_id: Mapped[str | None]
    ask_at: Mapped[datetime] = mapped_column(UtcTime)
    state: Mapped[str]
    answered_at: Mapped[datetime | None] = mapped_column(UtcTime)
    became: Mapped[str | None]
    became_id: Mapped[str | None]


class ScheduleRow(Base):
    """One of her own follow-ups, and when it is due. Their cap is in domain code (schedule.py)."""

    __tablename__ = "schedule"
    __table_args__ = (
        an_id("id"), name("kind"), name("about"), an_id("about_id"), one_of("state", "booked", "done", "cancelled"),
        a_time("due_at"), a_time("booked_at"), a_time("done_at"),
        Index("schedule_due", "state", "due_at"),
    )  # fmt: skip

    id: Mapped[str] = mapped_column(primary_key=True)
    kind: Mapped[str]
    about: Mapped[str]
    about_id: Mapped[str | None]
    due_at: Mapped[datetime] = mapped_column(UtcTime)
    booked_at: Mapped[datetime] = mapped_column(UtcTime)
    state: Mapped[str]
    done_at: Mapped[datetime | None] = mapped_column(UtcTime)


class NoteRow(Base):
    """A memory note: a kind, a subject, a value, its source, when it was made and last used, and its state. Notes
    come only from the owner's answers and corrections, their own words in the chat (kept on their "Remember it"),
    counted outcomes and the planner, never from an email. Its sources since 0024."""

    __tablename__ = "notes"
    __table_args__ = (
        an_id("id"), one_of("namespace", "owner", "fleur"), name("kind"), capped("subject", SHORT),
        capped("value", LONG),
        one_of("source", "answer", "chat", "correction", "outcome", "planner"), capped("source_id", SHORT),
        one_of("state", "kept", "merged", "clashing", "forgotten"),
        a_time("made_at"), a_time("used_at"),
        Index("notes_by_kind", "namespace", "kind", "state"),
    )  # fmt: skip

    id: Mapped[str] = mapped_column(primary_key=True)
    namespace: Mapped[str]
    kind: Mapped[str]
    subject: Mapped[str]
    value: Mapped[str]
    source: Mapped[str]
    source_id: Mapped[str]
    made_at: Mapped[datetime] = mapped_column(UtcTime)
    used_at: Mapped[datetime | None] = mapped_column(UtcTime)
    state: Mapped[str]


class DiaryRow(Base):
    """The trace: for every wake-up, task, model call, tool call and check-in, what started it, counts, IDs, tokens,
    cost and the outcome. Never content or addresses."""

    __tablename__ = "diary"
    __table_args__ = (
        name("event"), name("started_by"), name("outcome"), an_id("job_id"),
        # names and whole numbers of 0 or more: only these characters, and a digit after every colon
        CheckConstraint(
            "json_valid(counts) AND json_type(counts) = 'object' AND length(counts) <= 4000"
            " AND counts NOT GLOB '*[^a-z0-9_\":,{}]*' AND counts NOT GLOB '*:[^0-9]*' AND counts NOT GLOB '*[^0-9:][0-9]*'"
            " AND counts NOT GLOB '*[^\"]:*' AND counts NOT GLOB '*\"\"*' AND instr(counts, char(0)) = 0",
            name="counts_are_names_and_numbers",
        ),
        # a list of IDs: an ID's characters and the list's, so no space, @ or escape such as \u0040
        CheckConstraint(
            "json_valid(ids) AND json_type(ids) = 'array' AND length(ids) <= 8500"
            " AND ids NOT GLOB '*[^]A-Za-z0-9_.:!#\",[-]*' AND instr(ids, char(0)) = 0",
            name="ids_are_ids",
        ),
        count("tokens_in"), count("tokens_out"), count("cost"),
        a_time("at"),
        Index("diary_by_time", "at"),
    )  # fmt: skip

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    at: Mapped[datetime] = mapped_column(UtcTime)
    event: Mapped[str]
    started_by: Mapped[str]
    job_id: Mapped[str | None]
    counts: Mapped[dict] = mapped_column(Compact)
    ids: Mapped[list] = mapped_column(Compact)
    tokens_in: Mapped[int]
    tokens_out: Mapped[int]
    cost: Mapped[int]  # in millionths of a dollar
    outcome: Mapped[str]


ROWS_A_WRITE = 200  # rows in one write, as the log writer's APPEND_MAX


class LogWriteRow(Base):
    """One write to her tab: the rows it fills, a hash of each row as she wrote it, the receipt of each, and how far it
    got: planned, sent, done, or undone; not_written when a crash left nothing in the sheet. No words of an email."""

    __tablename__ = "log_writes"
    __table_args__ = (
        an_id("id"), capped("place", SHORT),
        CheckConstraint("typeof(first_row) = 'integer' AND first_row >= 2", name="first_row_after_the_heading"),
        CheckConstraint(f"typeof(rows) = 'integer' AND rows BETWEEN 1 AND {ROWS_A_WRITE}", name="rows_one_write"),
        # one hash a row, 64 hex characters each, one after the other
        CheckConstraint(
            "typeof(hashes) = 'text' AND length(hashes) = rows * 64 AND hashes NOT GLOB '*[^0-9a-f]*'"
            " AND instr(hashes, char(0)) = 0",
            name="hashes_are_hashes",
        ),
        # a list of the rows' receipt IDs: each one quoted, none empty, no comma or bracket inside one
        CheckConstraint(
            "json_valid(sources) AND json_type(sources) = 'array' AND json_array_length(sources) = rows"
            " AND length(sources) <= 17000 AND sources NOT GLOB '*[^]A-Za-z0-9_.:!#\",[-]*'"
            " AND length(sources) - length(replace(sources, '\"', '')) = 2 * rows"
            " AND length(sources) - length(replace(sources, ',', '')) = rows - 1"
            " AND length(sources) - length(replace(sources, '[', '')) = 1 AND instr(sources, '\"\"') = 0"
            " AND instr(sources, char(0)) = 0",
            name="sources_are_ids",
        ),
        CheckConstraint(
            "place = 'Fleur!A' || first_row || '\\:H' || (first_row + rows - 1) AND first_row + rows - 1 <= 20000",
            name="place_is_its_rows",
        ),
        one_of("state", "planned", "sent", "done", "undone", "not_written"),
        CheckConstraint("typeof(kept) = 'integer' AND kept BETWEEN 0 AND rows", name="kept_a_count"),
        a_time("planned_at"), a_time("sent_at"), a_time("done_at"), a_time("undone_at"),
        Index("log_writes_open", "state", "planned_at"),
    )  # fmt: skip

    id: Mapped[str] = mapped_column(primary_key=True)
    place: Mapped[str]  # Fleur!A2:H4
    first_row: Mapped[int]
    rows: Mapped[int]
    hashes: Mapped[str]  # each row's, 64 hex characters, one after the other
    sources: Mapped[list] = mapped_column(Compact)  # the receipt's Gmail ID of each row
    state: Mapped[str]
    kept: Mapped[int]  # rows the owner changed since, which an undo left as they are
    planned_at: Mapped[datetime] = mapped_column(UtcTime)
    sent_at: Mapped[datetime | None] = mapped_column(UtcTime)
    done_at: Mapped[datetime | None] = mapped_column(UtcTime)
    undone_at: Mapped[datetime | None] = mapped_column(UtcTime)


# What the daily run handled (docs/architecture.md, The daily run). Every outcome a message can have, as a word
HANDLED = (
    "logged", "already_logged", "refund", "money_in", "asks_to_pay", "not_money", "asked", "held_code",
    "held_full_number", "repeat", "unreadable", "sent",
)  # fmt: skip


class MailSeenRow(Base):
    """One message the daily run handled, by Gmail's ID: when it came, a hash of its sender, subject and text (so the
    same receipt sent again is known), what became of it and which run. No words of an email."""

    __tablename__ = "mail_seen"
    __table_args__ = (
        an_id("message_id"), an_id("job_id"), one_of("outcome", *HANDLED),
        CheckConstraint(
            "words IS NULL OR (typeof(words) = 'text' AND length(words) = 64 AND words NOT GLOB '*[^0-9a-f]*' AND instr(words, char(0)) = 0)",
            name="words_a_hash",
        ),
        a_time("received_at"), a_time("handled_at"),
        Index("mail_seen_by_time", "received_at"),
    )  # fmt: skip

    message_id: Mapped[str] = mapped_column(primary_key=True)
    received_at: Mapped[datetime | None] = mapped_column(UtcTime)  # None for a message that couldn't be read
    words: Mapped[str | None]
    outcome: Mapped[str]
    job_id: Mapped[str]
    handled_at: Mapped[datetime] = mapped_column(UtcTime)


class CursorRow(Base):
    """Where the daily run reads from: the last message it handled, or the time the owner chose to start from."""

    __tablename__ = "cursors"
    __table_args__ = (
        one_of("name", "mail"), an_id("job_id"), one_of("set_by", "owner", "run"), a_time("since"), a_time("moved_at"),
    )  # fmt: skip

    name: Mapped[str] = mapped_column(primary_key=True)
    since: Mapped[datetime] = mapped_column(UtcTime)
    set_by: Mapped[str]
    job_id: Mapped[str | None]
    moved_at: Mapped[datetime] = mapped_column(UtcTime)


class SheetCopyRow(Base):
    """What one of the owner's spreadsheets held the last time she read it, as a hash, for the quiet-days count
    (domain/checkins.py): when she first read it, when she last did, and when what it held last changed. No cell, no
    tab name, nothing typed."""

    __tablename__ = "sheet_copies"
    __table_args__ = (
        one_of("sheet", "budget", "planner"),
        CheckConstraint(
            "typeof(hash) = 'text' AND length(hash) = 64 AND hash NOT GLOB '*[^0-9a-f]*' AND instr(hash, char(0)) = 0",
            name="hash_is_a_hash",
        ),
        count("tabs"),
        a_time("first_read_at"), a_time("read_at"), a_time("changed_at"),
        CheckConstraint("first_read_at <= read_at", name="first_read_first"),
        CheckConstraint("changed_at IS NULL OR changed_at BETWEEN first_read_at AND read_at", name="changed_between"),
    )  # fmt: skip

    sheet: Mapped[str] = mapped_column(primary_key=True)
    hash: Mapped[str]  # of every tab but hers, as typed
    tabs: Mapped[int]
    first_read_at: Mapped[datetime] = mapped_column(UtcTime)
    read_at: Mapped[datetime] = mapped_column(UtcTime)
    changed_at: Mapped[datetime | None] = mapped_column(UtcTime)  # None: the same since she first read it


# The 8 AM note (build plan, Phase 4, task 5; docs/architecture.md, Overnight, then the 8 AM note)
COMING_MAX = 3  # coming costs with no line that one note names; the rest are counted
ASKS_MAX = 5  # her questions that one note names; the rest are counted
TROUBLE = (
    "mail", "sheets", "planner", "thinking", "spend", "log", "other", "no_start", "no_run", "memory",
    # her limits and the pause (build plan, Phase 8, task 4)
    "paused", "spend_hour", "calls",
)  # fmt: skip


class BriefRow(Base):
    """One morning's note, as fixed fields, made by plain code from the tables at the end of the daily run, and how
    far it got. `items` holds the coming costs and her questions it names: days, centavos, kinds and a planner entry's
    title capped as a title, for the page to show as a quote. Fleur's words are templates (fleur.py), never stored."""

    __tablename__ = "briefs"
    __table_args__ = (
        a_day("day"), an_id("job_id"), name("outcome"), one_of("trouble", *TROUBLE),
        count("logged"), whole("logged_pesos"), count("not_logged"), count("coming"), count("asks"),
        CheckConstraint("nudge_days IS NULL OR (typeof(nudge_days) = 'integer' AND nudge_days >= 0)",
                        name="nudge_days_a_count"),
        CheckConstraint("typeof(looked_ahead) = 'integer' AND looked_ahead IN (0, 1)", name="looked_ahead_a_flag"),
        CheckConstraint(
            "json_valid(items) AND json_type(items) = 'object' AND length(items) <= 4000 AND instr(items, char(0)) = 0",
            name="items_capped",
        ),
        one_of("state", "made", "sending", "sent"),
        count("pushed"), count("push_failed"),
        a_time("made_at"), a_time("sent_at"),
    )  # fmt: skip

    day: Mapped[date] = mapped_column(primary_key=True)  # Manila's
    made_at: Mapped[datetime] = mapped_column(UtcTime)
    job_id: Mapped[str | None]  # the run that made it; None for the note sent when no run made one
    outcome: Mapped[str]  # the run's, as the diary has it
    trouble: Mapped[str | None]  # the step that couldn't finish, as a word of TROUBLE
    logged: Mapped[int]  # expenses she logged since the note before
    logged_pesos: Mapped[int]  # their pesos, in centavos
    not_logged: Mapped[int]  # receipts she couldn't be sure of, and didn't log
    looked_ahead: Mapped[int]  # 1 when this morning's look-ahead ran, so `coming` is known
    coming: Mapped[int]  # coming costs with no line
    asks: Mapped[int]  # her questions waiting, nudges aside
    nudge_days: Mapped[int | None]  # the quiet days, on the morning she nudges
    items: Mapped[dict] = mapped_column(Compact)
    state: Mapped[str]
    sent_at: Mapped[datetime | None] = mapped_column(UtcTime)
    pushed: Mapped[int]
    push_failed: Mapped[int]


PUSH_HOST = "web.push.apple.com"  # the only push service a phone may sign up with (Spike log 19)
SUBSCRIPTIONS_MAX = 5  # phones signed up at once; a sixth puts the oldest aside


class PushSubscriptionRow(Base):
    """One phone signed up for her notes: its push address and the two keys its notes are encrypted to. The address
    is a secret of its own (architecture.md, The web push signing key), so it is never logged or shown."""

    __tablename__ = "push_subscriptions"
    __table_args__ = (
        an_id("id"),
        CheckConstraint(
            f"length(endpoint) BETWEEN 30 AND 1024 AND endpoint GLOB 'https://{PUSH_HOST}/*'"
            " AND endpoint NOT GLOB '*[^A-Za-z0-9_.~:/?#@!$&()*+,;=%-]*' AND instr(endpoint, char(0)) = 0",
            name="endpoint_is_apples",
        ),
        CheckConstraint("length(p256dh) = 87 AND p256dh NOT GLOB '*[^A-Za-z0-9_-]*'", name="p256dh_a_key"),
        CheckConstraint("length(auth) = 22 AND auth NOT GLOB '*[^A-Za-z0-9_-]*'", name="auth_a_key"),
        UniqueConstraint("endpoint", name="each_phone_once"),
        one_of("state", "active", "gone", "replaced"),
        CheckConstraint("last_status IS NULL OR (typeof(last_status) = 'integer' AND last_status BETWEEN 0 AND 999)",
                        name="last_status_a_status"),
        a_time("added_at"), a_time("sent_at"),
    )  # fmt: skip

    id: Mapped[str] = mapped_column(primary_key=True)
    endpoint: Mapped[str]
    p256dh: Mapped[str]  # base64url, no padding
    auth: Mapped[str]
    added_at: Mapped[datetime] = mapped_column(UtcTime)
    state: Mapped[str]
    sent_at: Mapped[datetime | None] = mapped_column(UtcTime)
    last_status: Mapped[int | None]  # the push service's answer to the last note, 0 for none


class SheetMapRow(Base):
    """Her map of the owner's budget sheet (domain/sheetmap.py): the tab that holds the plan and the places of its
    cells, never what they hold, with a hash of the tab's layout and the fingerprint the owner says yes to. One waits
    for the owner's yes at a time, and one is confirmed at a time; a newer one replaces the one before."""

    __tablename__ = "sheet_maps"
    __table_args__ = (
        an_id("id"), one_of("sheet", "budget"), capped("tab", 100),
        CheckConstraint("length(tab) >= 1", name="tab_named"),
        CheckConstraint(
            "json_valid(body) AND json_type(body) = 'object' AND length(body) <= 20000 AND instr(body, char(0)) = 0",
            name="body_is_a_map",
        ),
        CheckConstraint(
            "typeof(layout) = 'text' AND length(layout) = 64 AND layout NOT GLOB '*[^0-9a-f]*'"
            " AND instr(layout, char(0)) = 0",
            name="layout_is_a_hash",
        ),
        CheckConstraint(
            "typeof(fingerprint) = 'text' AND length(fingerprint) = 64 AND fingerprint NOT GLOB '*[^0-9a-f]*'"
            " AND instr(fingerprint, char(0)) = 0",
            name="fingerprint_is_a_hash",
        ),
        CheckConstraint("typeof(lines) = 'integer' AND lines BETWEEN 1 AND 100", name="lines_a_count"),
        one_of("state", "waiting", "confirmed", "replaced", "declined"), an_id("job_id"),
        a_time("made_at"), a_time("decided_at"),
        CheckConstraint("(state = 'waiting') = (decided_at IS NULL)", name="decided_unless_waiting"),
        CheckConstraint("decided_at IS NULL OR decided_at >= made_at", name="decided_after_made"),
        Index("one_map_waiting", "state", unique=True, sqlite_where=text("state = 'waiting'")),
        Index("one_map_confirmed", "state", unique=True, sqlite_where=text("state = 'confirmed'")),
    )  # fmt: skip

    id: Mapped[str] = mapped_column(primary_key=True)
    sheet: Mapped[str]
    tab: Mapped[str]
    body: Mapped[str]  # the map's cells, as sheetmap.Map.as_json gives them
    layout: Mapped[str]  # sheetmap.layout of the tab when she mapped it
    fingerprint: Mapped[str]  # sheetmap.fingerprint: what the owner says yes to
    lines: Mapped[int]
    state: Mapped[str]
    job_id: Mapped[str]
    made_at: Mapped[datetime] = mapped_column(UtcTime)
    decided_at: Mapped[datetime | None] = mapped_column(UtcTime)


class PlannerMapRow(Base):
    """Her map of the owner's planner (domain/plannermap.py): where each month of a calendar and each dated list sits,
    by places, columns and numbers, never what the cells hold, with a hash of the planner's layout and the fingerprint
    the owner says yes to. One waits for the owner's yes at a time, and one is confirmed at a time."""

    __tablename__ = "planner_maps"
    __table_args__ = (
        an_id("id"),
        CheckConstraint(
            "json_valid(body) AND json_type(body) = 'object' AND length(body) <= 20000 AND instr(body, char(0)) = 0",
            name="body_is_a_map",
        ),
        CheckConstraint(
            "typeof(layout) = 'text' AND length(layout) = 64 AND layout NOT GLOB '*[^0-9a-f]*'"
            " AND instr(layout, char(0)) = 0",
            name="layout_is_a_hash",
        ),
        CheckConstraint(
            "typeof(fingerprint) = 'text' AND length(fingerprint) = 64 AND fingerprint NOT GLOB '*[^0-9a-f]*'"
            " AND instr(fingerprint, char(0)) = 0",
            name="fingerprint_is_a_hash",
        ),
        CheckConstraint("typeof(months) = 'integer' AND months BETWEEN 0 AND 60", name="months_a_count"),
        CheckConstraint("typeof(lists) = 'integer' AND lists BETWEEN 0 AND 10", name="lists_a_count"),
        CheckConstraint("months + lists >= 1", name="maps_something"),
        one_of("state", "waiting", "confirmed", "replaced", "declined"), an_id("job_id"),
        a_time("made_at"), a_time("decided_at"),
        CheckConstraint("(state = 'waiting') = (decided_at IS NULL)", name="decided_unless_waiting"),
        CheckConstraint("decided_at IS NULL OR decided_at >= made_at", name="decided_after_made"),
        Index("one_planner_map_waiting", "state", unique=True, sqlite_where=text("state = 'waiting'")),
        Index("one_planner_map_confirmed", "state", unique=True, sqlite_where=text("state = 'confirmed'")),
    )  # fmt: skip

    id: Mapped[str] = mapped_column(primary_key=True)
    body: Mapped[str]  # plannermap.Map.as_json
    layout: Mapped[str]  # plannermap.layout of the planner when she mapped it
    fingerprint: Mapped[str]  # plannermap.fingerprint: what the owner says yes to
    months: Mapped[int]
    lists: Mapped[int]
    state: Mapped[str]
    job_id: Mapped[str]
    made_at: Mapped[datetime] = mapped_column(UtcTime)
    decided_at: Mapped[datetime | None] = mapped_column(UtcTime)


class MemoryRecordRow(Base):
    """Which notes are in the index, and the hash of each as it was sent (domain/notes.py, Record.hash). A kept note
    with no row, or another hash, waits to be sent; a row whose note isn't kept waits to be deleted from the index by
    its ID. No text: the notes themselves are in `notes`, which the index is rebuilt from."""

    __tablename__ = "memory_records"
    __table_args__ = (
        an_id("note_id"), one_of("namespace", "owner", "fleur"),
        CheckConstraint(
            "typeof(hash) = 'text' AND length(hash) = 64 AND hash NOT GLOB '*[^0-9a-f]*' AND instr(hash, char(0)) = 0",
            name="hash_is_a_hash",
        ),
        a_time("sent_at"),
    )  # fmt: skip

    note_id: Mapped[str] = mapped_column(primary_key=True)
    namespace: Mapped[str]
    hash: Mapped[str]
    sent_at: Mapped[datetime] = mapped_column(UtcTime)


# The owner's corrections (build plan, Phase 5, task 2; domain/corrections.py)
CORRECTED = ("line", "amount", "line_and_amount", "monthly", "added", "removed")


class CorrectionRow(Base):
    """A change the owner made that she learns from: a row she logged with another line or amount, or a budget line
    with another monthly amount, added or gone. A row's change is known by its expense and a hash of the row as the
    owner left it, so it is recorded once. `subject` is the shop she logged, or the line, for the question to quote.
    Her notes from it are keyed by the expense, or by this row's ID (domain/corrections.py)."""

    __tablename__ = "corrections"
    __table_args__ = (
        an_id("id"), one_of("about", "expense", "plan_line"), an_id("expense_id"),
        CheckConstraint(
            "row_hash IS NULL OR (typeof(row_hash) = 'text' AND length(row_hash) = 64"
            " AND row_hash NOT GLOB '*[^0-9a-f]*' AND instr(row_hash, char(0)) = 0)",
            name="row_hash_a_hash",
        ),
        CheckConstraint("(about = 'expense') = (expense_id IS NOT NULL AND row_hash IS NOT NULL)",
                        name="a_row_names_its_expense"),
        capped("subject", SHORT), CheckConstraint("length(subject) >= 1", name="subject_named"),
        one_of("what", *CORRECTED), an_id("checkin_id"), an_id("job_id"), a_time("seen_at"),
        UniqueConstraint("expense_id", "row_hash", name="each_change_once"),
    )  # fmt: skip

    id: Mapped[str] = mapped_column(primary_key=True)
    about: Mapped[str]
    expense_id: Mapped[str | None]
    row_hash: Mapped[str | None]  # logbook.fingerprint of the row as the owner left it: no words
    subject: Mapped[str]
    what: Mapped[str]
    checkin_id: Mapped[str | None]  # her question about it, if she asked one
    job_id: Mapped[str | None]
    seen_at: Mapped[datetime] = mapped_column(UtcTime)


class PlanSeenRow(Base):
    """The plan's lines and their monthly amounts as the last run read them, and by which map, so the next run can
    tell a line the owner changed. Replaced whole after each run that read the plan whole."""

    __tablename__ = "plan_seen"
    __table_args__ = (
        capped("line", SHORT), CheckConstraint("length(line) >= 1", name="line_named"), an_id("basis"),
        CheckConstraint("typeof(centavos) = 'integer'", name="centavos_whole"), a_time("seen_at"),
    )  # fmt: skip

    line: Mapped[str] = mapped_column(primary_key=True)
    basis: Mapped[str]  # the confirmed map's ID, or "layout" for the plan read without one
    centavos: Mapped[int]
    seen_at: Mapped[datetime] = mapped_column(UtcTime)


MARKS = ("merged", "clashing", "old", "retired")
NOTE_STATES = ("kept", "merged", "clashing", "forgotten")


class DreamRow(Base):
    """One night's dream (domain/dreaming.py): when it ran, the last new note it looked at, where the next one starts
    after, and when the owner undid it. No text."""

    __tablename__ = "dreams"
    __table_args__ = (
        an_id("id"), a_time("at"), a_time("through_at"), an_id("through_id"), a_time("undone_at"),
        CheckConstraint("(through_at IS NULL) = (through_id IS NULL)", name="through_whole"),
    )  # fmt: skip

    id: Mapped[str] = mapped_column(primary_key=True)
    at: Mapped[datetime] = mapped_column(UtcTime)
    through_at: Mapped[datetime | None] = mapped_column(UtcTime)
    through_id: Mapped[str | None]
    undone_at: Mapped[datetime | None] = mapped_column(UtcTime)


class NoteMarkRow(Base):
    """Each change a dream made to a note: merged into another, clashing with another, looking old, or retired, with
    the note's state before, so the dream can be undone. IDs and words of our own only."""

    __tablename__ = "note_marks"
    __table_args__ = (
        an_id("dream_id"), an_id("note_id"), one_of("mark", *MARKS), an_id("other"), one_of("was", *NOTE_STATES),
        a_time("made_at"), a_time("undone_at"),
    )  # fmt: skip

    dream_id: Mapped[str] = mapped_column(primary_key=True)
    note_id: Mapped[str] = mapped_column(primary_key=True)
    mark: Mapped[str]
    other: Mapped[str | None]  # the note it was merged into or clashes with
    was: Mapped[str]
    made_at: Mapped[datetime] = mapped_column(UtcTime)
    undone_at: Mapped[datetime | None] = mapped_column(UtcTime)


TOKEN_PURPOSES = ("memory",)
CHOICES = ("forgot", "settled")


class FormTokenRow(Base):
    """A one-time form token for a page of her site (safety promise 17): only its hash, the page it is for, when it
    was made and when it was used. A token is good once, for a while, on its own page."""

    __tablename__ = "form_tokens"
    __table_args__ = (
        CheckConstraint(
            "typeof(hash) = 'text' AND length(hash) = 64 AND hash NOT GLOB '*[^0-9a-f]*' AND instr(hash, char(0)) = 0",
            name="hash_is_a_hash",
        ),
        one_of("purpose", *TOKEN_PURPOSES), a_time("made_at"), a_time("used_at"),
    )  # fmt: skip

    hash: Mapped[str] = mapped_column(primary_key=True)
    purpose: Mapped[str]
    made_at: Mapped[datetime] = mapped_column(UtcTime)
    used_at: Mapped[datetime | None] = mapped_column(UtcTime)


class MemoryChoiceRow(Base):
    """Each note the owner changed on the memory page: forgot it, or settled a clash, with its state before and after.
    The owner's own record, kept apart from a dream's `note_marks`, so undoing a dream never puts back a note the owner
    settled. IDs and words of our own only."""

    __tablename__ = "memory_choices"
    __table_args__ = (
        an_id("choice_id"), an_id("note_id"), one_of("act", *CHOICES), one_of("was", *NOTE_STATES),
        one_of("now", *NOTE_STATES), a_time("made_at"),
    )  # fmt: skip

    choice_id: Mapped[str] = mapped_column(primary_key=True)
    note_id: Mapped[str] = mapped_column(primary_key=True)
    act: Mapped[str]
    was: Mapped[str]
    now: Mapped[str]
    made_at: Mapped[datetime] = mapped_column(UtcTime)


# Her site's copy of the month (build plan, Phase 6, task 1): the site reads owner.db and nothing else, so the daily
# run keeps what plain code counted from the sheet (services/site_copy.py)
VERDICTS = ("in_budget", "over", "unsure")
LINES_KEPT = 100  # a plan's lines, as her map hands in at most (sheetmap.py)


class MonthStandingRow(Base):
    """A month's standing as the last run counted it from the sheet (domain/standing.py): in budget, over or unsure,
    the pay, what went on no line and how many cells couldn't be read. Its lines are in `budget_lines`. Replaced whole
    by each run in the month. Amounts in centavos; no text."""

    __tablename__ = "month_standing"
    __table_args__ = (
        a_day("month"), CheckConstraint("month GLOB '*-01'", name="month_its_first_day"), an_id("job_id"),
        a_time("counted_at"), one_of("verdict", *VERDICTS), whole("pay"), whole("no_line"),
        CheckConstraint("no_line IS NOT NULL", name="no_line_counted"), count("problems"),
        CheckConstraint(f"typeof(lines) = 'integer' AND lines BETWEEN 0 AND {LINES_KEPT}", name="lines_kept"),
        CheckConstraint("verdict != 'unsure' OR lines = 0", name="unsure_keeps_no_lines"),
        CheckConstraint("(verdict = 'unsure') = (problems > 0)", name="unsure_when_a_cell_was_unread"),
    )  # fmt: skip

    month: Mapped[date] = mapped_column(primary_key=True)  # its first day
    job_id: Mapped[str | None]  # the run that counted it
    counted_at: Mapped[datetime] = mapped_column(UtcTime)
    verdict: Mapped[str]
    pay: Mapped[int | None]
    no_line: Mapped[int]  # spent on no line, or on a line the plan doesn't have
    problems: Mapped[int]  # cells of the plan or her tab that couldn't be read
    lines: Mapped[int]


class BudgetLineRow(Base):
    """One line of the plan in a month's standing: its name as typed, what it gets a month and what was spent on it,
    in the plan's order. None is kept for a month that was unsure."""

    __tablename__ = "budget_lines"
    __table_args__ = (
        a_day("month"),
        CheckConstraint(f"typeof(position) = 'integer' AND position BETWEEN 1 AND {LINES_KEPT}", name="position_kept"),
        capped("line", SHORT), CheckConstraint("length(line) >= 1", name="line_named"),
        whole("budget"), whole("spent"), CheckConstraint("budget IS NOT NULL AND spent IS NOT NULL", name="counted"),
        UniqueConstraint("month", "line", name="each_line_once_a_month"),
    )  # fmt: skip

    month: Mapped[date] = mapped_column(primary_key=True)
    position: Mapped[int] = mapped_column(primary_key=True)  # from 1, in the plan's order
    line: Mapped[str]
    budget: Mapped[int]
    spent: Mapped[int]


COMING_KEPT = 50  # coming costs with no line that her site keeps from one look-ahead; the rest are counted
BASES = ("past", "typed", "none")


class ComingLookRow(Base):
    """Her last look-ahead for her site: the Manila day it read the planner, when, and how many coming costs it found
    with no budget line. Only the latest is kept; its costs are in `coming_costs`. No text."""

    __tablename__ = "coming_look"
    __table_args__ = (
        a_day("day"), an_id("job_id"), a_time("read_at"), count("coming"),
        CheckConstraint(f"typeof(kept) = 'integer' AND kept BETWEEN 0 AND {COMING_KEPT}", name="kept_capped"),
        CheckConstraint("kept <= coming", name="kept_of_coming"),
    )  # fmt: skip

    day: Mapped[date] = mapped_column(primary_key=True)  # Manila's
    job_id: Mapped[str | None]  # the run that looked
    read_at: Mapped[datetime] = mapped_column(UtcTime)
    coming: Mapped[int]  # coming costs with no line it found
    kept: Mapped[int]  # of them, kept in coming_costs


class ComingCostRow(Base):
    """One coming cost with no budget line from her last look-ahead, soonest first: the planner entry's title capped as
    a title, its days, plain code's suggested amount in centavos and what it rests on (lookahead.unbudgeted)."""

    __tablename__ = "coming_costs"
    __table_args__ = (
        CheckConstraint(f"typeof(position) = 'integer' AND position BETWEEN 1 AND {COMING_KEPT}",
                        name="position_kept"),
        capped("title", SHORT), CheckConstraint("length(title) >= 1", name="title_named"),
        a_day("first"), a_day("last"), CheckConstraint("last >= first", name="last_not_before_first"),
        whole("centavos"), one_of("basis", *BASES),
        CheckConstraint("(basis = 'none') = (centavos IS NULL)", name="an_amount_unless_none"),
    )  # fmt: skip

    position: Mapped[int] = mapped_column(primary_key=True)  # from 1, soonest first
    title: Mapped[str]
    first: Mapped[date]
    last: Mapped[date]
    centavos: Mapped[int | None]
    basis: Mapped[str]


# How each month ended (build plan, Phase 7, task 5; services/outcomes.py): settled once, some days into the month after,
# with the decisions that led to it by ID. Her look-ahead's judgements are kept for it, one for each planner entry
JUDGED = ("line", "past", "typed", "none")
LINKS = ("logged", "corrected", "suggested")


class SuggestionRow(Base):
    """Her look-ahead's last judgement of a coming planner entry she said costs money, before its first day: the line
    she said covers it, or plain code's suggested amount and what it rests on (lookahead.unbudgeted). Keyed by the entry
    (schedule.entry_key); `gone` once a later look no longer finds it coming, or no longer says it costs money."""

    __tablename__ = "suggestions"
    __table_args__ = (
        an_id("key"), capped("title", SHORT), CheckConstraint("length(title) >= 1", name="title_named"),
        a_day("first"), a_day("last"), CheckConstraint("last >= first", name="last_not_before_first"),
        capped("line", SHORT), CheckConstraint("line IS NULL OR length(line) >= 1", name="line_named"),
        whole("centavos"), one_of("basis", *JUDGED), count("sources"), one_of("state", "standing", "gone"),
        CheckConstraint("(basis = 'line') = (line IS NOT NULL)", name="a_line_when_one_covers_it"),
        CheckConstraint("(basis IN ('line', 'none')) = (centavos IS NULL)", name="an_amount_when_suggested"),
        an_id("first_job"), an_id("job_id"), a_time("first_at"), a_time("last_at"),
        CheckConstraint("first_at <= last_at", name="first_judged_first"),
        Index("suggestions_by_day", "first"),
    )  # fmt: skip

    key: Mapped[str] = mapped_column(primary_key=True)  # the planner entry's, pe_...
    title: Mapped[str]  # the entry's title, capped as a title
    first: Mapped[date]
    last: Mapped[date]
    line: Mapped[str | None]  # the line she said covers it, by its name as the plan has it
    centavos: Mapped[int | None]  # plain code's suggested amount, when no line covers it
    basis: Mapped[str]
    sources: Mapped[int]  # past expenses she named for it
    state: Mapped[str]
    first_job: Mapped[str | None]  # the run that first judged it
    job_id: Mapped[str | None]  # the run that judged it last
    first_at: Mapped[datetime] = mapped_column(UtcTime)
    last_at: Mapped[datetime] = mapped_column(UtcTime)


class MonthEndRow(Base):
    """How a month ended, settled once by the first run SETTLE_DAY days into the month after (domain/outcomes.py): its
    lines' planned amounts as the last run in the month kept them (`month_standing`), and what her tab held for the
    month when it was settled, receipts logged late included. Amounts in centavos; its lines in `month_end_lines`."""

    __tablename__ = "month_ends"
    __table_args__ = (
        a_day("month"), CheckConstraint("month GLOB '*-01'", name="month_its_first_day"),
        one_of("verdict", *VERDICTS), whole("pay"), whole("no_line"),
        CheckConstraint("no_line IS NOT NULL", name="no_line_counted"),
        count("rows"), count("typed"), count("late"),
        CheckConstraint(f"typeof(lines) = 'integer' AND lines BETWEEN 0 AND {LINES_KEPT}", name="lines_kept"),
        CheckConstraint("verdict != 'unsure' OR lines = 0", name="unsure_keeps_no_lines"),
        CheckConstraint("typed <= rows AND late <= rows", name="of_the_rows"),
        an_id("counted_job"), a_time("counted_at"), an_id("job_id"), a_time("settled_at"),
        CheckConstraint("counted_at <= settled_at", name="counted_before_settled"),
    )  # fmt: skip

    month: Mapped[date] = mapped_column(primary_key=True)  # its first day
    verdict: Mapped[str]
    pay: Mapped[int | None]
    no_line: Mapped[int]  # spent on no line of the month's plan
    rows: Mapped[int]  # rows of her tab in the month
    typed: Mapped[int]  # of them, rows that aren't one of her receipts: the owner's own
    late: Mapped[int]  # of them, her receipts logged after the month ended
    lines: Mapped[int]
    counted_job: Mapped[str | None]  # the last run in the month, whose plan this month is counted against
    counted_at: Mapped[datetime] = mapped_column(UtcTime)
    job_id: Mapped[str | None]  # the run that settled it
    settled_at: Mapped[datetime] = mapped_column(UtcTime)


class MonthEndLineRow(Base):
    """One line of a month that ended: what it had planned and what was spent, the rows behind it and her note about
    it (a `month_end` note in her own namespace), if one could be made."""

    __tablename__ = "month_end_lines"
    __table_args__ = (
        a_day("month"),
        CheckConstraint(f"typeof(position) = 'integer' AND position BETWEEN 1 AND {LINES_KEPT}", name="position_kept"),
        capped("line", SHORT), CheckConstraint("length(line) >= 1", name="line_named"),
        whole("planned"), whole("spent"), CheckConstraint("planned IS NOT NULL AND spent IS NOT NULL", name="counted"),
        count("rows"), count("typed"), count("late"),
        CheckConstraint("typed <= rows AND late <= rows", name="of_the_rows"), an_id("note_id"),
        UniqueConstraint("month", "line", name="each_line_once_a_month"),
    )  # fmt: skip

    month: Mapped[date] = mapped_column(primary_key=True)
    position: Mapped[int] = mapped_column(primary_key=True)  # from 1, in the plan's order
    line: Mapped[str]
    planned: Mapped[int]
    spent: Mapped[int]
    rows: Mapped[int]
    typed: Mapped[int]
    late: Mapped[int]
    note_id: Mapped[str | None]


class MonthEndLinkRow(Base):
    """A decision that led to how a month ended, by ID: an expense she logged on the line, a correction the owner made
    to it or to the line, or her look-ahead's judgement of an entry in the month. Position 0 is the month itself:
    spending on no line, and entries no line of the month covered. IDs and words of our own only."""

    __tablename__ = "month_end_links"
    __table_args__ = (
        a_day("month"),
        CheckConstraint(f"typeof(position) = 'integer' AND position BETWEEN 0 AND {LINES_KEPT}", name="position_kept"),
        one_of("kind", *LINKS), an_id("ref"),
        Index("month_end_links_by_ref", "ref"),
    )  # fmt: skip

    month: Mapped[date] = mapped_column(primary_key=True)
    position: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(primary_key=True)
    ref: Mapped[str] = mapped_column(primary_key=True)  # an expense's, a correction's or a suggestion's ID


# Her weekly self-review (build plan, Phase 7, task 4; domain/review.py): a week of her trace and the owner's
# corrections, grouped into issues of fixed kinds, each with one fix for the owner to accept or decline
ISSUE_KINDS = ("shop_line", "tool_refused", "task_fault", "run_fault")
ISSUE_FIXES = ("shop_rule", "check_connector", "check_task", "check_step")
ISSUE_STATES = ("waiting", "accepted", "declined", "undone")
ISSUE_LINKS = ("correction", "expense", "diary")
ISSUES_KEPT = 20


class ReviewRow(Base):
    """A week reviewed, once, by the first run on or after the Monday after it: how many trace lines and corrections
    were read and how many issues came of them. `couldnt_finish` when the week had more lines than one review reads."""

    __tablename__ = "reviews"
    __table_args__ = (
        a_day("week"), one_of("outcome", "done", "couldnt_finish"), count("lines"), count("corrections"),
        CheckConstraint(f"typeof(issues) = 'integer' AND issues BETWEEN 0 AND {ISSUES_KEPT}", name="issues_kept"),
        count("issues_cut"), count("answered"),
        CheckConstraint("outcome = 'done' OR issues = 0", name="no_issues_unless_done"),
        an_id("job_id"), a_time("reviewed_at"),
    )  # fmt: skip

    week: Mapped[date] = mapped_column(primary_key=True)  # its Monday, in Manila
    outcome: Mapped[str]
    lines: Mapped[int]
    corrections: Mapped[int]
    issues: Mapped[int]
    issues_cut: Mapped[int]  # past ISSUES_KEPT
    answered: Mapped[int]  # left out as answered by the owner not long ago
    job_id: Mapped[str | None]
    reviewed_at: Mapped[datetime] = mapped_column(UtcTime)


class ReviewIssueRow(Base):
    """A repeated failure from one week, with its one fix and the fingerprint the owner's yes must match. A shop's
    issue names the shop as she last logged it, her line and the owner's; `key` is the shop squashed (domain/review.py),
    or a name of our own for the others."""

    __tablename__ = "review_issues"
    __table_args__ = (
        an_id("id"), a_day("week"), one_of("kind", *ISSUE_KINDS),
        capped("key", SHORT), CheckConstraint("length(key) >= 1", name="key_named"),
        capped("shop", SHORT), capped("line", SHORT), capped("was", SHORT),
        CheckConstraint("(kind = 'shop_line') = (shop IS NOT NULL AND line IS NOT NULL)", name="a_shop_and_its_line"),
        CheckConstraint("kind = 'shop_line' OR was IS NULL", name="was_only_for_a_shop"),
        CheckConstraint("typeof(times) = 'integer' AND times >= 2", name="repeated"), count("runs"), count("again"),
        count("links_cut"), a_time("first_at"), a_time("last_at"),
        CheckConstraint("first_at <= last_at", name="first_seen_first"),
        one_of("fix", *ISSUE_FIXES),
        CheckConstraint(
            "(kind = 'shop_line' AND fix = 'shop_rule') OR (kind = 'tool_refused' AND fix = 'check_connector')"
            " OR (kind = 'task_fault' AND fix = 'check_task') OR (kind = 'run_fault' AND fix = 'check_step')",
            name="its_kinds_fix",
        ),
        CheckConstraint(
            "typeof(fingerprint) = 'text' AND length(fingerprint) = 64 AND fingerprint NOT GLOB '*[^0-9a-f]*'",
            name="fingerprint_a_hash",
        ),
        one_of("state", *ISSUE_STATES), a_time("answered_at"),
        CheckConstraint("(state = 'waiting') = (answered_at IS NULL)", name="answered_when_not_waiting"),
        CheckConstraint("state != 'undone' OR fix = 'shop_rule'", name="only_a_rule_is_undone"),
        an_id("job_id"),
        Index("review_issues_by_week", "week"),
    )  # fmt: skip

    id: Mapped[str] = mapped_column(primary_key=True)  # ri_...
    week: Mapped[date]
    kind: Mapped[str]
    key: Mapped[str]
    shop: Mapped[str | None]
    line: Mapped[str | None]  # the owner's line, as the plan has it
    was: Mapped[str | None]  # her line
    times: Mapped[int]
    runs: Mapped[int]
    again: Mapped[int]  # times she got it wrong after the owner's correction was seen
    links_cut: Mapped[int]
    first_at: Mapped[datetime] = mapped_column(UtcTime)
    last_at: Mapped[datetime] = mapped_column(UtcTime)
    fix: Mapped[str]
    fingerprint: Mapped[str]
    state: Mapped[str]
    answered_at: Mapped[datetime | None] = mapped_column(UtcTime)
    job_id: Mapped[str | None]


class ReviewLinkRow(Base):
    """What an issue rests on, by ID: a correction and its expense, or a line of her trace (dl_ and its number)."""

    __tablename__ = "review_links"
    __table_args__ = (
        an_id("issue_id"), one_of("kind", *ISSUE_LINKS), an_id("ref"),
    )  # fmt: skip

    issue_id: Mapped[str] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(primary_key=True)
    ref: Mapped[str] = mapped_column(primary_key=True)


class ShopRuleRow(Base):
    """A fix the owner accepted: every receipt from this shop, its name squashed, goes on this line. Applied by plain
    code before her notes (services/review.py, on_rules), so a later correction's note, word for word, still wins."""

    __tablename__ = "shop_rules"
    __table_args__ = (
        capped("key", SHORT), CheckConstraint("length(key) >= 1", name="key_named"),
        CheckConstraint("key NOT GLOB '*[ .,-]*'", name="key_squashed"),
        capped("shop", SHORT), CheckConstraint("length(shop) >= 1", name="shop_named"),
        capped("line", SHORT), CheckConstraint("length(line) >= 1", name="line_named"),
        an_id("issue_id"), a_time("made_at"),
    )  # fmt: skip

    key: Mapped[str] = mapped_column(primary_key=True)
    shop: Mapped[str]  # as she last logged it, for the owner to read
    line: Mapped[str]
    issue_id: Mapped[str]
    made_at: Mapped[datetime] = mapped_column(UtcTime)


# What she may do (build plan, Phase 8, task 3; docs/architecture.md, The proposal, and Approve, apply, undo). A change
# to the plan is a proposal, the owner's yes on its exact fingerprint is an approval, and the worker writes each cell
# only after saving what it held in `changes`. Her site writes a job, and the worker does it (services/worker.py)
PROPOSAL_STATES = ("waiting", "replaced", "declined", "approved", "refused", "applied", "stopped", "undone")
PROPOSAL_BODY_MAX = 20_000  # 50 cells, each a line's name and an amount as the sheet shows it, with room
CELLS_A_PROPOSAL = 50  # as domain/proposal.CELLS_MAX
APPROVAL_OUTCOMES = ("applied", "changed", "expired", "used", "stopped", "unavailable")
CHANGE_STATES = ("planned", "sent", "done", "undone", "not_written")
JOB_KINDS = ("apply", "finish", "undo_change", "undo_day", "chat_log", "undo_log", "edit", "undo_edit")
JOB_STATES = ("waiting", "running", "done", "refused", "stopped")


def a_hash(column: str) -> CheckConstraint:
    return CheckConstraint(
        f"typeof({column}) = 'text' AND length({column}) = 64 AND {column} NOT GLOB '*[^0-9a-f]*'"
        f" AND {no_nul(column)}",
        name=f"{column}_a_hash",
    )


class ProposalRow(Base):
    """A change to the plan waiting for the owner's yes, as `domain/proposal.py` made it: its JSON, the text the
    fingerprint is worked out from, and the fingerprint. The line names and the cells' text in it are the sheet's, kept
    for the owner to read and for the worker to check against the sheet again, never read as an instruction."""

    __tablename__ = "proposals"
    __table_args__ = (
        an_id("id"), a_time("made_at"), one_of("kind", "budget_change"),
        CheckConstraint(
            f"json_valid(body) AND json_type(body) = 'object' AND length(body) <= {PROPOSAL_BODY_MAX}"
            f" AND {no_nul('body')}",
            name="body_capped",
        ),
        a_hash("fingerprint"),
        CheckConstraint(f"typeof(cells) = 'integer' AND cells BETWEEN 1 AND {CELLS_A_PROPOSAL}", name="cells_counted"),
        one_of("state", *PROPOSAL_STATES), an_id("job_id"), a_time("decided_at"),
        CheckConstraint("(state = 'waiting') = (decided_at IS NULL)", name="decided_unless_waiting"),
        Index("proposals_by_state", "state", "made_at"),
    )  # fmt: skip

    id: Mapped[str] = mapped_column(primary_key=True)  # as the proposal's own proposal_id
    made_at: Mapped[datetime] = mapped_column(UtcTime)
    kind: Mapped[str]
    body: Mapped[str]  # Proposal.as_json()
    fingerprint: Mapped[str]
    cells: Mapped[int]
    state: Mapped[str]
    job_id: Mapped[str | None]  # the run or command that made it
    decided_at: Mapped[datetime | None] = mapped_column(UtcTime)


class ApprovalRow(Base):
    """The owner's yes on one proposal's fingerprint, and when. It lasts a day and works once: the worker takes it in
    the statement that marks it used, and says how it ended. A yes the worker couldn't check, as the sheet couldn't be
    read, ends `unavailable` and the proposal waits again, for another yes."""

    __tablename__ = "approvals"
    __table_args__ = (
        an_id("id"), an_id("proposal_id"),
        a_hash("fingerprint"), a_time("approved_at"), a_time("used_at"),
        one_of("outcome", *APPROVAL_OUTCOMES),
        CheckConstraint("outcome IS NULL OR outcome IN ('changed', 'expired', 'used', 'unavailable') OR used_at IS NOT NULL",
                        name="applied_only_once_used"),
        Index("approvals_by_proposal", "proposal_id", "approved_at"),
    )  # fmt: skip

    id: Mapped[str] = mapped_column(primary_key=True)  # ap_...
    proposal_id: Mapped[str]
    fingerprint: Mapped[str]
    approved_at: Mapped[datetime] = mapped_column(UtcTime)
    used_at: Mapped[datetime | None] = mapped_column(UtcTime)
    outcome: Mapped[str | None]


class ChangeRow(Base):
    """One cell an approved change writes, saved before it is touched: the cell, the line, its text as shown when the
    proposal was made, what it held as typed (a number or a text, as JSON), and the amount written. Each moves planned,
    sent, done, or undone; not_written when a crash left the cell as it was. `kept` is a cell the owner changed after
    the change, which an undo left as they made it."""

    __tablename__ = "changes"
    __table_args__ = (
        an_id("approval_id"), an_id("proposal_id"),
        CheckConstraint(f"typeof(position) = 'integer' AND position BETWEEN 1 AND {CELLS_A_PROPOSAL}",
                        name="position_in_a_proposal"),
        capped("tab", SHORT), CheckConstraint("length(tab) >= 1", name="tab_named"),
        CheckConstraint(
            "length(cell) BETWEEN 2 AND 7 AND (cell GLOB '[A-Z][1-9]*' OR cell GLOB '[A-Z][A-Z][1-9]*')"
            f" AND cell NOT GLOB '*[^A-Z0-9]*' AND cell NOT GLOB '*[0-9][A-Z]*' AND {no_nul('cell')}",
            name="cell_is_one_cell",
        ),
        capped("line", SHORT), CheckConstraint("length(line) >= 1", name="line_named"),
        capped("before", SHORT),
        CheckConstraint(
            "json_valid(was) AND json_type(was) IN ('integer', 'real', 'text') AND length(was) <= 400"
            f" AND {no_nul('was')}",
            name="was_a_value",
        ),
        CheckConstraint(f"length(after) BETWEEN 1 AND 11 AND after NOT GLOB '*[^0-9.]*' AND {no_nul('after')}",
                        name="after_an_amount"),
        one_of("state", *CHANGE_STATES),
        CheckConstraint("typeof(kept) = 'integer' AND kept IN (0, 1)", name="kept_a_flag"),
        CheckConstraint("kept = 0 OR state = 'undone'", name="kept_by_an_undo"),
        a_time("planned_at"), a_time("sent_at"), a_time("done_at"), a_time("undone_at"),
    )  # fmt: skip

    approval_id: Mapped[str] = mapped_column(primary_key=True)
    position: Mapped[int] = mapped_column(primary_key=True)  # from 1, in the order written; undone backwards
    proposal_id: Mapped[str]
    tab: Mapped[str]
    cell: Mapped[str]  # B7
    line: Mapped[str]
    before: Mapped[str]  # as shown when the proposal was made, such as 3,000
    was: Mapped[object] = mapped_column(Compact)  # as typed just before the write: 3000, or a text
    after: Mapped[str]  # 4500
    state: Mapped[str]
    kept: Mapped[int]
    planned_at: Mapped[datetime] = mapped_column(UtcTime)
    sent_at: Mapped[datetime | None] = mapped_column(UtcTime)
    done_at: Mapped[datetime | None] = mapped_column(UtcTime)
    undone_at: Mapped[datetime | None] = mapped_column(UtcTime)


class JobRow(Base):
    """Work her site asks the worker for: apply a yes, finish or undo an applied change, undo a day of her logging, log
    what the owner told her in a turn of the chat (`chat_log`, about the turn) or undo that (`undo_log`, about the
    write). The site, or the chat's service with her reply, writes it, the worker takes it within a minute and says how it ended, in counts."""

    __tablename__ = "jobs"
    __table_args__ = (
        an_id("id"), one_of("kind", *JOB_KINDS), an_id("about"),
        CheckConstraint(f"kind != 'undo_day' OR about GLOB '{DAY}'", name="a_day_for_a_day"),
        CheckConstraint("kind != 'chat_log' OR about GLOB 'ct_*'", name="a_turn_for_a_chat_log"),
        CheckConstraint("kind != 'undo_log' OR about GLOB 'w_*'", name="a_write_for_an_undo"),
        CheckConstraint("kind NOT IN ('edit', 'undo_edit') OR about GLOB 'ed_*'", name="a_card_for_an_edit"),
        a_time("asked_at"), a_time("started_at"), a_time("ended_at"),
        one_of("state", *JOB_STATES), name("outcome"),
        CheckConstraint("(state IN ('waiting', 'running')) = (ended_at IS NULL)", name="ended_when_over"),
        CheckConstraint("state = 'waiting' OR started_at IS NOT NULL", name="started_unless_waiting"),
        count("total"), count("done"), count("kept"),
        Index("jobs_by_state", "state", "asked_at"),
    )  # fmt: skip

    id: Mapped[str] = mapped_column(primary_key=True)  # jb_...
    kind: Mapped[str]
    about: Mapped[str]  # an approval's ID, a Manila day for undo_day, a turn, a write, or an edit card
    asked_at: Mapped[datetime] = mapped_column(UtcTime)
    started_at: Mapped[datetime | None] = mapped_column(UtcTime)
    ended_at: Mapped[datetime | None] = mapped_column(UtcTime)
    state: Mapped[str]
    outcome: Mapped[str | None]  # a word of ours: applied, changed, expired, undone, busy...
    total: Mapped[int]  # cells, or rows for a day
    done: Mapped[int]  # written, put back or cleared
    kept: Mapped[int]  # left as the owner made them


# Her limits and the pause (build plan, Phase 8, task 4; services/limits.py). Her site can't reach Fly to pause the
# 7:00 automation, so the owner's switch is a row here, which her daily run reads before it does anything
PAUSED_BY = ("site", "command")


class PauseRow(Base):
    """Each turn of the owner's switch, from her site or a command on the main Sprite: paused, or working again. The
    latest row is how it stands; with none, she works. Each turn also has its diary line."""

    __tablename__ = "pauses"
    __table_args__ = (
        CheckConstraint("typeof(paused) = 'integer' AND paused IN (0, 1)", name="paused_a_flag"),
        one_of("by", *PAUSED_BY),
        a_time("at"),
    )  # fmt: skip

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    at: Mapped[datetime] = mapped_column(UtcTime)
    paused: Mapped[int]  # 1 paused, 0 working again
    by: Mapped[str]  # site or command


# The chat (services/chat.py, domain/chat.py). The owner's own words, as typed on her site and capped, and her reply as
# plain code rendered it: her words, the values plain code read for each marker, and where each came from. Kept here
# only, like the owner's answers to her questions, and never in the diary
CHAT_STATES = ("waiting", "working", "answered", "failed")
CHAT_TEXT = 500  # characters of the owner's message (chat.MESSAGE_MAX)
CHAT_REPLY = 30_000  # characters of her reply as rendered, sources included, as JSON


class ChatTurnRow(Base):
    """One turn of the chat: the owner's message, and her reply once plain code has checked it. One turn waits or is
    worked on at a time."""

    __tablename__ = "chat_turns"
    __table_args__ = (
        an_id("id"), a_time("asked_at"), capped("text", CHAT_TEXT),
        CheckConstraint("length(text) >= 1", name="text_not_empty"),
        one_of("state", *CHAT_STATES), a_time("started_at"), a_time("ended_at"),
        CheckConstraint(
            f"reply IS NULL OR (json_valid(reply) AND json_type(reply) = 'object' AND length(reply) <= {CHAT_REPLY}"
            f" AND {no_nul('reply')})",
            name="reply_is_json",
        ),
        CheckConstraint("(state = 'answered') = (reply IS NOT NULL)", name="reply_when_answered"),
        CheckConstraint(
            f"why IS NULL OR (length(why) BETWEEN 1 AND {NAME} AND why NOT GLOB '*[^a-z_]*' AND {no_nul('why')})",
            name="why_is_a_name",
        ),
        CheckConstraint("(state = 'failed') = (why IS NOT NULL)", name="why_when_failed"),
        CheckConstraint("(state IN ('answered', 'failed')) = (ended_at IS NOT NULL)", name="ended_when_done"),
        count("tries"), count("steps"), count("cost"),
        Index("one_chat_turn_waiting", "state", unique=True, sqlite_where=text("state = 'waiting'")),
        Index("one_chat_turn_working", "state", unique=True, sqlite_where=text("state = 'working'")),
    )  # fmt: skip

    id: Mapped[str] = mapped_column(primary_key=True)
    asked_at: Mapped[datetime] = mapped_column(UtcTime)
    text: Mapped[str]  # the owner's message as chat.message keeps it: masked, never a secret
    state: Mapped[str]
    started_at: Mapped[datetime | None] = mapped_column(UtcTime)
    ended_at: Mapped[datetime | None] = mapped_column(UtcTime)
    reply: Mapped[str | None]  # {"parts": [...], "sources": [...]}, as chat.render gives them
    why: Mapped[str | None]  # a word of ours for a turn that failed
    tries: Mapped[int] = mapped_column(default=0)  # times a fork was refused and the turn waited again
    steps: Mapped[int] = mapped_column(default=0)  # calls to Claude
    cost: Mapped[int] = mapped_column(default=0)  # millionths of a dollar


CHAT_STEPS = 40  # steps kept for one turn: her line while she works, and folded under "Worked for" after
CHAT_TAB = 100  # characters of a tab's name, as Sheets gives it


class ChatStepRow(Base):
    """One step of a chat turn as she works (Phase 9, task 4, part 2): the tool she started on her fork, and the file
    and tab it reads when it names them, so the owner sees what she is doing before her answer comes. A tool's name is
    ours; a tab's name is one the main Sprite read in the workbook, never text she wrote."""

    __tablename__ = "chat_steps"
    __table_args__ = (
        an_id("turn_id"),
        CheckConstraint(f"typeof(n) = 'integer' AND n BETWEEN 1 AND {CHAT_STEPS}", name="n_in_range"),
        name("tool"),
        CheckConstraint("file IS NULL OR file IN ('budget', 'planner', 'fleur')", name="file_known"),
        CheckConstraint(f"tab IS NULL OR (length(tab) BETWEEN 1 AND {CHAT_TAB} AND {no_nul('tab')})", name="tab_capped"),
        CheckConstraint("tab IS NULL OR file IS NOT NULL", name="tab_with_its_file"),
        a_time("at"),
    )  # fmt: skip

    turn_id: Mapped[str] = mapped_column(primary_key=True)
    n: Mapped[int] = mapped_column(primary_key=True)
    tool: Mapped[str]
    file: Mapped[str | None]
    tab: Mapped[str | None]
    at: Mapped[datetime] = mapped_column(UtcTime)


# Her edits to the sheets from the chat (Pim, Dec 29; domain/sheet_edit.py, services/sheet_edit.py). An edit card is
# made by plain code against the sheet as it was then, waits for the owner's yes on its fingerprint, and is written by
# the worker only after it, each edit saving first what it changes, so its undo can put it back
EDIT_STATES = ("waiting", "replaced", "declined", "approved", "refused", "applied", "stopped", "undone")
EDIT_BODY_MAX = 200_000  # a card of 300 cells, each a formula of 300 characters at most, with what it changes
EDIT_CELLS_MAX = 800  # cells written and rows taken out (sheet_edit.CELLS_MAX and ROWS_MAX for each edit)
EDIT_STEP_STATES = ("sent", "done", "undone", "kept")
EDIT_SAVED_MAX = 1_000_000  # what one edit changes as typed: 50 rows of 52 cells, each a formula, with room


class SheetEditRow(Base):
    """An edit card from the chat: its JSON (`Card.as_json`), its fingerprint, and how the owner's yes on it stands. Its
    cells' text is the sheet's and hers, kept for the owner to read and for the worker to check against the sheet
    again, never read as an instruction. One waits at a time; a yes lasts a day and works once."""

    __tablename__ = "sheet_edits"
    __table_args__ = (
        an_id("id"), a_time("made_at"), an_id("turn_id"),
        CheckConstraint(
            f"json_valid(body) AND json_type(body) = 'object' AND length(body) <= {EDIT_BODY_MAX}"
            f" AND {no_nul('body')}",
            name="body_capped",
        ),
        a_hash("fingerprint"),
        CheckConstraint(f"typeof(cells) = 'integer' AND cells BETWEEN 1 AND {EDIT_CELLS_MAX}", name="cells_counted"),
        one_of("state", *EDIT_STATES), name("outcome"),
        a_time("decided_at"), a_time("approved_at"), a_time("used_at"),
        CheckConstraint("(state = 'waiting') = (decided_at IS NULL)", name="decided_unless_waiting"),
        CheckConstraint("used_at IS NULL OR approved_at IS NOT NULL", name="used_once_approved"),
        Index("one_edit_waiting", "state", unique=True, sqlite_where=text("state = 'waiting'")),
        Index("edits_by_turn", "turn_id"),
    )  # fmt: skip

    id: Mapped[str] = mapped_column(primary_key=True)  # ed_..., as the card's own card_id
    made_at: Mapped[datetime] = mapped_column(UtcTime)
    turn_id: Mapped[str]  # the chat turn she made it in
    body: Mapped[str]
    fingerprint: Mapped[str]
    cells: Mapped[int]
    state: Mapped[str]
    outcome: Mapped[str | None]  # a word of ours for how the worker ended it
    decided_at: Mapped[datetime | None] = mapped_column(UtcTime)
    approved_at: Mapped[datetime | None] = mapped_column(UtcTime)
    used_at: Mapped[datetime | None] = mapped_column(UtcTime)


class EditStepRow(Base):
    """One edit of an approved card as the worker wrote it, saved before its first write: what it changes as typed
    then, and once read back, what it left (`saved`, JSON). It moves sent, done, then undone, or kept when its undo
    left it as the owner had made it since; `kept` counts the cells or rows an undo left."""

    __tablename__ = "edit_steps"
    __table_args__ = (
        an_id("edit_id"),
        CheckConstraint("typeof(position) = 'integer' AND position BETWEEN 1 AND 10", name="position_on_a_card"),
        one_of("state", *EDIT_STEP_STATES),
        CheckConstraint(
            f"json_valid(saved) AND json_type(saved) = 'object' AND length(saved) <= {EDIT_SAVED_MAX}"
            f" AND {no_nul('saved')}",
            name="saved_capped",
        ),
        count("kept"),
        a_time("sent_at"), a_time("done_at"), a_time("undone_at"),
    )  # fmt: skip

    edit_id: Mapped[str] = mapped_column(primary_key=True)
    position: Mapped[int] = mapped_column(primary_key=True)  # from 1, in the card's order; undone backwards
    state: Mapped[str]
    saved: Mapped[str]
    kept: Mapped[int]
    sent_at: Mapped[datetime] = mapped_column(UtcTime)
    done_at: Mapped[datetime | None] = mapped_column(UtcTime)
    undone_at: Mapped[datetime | None] = mapped_column(UtcTime)
