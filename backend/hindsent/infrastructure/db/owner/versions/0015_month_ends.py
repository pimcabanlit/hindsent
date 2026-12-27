"""How each month ended (build plan, Phase 7, task 5): `suggestions`, her look-ahead's last judgement of each planner
entry she said costs money; `month_ends` and `month_end_lines`, a month settled once some days into the next, with each
line's planned and spent amounts in centavos; and `month_end_links`, the decisions that led to it, by ID. Line names
and a planner entry's title capped as a title, no other text. The rules are copied here as they were on Dec 28, so a
later change to tables.py can't change this step.

It follows what's coming's 0014."""

import sqlalchemy as sa
from alembic import op

revision = "0015"
down_revision = "0014"

SHORT = 80
TIME = "[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9] [0-9][0-9]:[0-9][0-9]:[0-9][0-9].[0-9][0-9][0-9][0-9][0-9][0-9]"
DAY = "[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]"
VERDICTS = ("in_budget", "over", "unsure")
LINES_KEPT = 100
JUDGED = ("line", "past", "typed", "none")
LINKS = ("logged", "corrected", "suggested")


def no_nul(column):
    return f"instr({column}, char(0)) = 0"


def an_id(column):
    return sa.CheckConstraint(
        f"length({column}) BETWEEN 1 AND {SHORT} AND {column} NOT GLOB '*[^A-Za-z0-9_.:!#-]*' AND {no_nul(column)}",
        name=f"{column}_is_an_id",
    )


def capped(column, most):
    return sa.CheckConstraint(f"length({column}) <= {most} AND {no_nul(column)}", name=f"{column}_capped")


def one_of(column, *values):
    return sa.CheckConstraint(f"{column} IN ({', '.join(repr(v) for v in values)})", name=f"{column}_known")


def a_time(column):
    return sa.CheckConstraint(f"{column} GLOB '{TIME}' AND {no_nul(column)}", name=f"{column}_a_time")


def a_day(column):
    return sa.CheckConstraint(f"{column} GLOB '{DAY}' AND {no_nul(column)}", name=f"{column}_a_day")


def whole(column):
    return sa.CheckConstraint(f"{column} IS NULL OR typeof({column}) = 'integer'", name=f"{column}_whole")


def count(column):
    return sa.CheckConstraint(f"typeof({column}) = 'integer' AND {column} >= 0", name=f"{column}_a_count")


