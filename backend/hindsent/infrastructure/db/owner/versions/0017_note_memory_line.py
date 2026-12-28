"""The 8 AM note's own line for her dream (build plan, Phase 4, task 5): `briefs.trouble` may also be "memory", for a
morning when only her dream, the last step, couldn't finish. Until now that morning said her reading didn't finish,
which wasn't true (Dec 28). SQLite can't change a rule in place, so the table is made again with the new rule and its
rows copied over. The rules are copied here as they were on Dec 28, so a later change to tables.py can't change this
step.

It follows her weekly self-review's 0016."""

import sqlalchemy as sa
from alembic import op

revision = "0017"
down_revision = "0016"

SHORT = 80
NAME = 40
TIME = "[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9] [0-9][0-9]:[0-9][0-9]:[0-9][0-9].[0-9][0-9][0-9][0-9][0-9][0-9]"
DAY = "[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]"
BEFORE = ("mail", "sheets", "planner", "thinking", "spend", "log", "other", "no_start", "no_run")
TROUBLE = (*BEFORE, "memory")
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


def downgrade() -> None:
    # a morning that said "memory" goes back to the general line for part of the work
    _remake(
        BEFORE, COLUMNS.replace(" trouble,", " CASE trouble WHEN 'memory' THEN 'other' ELSE trouble END,")
    )
