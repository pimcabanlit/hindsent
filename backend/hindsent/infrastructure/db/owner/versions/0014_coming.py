"""Her site's copy of what's coming (build plan, Phase 6, task 1): `coming_look`, her last look-ahead's day, time and
count, and `coming_costs`, the coming costs it found with no budget line: a planner entry's title capped as a title, its
days and plain code's suggested amount in centavos. The rules are copied here as they were on Dec 27, so a later change
to tables.py can't change this step.

It follows the budget page's 0013."""

import sqlalchemy as sa
from alembic import op

revision = "0014"
down_revision = "0013"

SHORT = 80
TIME = "[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9] [0-9][0-9]:[0-9][0-9]:[0-9][0-9].[0-9][0-9][0-9][0-9][0-9][0-9]"
DAY = "[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]"
COMING_KEPT = 50
BASES = ("past", "typed", "none")


def no_nul(column):
    return f"instr({column}, char(0)) = 0"


def an_id(column):
    return sa.CheckConstraint(
        f"length({column}) BETWEEN 1 AND {SHORT} AND {column} NOT GLOB '*[^A-Za-z0-9_.:!#-]*' AND {no_nul(column)}",
        name=f"{column}_is_an_id",
    )


def a_time(column):
    return sa.CheckConstraint(f"{column} GLOB '{TIME}' AND {no_nul(column)}", name=f"{column}_a_time")


def a_day(column):
    return sa.CheckConstraint(f"{column} GLOB '{DAY}' AND {no_nul(column)}", name=f"{column}_a_day")


def upgrade() -> None:
    op.create_table(
        "coming_look",
        sa.Column("day", sa.Date(), nullable=False), sa.Column("job_id", sa.String(), nullable=True),
        sa.Column("read_at", sa.DateTime(), nullable=False), sa.Column("coming", sa.Integer(), nullable=False),
        sa.Column("kept", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("day"),
        a_day("day"), an_id("job_id"), a_time("read_at"),
        sa.CheckConstraint("typeof(coming) = 'integer' AND coming >= 0", name="coming_a_count"),
        sa.CheckConstraint(f"typeof(kept) = 'integer' AND kept BETWEEN 0 AND {COMING_KEPT}", name="kept_capped"),
        sa.CheckConstraint("kept <= coming", name="kept_of_coming"),
    )  # fmt: skip
    op.create_table(
        "coming_costs",
        sa.Column("position", sa.Integer(), nullable=False), sa.Column("title", sa.String(), nullable=False),
        sa.Column("first", sa.Date(), nullable=False), sa.Column("last", sa.Date(), nullable=False),
        sa.Column("centavos", sa.Integer(), nullable=True), sa.Column("basis", sa.String(), nullable=False),
        sa.PrimaryKeyConstraint("position"),
        sa.CheckConstraint(f"typeof(position) = 'integer' AND position BETWEEN 1 AND {COMING_KEPT}",
                           name="position_kept"),
        sa.CheckConstraint(f"length(title) <= {SHORT} AND {no_nul('title')}", name="title_capped"),
        sa.CheckConstraint("length(title) >= 1", name="title_named"),
        a_day("first"), a_day("last"), sa.CheckConstraint("last >= first", name="last_not_before_first"),
        sa.CheckConstraint("centavos IS NULL OR typeof(centavos) = 'integer'", name="centavos_whole"),
        sa.CheckConstraint(f"basis IN ({', '.join(repr(b) for b in BASES)})", name="basis_known"),
        sa.CheckConstraint("(basis = 'none') = (centavos IS NULL)", name="an_amount_unless_none"),
    )  # fmt: skip


def downgrade() -> None:
    op.drop_table("coming_costs")
    op.drop_table("coming_look")
