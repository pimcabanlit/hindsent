"""Her limits and the pause (build plan, Phase 8, task 4): `pauses`, each turn of the owner's switch, which her daily
run reads before it does anything, since her site can't reach Fly to pause the automation; and three more words for
the 8 AM note's line on what stopped her: "paused", "spend_hour" (her hourly limit on Claude) and "calls" (her daily
limit on calls to Gmail and Sheets). SQLite can't change a rule in place, so `briefs` is made again with the new rule
and its rows copied over, as in 0017. The rules are copied here as they were on Dec 28, so a later change to
tables.py can't change this step.

It follows approvals' 0018."""

import sqlalchemy as sa
from alembic import op

revision = "0019"
down_revision = "0018"

SHORT = 80
NAME = 40
TIME = "[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9] [0-9][0-9]:[0-9][0-9]:[0-9][0-9].[0-9][0-9][0-9][0-9][0-9][0-9]"
DAY = "[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]"
BEFORE = ("mail", "sheets", "planner", "thinking", "spend", "log", "other", "no_start", "no_run", "memory")
TROUBLE = (*BEFORE, "paused", "spend_hour", "calls")
COLUMNS = (
    "day, made_at, job_id, outcome, trouble, logged, logged_pesos, not_logged, looked_ahead, coming, asks, nudge_days,"
    " items, state, sent_at, pushed, push_failed"
)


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


def whole(column):
    return sa.CheckConstraint(f"{column} IS NULL OR typeof({column}) = 'integer'", name=f"{column}_whole")


def a_time(column):
    return sa.CheckConstraint(f"{column} GLOB '{TIME}' AND {no_nul(column)}", name=f"{column}_a_time")


def a_day(column):
    return sa.CheckConstraint(f"{column} GLOB '{DAY}' AND {no_nul(column)}", name=f"{column}_a_day")


def column(column, kind, nullable=False):
    return sa.Column(column, kind, nullable=nullable)


def _briefs(table: str, trouble: tuple[str, ...]) -> None:
    op.create_table(
        table,
        column("day", sa.Date()), column("made_at", sa.DateTime()), column("job_id", sa.String(), True),
        column("outcome", sa.String()), column("trouble", sa.String(), True), column("logged", sa.Integer()),
        column("logged_pesos", sa.Integer()), column("not_logged", sa.Integer()),
        column("looked_ahead", sa.Integer()), column("coming", sa.Integer()), column("asks", sa.Integer()),
        column("nudge_days", sa.Integer(), True), column("items", sa.Text()), column("state", sa.String()),
        column("sent_at", sa.DateTime(), True), column("pushed", sa.Integer()), column("push_failed", sa.Integer()),
        sa.PrimaryKeyConstraint("day"),
        a_day("day"), an_id("job_id"), name("outcome"), one_of("trouble", *trouble),
        count("logged"), whole("logged_pesos"), count("not_logged"), count("coming"), count("asks"),
        sa.CheckConstraint("nudge_days IS NULL OR (typeof(nudge_days) = 'integer' AND nudge_days >= 0)",
                           name="nudge_days_a_count"),
        sa.CheckConstraint("typeof(looked_ahead) = 'integer' AND looked_ahead IN (0, 1)", name="looked_ahead_a_flag"),
        sa.CheckConstraint(
            "json_valid(items) AND json_type(items) = 'object' AND length(items) <= 4000 AND instr(items, char(0)) = 0",
            name="items_capped",
        ),
        one_of("state", "made", "sending", "sent"),
        count("pushed"), count("push_failed"),
        a_time("made_at"), a_time("sent_at"),
    )  # fmt: skip


def _remake(trouble: tuple[str, ...], copied: str) -> None:
    # the old table is moved aside first, so the new one is made by its own name, as tables.py would make it
    op.rename_table("briefs", "briefs_before")
    _briefs("briefs", trouble)
    op.execute(f"INSERT INTO briefs ({COLUMNS}) SELECT {copied} FROM briefs_before")
    op.drop_table("briefs_before")


def upgrade() -> None:
    _remake(TROUBLE, COLUMNS)
    op.create_table(
        "pauses",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False), column("at", sa.DateTime()),
        column("paused", sa.Integer()), column("by", sa.String()),
        sa.PrimaryKeyConstraint("id"),
        sa.CheckConstraint("typeof(paused) = 'integer' AND paused IN (0, 1)", name="paused_a_flag"),
        one_of("by", "site", "command"),
        a_time("at"),
    )  # fmt: skip


def downgrade() -> None:
    op.drop_table("pauses")
    # a morning stopped by a limit or the pause goes back to the nearest line there was: the day's spend for the
    # hour's, and the general line for part of the work for the other two
    _remake(
        BEFORE,
        COLUMNS.replace(
            " trouble,",
            " CASE trouble WHEN 'spend_hour' THEN 'spend' WHEN 'paused' THEN 'other' WHEN 'calls' THEN 'other'"
            " ELSE trouble END,",
        ),
    )
