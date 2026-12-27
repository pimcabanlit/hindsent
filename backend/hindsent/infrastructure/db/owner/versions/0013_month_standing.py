"""Her site's copy of the month (build plan, Phase 6, task 1): `month_standing`, each month's standing as the last run
counted it from the sheet, and `budget_lines`, its lines. Amounts in centavos and the plan's line names, no other text.
The rules are copied here as they were on Dec 27, so a later change to tables.py can't change this step.

It follows the memory page's 0012."""

import sqlalchemy as sa
from alembic import op

revision = "0013"
down_revision = "0012"

SHORT = 80
TIME = "[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9] [0-9][0-9]:[0-9][0-9]:[0-9][0-9].[0-9][0-9][0-9][0-9][0-9][0-9]"
DAY = "[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]"
VERDICTS = ("in_budget", "over", "unsure")
LINES_KEPT = 100


def no_nul(column):
    return f"instr({column}, char(0)) = 0"


def an_id(column):
    return sa.CheckConstraint(
        f"length({column}) BETWEEN 1 AND {SHORT} AND {column} NOT GLOB '*[^A-Za-z0-9_.:!#-]*' AND {no_nul(column)}",
        name=f"{column}_is_an_id",
    )


def one_of(column, *values):
    return sa.CheckConstraint(f"{column} IN ({', '.join(repr(v) for v in values)})", name=f"{column}_known")


def a_time(column):
    return sa.CheckConstraint(f"{column} GLOB '{TIME}' AND {no_nul(column)}", name=f"{column}_a_time")


def a_day(column):
    return sa.CheckConstraint(f"{column} GLOB '{DAY}' AND {no_nul(column)}", name=f"{column}_a_day")


def whole(column):
    return sa.CheckConstraint(f"{column} IS NULL OR typeof({column}) = 'integer'", name=f"{column}_whole")


def upgrade() -> None:
    op.create_table(
        "month_standing",
        sa.Column("month", sa.Date(), nullable=False), sa.Column("job_id", sa.String(), nullable=True),
        sa.Column("counted_at", sa.DateTime(), nullable=False), sa.Column("verdict", sa.String(), nullable=False),
        sa.Column("pay", sa.Integer(), nullable=True), sa.Column("no_line", sa.Integer(), nullable=False),
        sa.Column("problems", sa.Integer(), nullable=False), sa.Column("lines", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("month"),
        a_day("month"), sa.CheckConstraint("month GLOB '*-01'", name="month_its_first_day"), an_id("job_id"),
        a_time("counted_at"), one_of("verdict", *VERDICTS), whole("pay"), whole("no_line"),
        sa.CheckConstraint("no_line IS NOT NULL", name="no_line_counted"),
        sa.CheckConstraint("typeof(problems) = 'integer' AND problems >= 0", name="problems_a_count"),
        sa.CheckConstraint(f"typeof(lines) = 'integer' AND lines BETWEEN 0 AND {LINES_KEPT}", name="lines_kept"),
        sa.CheckConstraint("verdict != 'unsure' OR lines = 0", name="unsure_keeps_no_lines"),
        sa.CheckConstraint("(verdict = 'unsure') = (problems > 0)", name="unsure_when_a_cell_was_unread"),
    )  # fmt: skip
    op.create_table(
        "budget_lines",
        sa.Column("month", sa.Date(), nullable=False), sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("line", sa.String(), nullable=False), sa.Column("budget", sa.Integer(), nullable=False),
        sa.Column("spent", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("month", "position"),
        a_day("month"),
        sa.CheckConstraint(f"typeof(position) = 'integer' AND position BETWEEN 1 AND {LINES_KEPT}",
                           name="position_kept"),
        sa.CheckConstraint(f"length(line) <= {SHORT} AND {no_nul('line')}", name="line_capped"),
        sa.CheckConstraint("length(line) >= 1", name="line_named"),
        whole("budget"), whole("spent"),
        sa.CheckConstraint("budget IS NOT NULL AND spent IS NOT NULL", name="counted"),
        sa.UniqueConstraint("month", "line", name="each_line_once_a_month"),
    )  # fmt: skip


def downgrade() -> None:
    op.drop_table("budget_lines")
    op.drop_table("month_standing")