def upgrade() -> None:
    op.create_table(
        "suggestions",
        sa.Column("key", sa.String(), nullable=False), sa.Column("title", sa.String(), nullable=False),
        sa.Column("first", sa.Date(), nullable=False), sa.Column("last", sa.Date(), nullable=False),
        sa.Column("line", sa.String(), nullable=True), sa.Column("centavos", sa.Integer(), nullable=True),
        sa.Column("basis", sa.String(), nullable=False), sa.Column("sources", sa.Integer(), nullable=False),
        sa.Column("state", sa.String(), nullable=False), sa.Column("first_job", sa.String(), nullable=True),
        sa.Column("job_id", sa.String(), nullable=True), sa.Column("first_at", sa.DateTime(), nullable=False),
        sa.Column("last_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("key"),
        an_id("key"), capped("title", SHORT), sa.CheckConstraint("length(title) >= 1", name="title_named"),
        a_day("first"), a_day("last"), sa.CheckConstraint("last >= first", name="last_not_before_first"),
        capped("line", SHORT), sa.CheckConstraint("line IS NULL OR length(line) >= 1", name="line_named"),
        whole("centavos"), one_of("basis", *JUDGED), count("sources"), one_of("state", "standing", "gone"),
        sa.CheckConstraint("(basis = 'line') = (line IS NOT NULL)", name="a_line_when_one_covers_it"),
        sa.CheckConstraint("(basis IN ('line', 'none')) = (centavos IS NULL)", name="an_amount_when_suggested"),
        an_id("first_job"), an_id("job_id"), a_time("first_at"), a_time("last_at"),
        sa.CheckConstraint("first_at <= last_at", name="first_judged_first"),
    )  # fmt: skip
    op.create_index("suggestions_by_day", "suggestions", ["first"])
    op.create_table(
        "month_ends",
        sa.Column("month", sa.Date(), nullable=False), sa.Column("verdict", sa.String(), nullable=False),
        sa.Column("pay", sa.Integer(), nullable=True), sa.Column("no_line", sa.Integer(), nullable=False),
        sa.Column("rows", sa.Integer(), nullable=False), sa.Column("typed", sa.Integer(), nullable=False),
        sa.Column("late", sa.Integer(), nullable=False), sa.Column("lines", sa.Integer(), nullable=False),
        sa.Column("counted_job", sa.String(), nullable=True), sa.Column("counted_at", sa.DateTime(), nullable=False),
        sa.Column("job_id", sa.String(), nullable=True), sa.Column("settled_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("month"),
        a_day("month"), sa.CheckConstraint("month GLOB '*-01'", name="month_its_first_day"),
        one_of("verdict", *VERDICTS), whole("pay"), whole("no_line"),
        sa.CheckConstraint("no_line IS NOT NULL", name="no_line_counted"),
        count("rows"), count("typed"), count("late"),
        sa.CheckConstraint(f"typeof(lines) = 'integer' AND lines BETWEEN 0 AND {LINES_KEPT}", name="lines_kept"),
        sa.CheckConstraint("verdict != 'unsure' OR lines = 0", name="unsure_keeps_no_lines"),
        sa.CheckConstraint("typed <= rows AND late <= rows", name="of_the_rows"),
        an_id("counted_job"), a_time("counted_at"), an_id("job_id"), a_time("settled_at"),
        sa.CheckConstraint("counted_at <= settled_at", name="counted_before_settled"),
    )  # fmt: skip
    op.create_table(
        "month_end_lines",
        sa.Column("month", sa.Date(), nullable=False), sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("line", sa.String(), nullable=False), sa.Column("planned", sa.Integer(), nullable=False),
        sa.Column("spent", sa.Integer(), nullable=False), sa.Column("rows", sa.Integer(), nullable=False),
        sa.Column("typed", sa.Integer(), nullable=False), sa.Column("late", sa.Integer(), nullable=False),
        sa.Column("note_id", sa.String(), nullable=True),
        sa.PrimaryKeyConstraint("month", "position"),
        a_day("month"),
        sa.CheckConstraint(f"typeof(position) = 'integer' AND position BETWEEN 1 AND {LINES_KEPT}",
                           name="position_kept"),
        capped("line", SHORT), sa.CheckConstraint("length(line) >= 1", name="line_named"),
        whole("planned"), whole("spent"),
        sa.CheckConstraint("planned IS NOT NULL AND spent IS NOT NULL", name="counted"),
        count("rows"), count("typed"), count("late"),
        sa.CheckConstraint("typed <= rows AND late <= rows", name="of_the_rows"), an_id("note_id"),
        sa.UniqueConstraint("month", "line", name="each_line_once_a_month"),
    )  # fmt: skip
    op.create_table(
        "month_end_links",
        sa.Column("month", sa.Date(), nullable=False), sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(), nullable=False), sa.Column("ref", sa.String(), nullable=False),
        sa.PrimaryKeyConstraint("month", "position", "kind", "ref"),
        a_day("month"),
        sa.CheckConstraint(f"typeof(position) = 'integer' AND position BETWEEN 0 AND {LINES_KEPT}",
                           name="position_kept"),
        one_of("kind", *LINKS), an_id("ref"),
    )  # fmt: skip
    op.create_index("month_end_links_by_ref", "month_end_links", ["ref"])


def downgrade() -> None:
    op.drop_index("month_end_links_by_ref", "month_end_links")
    op.drop_table("month_end_links")
    op.drop_table("month_end_lines")
    op.drop_table("month_ends")
    op.drop_index("suggestions_by_day", "suggestions")
    op.drop_table("suggestions")
