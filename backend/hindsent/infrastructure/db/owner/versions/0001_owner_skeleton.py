"""The skeleton (build plan, Phase 2, task 6): goals, expenses, planner events, check-ins, her follow-ups, notes and the
diary. The rules are copied here as they were on Dec 27, so a later change to tables.py can't change this step."""

import sqlalchemy as sa
from alembic import op

revision = "0001"
down_revision = None

SHORT, LONG, NAME = 80, 200, 40


def no_nul(column):
    return f"instr({column}, char(0)) = 0"


def name(column):
    return sa.CheckConstraint(
        f"length({column}) BETWEEN 1 AND {NAME} AND {column} NOT GLOB '*[^a-z_]*' AND {no_nul(column)}",
        name=f"{column}_is_a_name",
    )


def an_id(column):
    return sa.CheckConstraint(
        f"length({column}) BETWEEN 1 AND {SHORT} AND {column} NOT GLOB '*[^A-Za-z0-9_.:!#-]*' AND {no_nul(column)}",
        name=f"{column}_is_an_id",
    )


def capped(column, most):
    return sa.CheckConstraint(f"length({column}) <= {most} AND {no_nul(column)}", name=f"{column}_capped")


def one_of(column, *values):
    return sa.CheckConstraint(f"{column} IN ({', '.join(repr(v) for v in values)})", name=f"{column}_known")


def whole(column):
    return sa.CheckConstraint(f"{column} IS NULL OR typeof({column}) = 'integer'", name=f"{column}_whole")


def currency(column):
    return sa.CheckConstraint(
        f"length({column}) = 3 AND {column} NOT GLOB '*[^A-Z]*' AND {no_nul(column)}",
        name=f"{column}_is_a_currency",
    )


TIME = "[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9] [0-9][0-9]:[0-9][0-9]:[0-9][0-9].[0-9][0-9][0-9][0-9][0-9][0-9]"
DAY = "[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]"


def a_time(column):
    return sa.CheckConstraint(f"{column} GLOB '{TIME}' AND {no_nul(column)}", name=f"{column}_a_time")


def a_day(column):
    return sa.CheckConstraint(f"{column} GLOB '{DAY}' AND {no_nul(column)}", name=f"{column}_a_day")


def count(column):
    return sa.CheckConstraint(f"typeof({column}) = 'integer' AND {column} >= 0", name=f"{column}_a_count")


def text(column, nullable=False):
    return sa.Column(column, sa.String(), nullable=nullable)


def time(column, nullable=False):
    return sa.Column(column, sa.DateTime(), nullable=nullable)


