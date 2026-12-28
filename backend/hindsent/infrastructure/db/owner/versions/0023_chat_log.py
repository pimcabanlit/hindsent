"""Her log from the chat (Phase 9, task 4, part 4): two more kinds of the worker's jobs, `chat_log`, which logs what the
owner told her in a turn of the chat, about that turn, and `undo_log`, which undoes that write, about the write.
SQLite can't change a rule in place, so `jobs` is made again with the new rules and its rows copied over, as in 0019.
The rules are copied here as they were on Dec 28, so a later change to tables.py can't change this step.

It follows the chat's steps, 0022."""

import sqlalchemy as sa
from alembic import op

revision = "0023"
down_revision = "0022"

SHORT = 80
NAME = 40
TIME = "[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9] [0-9][0-9]:[0-9][0-9]:[0-9][0-9].[0-9][0-9][0-9][0-9][0-9][0-9]"
DAY = "[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]"
BEFORE = ("apply", "finish", "undo_change", "undo_day")
KINDS = (*BEFORE, "chat_log", "undo_log")
STATES = ("waiting", "running", "done", "refused", "stopped")
COLUMNS = "id, kind, about, asked_at, started_at, ended_at, state, outcome, total, done, kept"


def no_nul(column):
    return f"instr({column}, char(0)) = 0"


def an_id(column):
    return sa.CheckConstraint(
        f"length({column}) BETWEEN 1 AND {SHORT} AND {column} NOT GLOB '*[^A-Za-z0-9_.:!#-]*' AND {no_nul(column)}",
        name=f"{column}_is_an_id",
    )


def name(column):
    return sa.CheckConstraint(
        f"length({column}) BETWEEN 1 AND {NAME} AND {column} NOT GLOB '*[^a-z_]*' AND {no_nul(column)}",
        name=f"{column}_is_a_name",
    )


def one_of(column, *values):
    return sa.CheckConstraint(f"{column} IN ({', '.join(repr(v) for v in values)})", name=f"{column}_known")


def count(column):
    return sa.CheckConstraint(f"typeof({column}) = 'integer' AND {column} >= 0", name=f"{column}_a_count")


def a_time(column):
    return sa.CheckConstraint(f"{column} GLOB '{TIME}' AND {no_nul(column)}", name=f"{column}_a_time")


def column(name_, kind, nullable=False):
    return sa.Column(name_, kind, nullable=nullable)


def _jobs(kinds: tuple[str, ...], logs: bool) -> None:
    op.create_table(
        "jobs",
        column("id", sa.String()), column("kind", sa.String()), column("about", sa.String()),
        column("asked_at", sa.DateTime()), column("started_at", sa.DateTime(), True),
        column("ended_at", sa.DateTime(), True), column("state", sa.String()), column("outcome", sa.String(), True),
        column("total", sa.Integer()), column("done", sa.Integer()), column("kept", sa.Integer()),
        sa.PrimaryKeyConstraint("id"),
        an_id("id"), one_of("kind", *kinds), an_id("about"),
        sa.CheckConstraint(f"kind != 'undo_day' OR about GLOB '{DAY}'", name="a_day_for_a_day"),
        *([sa.CheckConstraint("kind != 'chat_log' OR about GLOB 'ct_*'", name="a_turn_for_a_chat_log"),
           sa.CheckConstraint("kind != 'undo_log' OR about GLOB 'w_*'", name="a_write_for_an_undo")] if logs else []),
        a_time("asked_at"), a_time("started_at"), a_time("ended_at"),
        one_of("state", *STATES), name("outcome"),
        sa.CheckConstraint("(state IN ('waiting', 'running')) = (ended_at IS NULL)", name="ended_when_over"),
        sa.CheckConstraint("state = 'waiting' OR started_at IS NOT NULL", name="started_unless_waiting"),
        count("total"), count("done"), count("kept"),
    )  # fmt: skip
    op.create_index("jobs_by_state", "jobs", ["state", "asked_at"])


def _remake(kinds: tuple[str, ...], logs: bool, where: str = "") -> None:
    # the old table is moved aside first, so the new one is made by its own name, as tables.py would make it
    op.drop_index("jobs_by_state", "jobs")
    op.rename_table("jobs", "jobs_before")
    _jobs(kinds, logs)
    op.execute(f"INSERT INTO jobs ({COLUMNS}) SELECT {COLUMNS} FROM jobs_before{where}")
    op.drop_table("jobs_before")


def upgrade() -> None:
    _remake(KINDS, True)


def downgrade() -> None:
    # a job of the chat's log is left behind: its rows stay in her tab, undone by their day on her changes page
    _remake(BEFORE, False, " WHERE kind NOT IN ('chat_log', 'undo_log')")