def upgrade() -> None:
    op.create_table(
        "goals",
        text("id"), text("title"), sa.Column("target", sa.Integer(), nullable=False), text("currency"),
        sa.Column("due", sa.Date(), nullable=True), text("line", True), text("state"), time("added_at"),
        sa.PrimaryKeyConstraint("id"),
        an_id("id"), capped("title", SHORT), whole("target"), currency("currency"), capped("line", SHORT),
        one_of("state", "active", "reached", "dropped"),
        a_day("due"), a_time("added_at"),
    )  # fmt: skip
    op.create_table(
        "expenses",
        text("id"), sa.Column("paid_on", sa.Date(), nullable=False), sa.Column("amount", sa.Integer(), nullable=False),
        text("currency"), sa.Column("pesos", sa.Integer(), nullable=True), text("shop"), text("line", True),
        text("source"), text("source_id"), text("logged_by"), time("logged_at"), text("state"),
        sa.PrimaryKeyConstraint("id"),
        an_id("id"), whole("amount"), currency("currency"), whole("pesos"), capped("shop", SHORT),
        capped("line", SHORT), one_of("source", "receipt", "answer", "sheet"), capped("source_id", SHORT), name("logged_by"),
        one_of("state", "logged", "undone"),
        sa.UniqueConstraint("source", "source_id", name="each_source_once"),
        a_day("paid_on"), a_time("logged_at"),
    )  # fmt: skip
    op.create_index("expenses_by_day", "expenses", ["paid_on", "id"])
    op.create_table(
        "planner_events",
        text("id"), text("place"), text("title"), sa.Column("starts_on", sa.Date(), nullable=False),
        sa.Column("ends_on", sa.Date(), nullable=True), sa.Column("cost", sa.Integer(), nullable=True),
        text("currency"), text("line", True), text("state"), time("first_seen_at"), time("last_seen_at"),
        sa.PrimaryKeyConstraint("id"),
        an_id("id"), capped("title", SHORT), capped("place", SHORT), whole("cost"), currency("currency"),
        capped("line", SHORT), one_of("state", "planned", "crossed_out", "gone"),
        sa.UniqueConstraint("place", name="one_event_a_place"),
        a_day("starts_on"), a_day("ends_on"), a_time("first_seen_at"), a_time("last_seen_at"),
    )  # fmt: skip
    op.create_index("events_by_day", "planner_events", ["starts_on", "id"])
    op.create_table(
        "checkins",
        text("id"), text("kind"), text("about"), text("about_id", True), time("ask_at"), text("state"),
        time("answered_at", True), text("became", True), text("became_id", True),
        sa.PrimaryKeyConstraint("id"),
        an_id("id"), name("kind"), name("about"), an_id("about_id"),
        one_of("state", "waiting", "answered", "dropped"), one_of("became", "expense", "note", "nothing"),
        an_id("became_id"),
        a_time("ask_at"), a_time("answered_at"),
    )  # fmt: skip
    op.create_index("checkins_waiting", "checkins", ["state", "ask_at"])
    op.create_table(
        "schedule",
        text("id"), text("kind"), text("about"), text("about_id", True), time("due_at"), time("booked_at"),
        text("state"), time("done_at", True),
        sa.PrimaryKeyConstraint("id"),
        an_id("id"), name("kind"), name("about"), an_id("about_id"), one_of("state", "booked", "done", "cancelled"),
        a_time("due_at"), a_time("booked_at"), a_time("done_at"),
    )  # fmt: skip
    op.create_index("schedule_due", "schedule", ["state", "due_at"])
    op.create_table(
        "notes",
        text("id"), text("namespace"), text("kind"), text("subject"), text("value"), text("source"),
        text("source_id"), time("made_at"), time("used_at", True), text("state"),
        sa.PrimaryKeyConstraint("id"),
        an_id("id"), one_of("namespace", "owner", "fleur"), name("kind"), capped("subject", SHORT),
        capped("value", LONG),
        one_of("source", "answer", "correction", "outcome", "planner"), capped("source_id", SHORT),
        one_of("state", "kept", "merged", "clashing", "forgotten"),
        a_time("made_at"), a_time("used_at"),
    )  # fmt: skip
    op.create_index("notes_by_kind", "notes", ["namespace", "kind", "state"])
    op.create_table(
        "diary",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True), time("at"), text("event"),
        text("started_by"), text("job_id", True), sa.Column("counts", sa.Text(), nullable=False),
        sa.Column("ids", sa.Text(), nullable=False), sa.Column("tokens_in", sa.Integer(), nullable=False),
        sa.Column("tokens_out", sa.Integer(), nullable=False), sa.Column("cost", sa.Integer(), nullable=False),
        text("outcome"),
        name("event"), name("started_by"), name("outcome"), an_id("job_id"),
        sa.CheckConstraint(
            "json_valid(counts) AND json_type(counts) = 'object' AND length(counts) <= 4000"
            " AND counts NOT GLOB '*[^a-z0-9_\":,{}]*' AND counts NOT GLOB '*:[^0-9]*' AND counts NOT GLOB '*[^0-9:][0-9]*'"
            " AND counts NOT GLOB '*[^\"]:*' AND counts NOT GLOB '*\"\"*' AND instr(counts, char(0)) = 0",
            name="counts_are_names_and_numbers",
        ),
        sa.CheckConstraint(
            "json_valid(ids) AND json_type(ids) = 'array' AND length(ids) <= 8500"
            " AND ids NOT GLOB '*[^]A-Za-z0-9_.:!#\",[-]*' AND instr(ids, char(0)) = 0",
            name="ids_are_ids",
        ),
        count("tokens_in"), count("tokens_out"), count("cost"),
        a_time("at"),
    )  # fmt: skip
    op.create_index("diary_by_time", "diary", ["at"])


def downgrade() -> None:
    for table in ("diary", "notes", "schedule", "checkins", "planner_events", "expenses", "goals"):
        op.drop_table(table)
