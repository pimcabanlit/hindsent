"""The owner's corrections (build plan, Phase 5, task 2): `corrections`, each change the owner made that she learns
from, and `plan_seen`, the plan's lines and monthly amounts as the last run read them. The rules are copied here as
they were on Dec 27, so a later change to tables.py can't change this step.

It follows dreaming's 0010, which merged first."""

import sqlalchemy as sa
from alembic import op

revision = "0011"
down_revision = "0010"

SHORT = 80
TIME = "[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9] [0-9][0-9]:[0-9][0-9]:[0-9][0-9].[0-9][0-9][0-9][0-9][0-9][0-9]"
CORRECTED = ("line", "amount", "line_and_amount", "monthly", "added", "removed")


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


def upgrade() -> None:
    op.create_table(
        "corrections",
        sa.Column("id", sa.String(), nullable=False), sa.Column("about", sa.String(), nullable=False),
        sa.Column("expense_id", sa.String(), nullable=True), sa.Column("row_hash", sa.String(), nullable=True),
        sa.Column("subject", sa.String(), nullable=False), sa.Column("what", sa.String(), nullable=False),
        sa.Column("checkin_id", sa.String(), nullable=True), sa.Column("job_id", sa.String(), nullable=True),
        sa.Column("seen_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        an_id("id"), one_of("about", "expense", "plan_line"), an_id("expense_id"),
        sa.CheckConstraint(
            "row_hash IS NULL OR (typeof(row_hash) = 'text' AND length(row_hash) = 64"
            " AND row_hash NOT GLOB '*[^0-9a-f]*' AND instr(row_hash, char(0)) = 0)",
            name="row_hash_a_hash",
        ),
        sa.CheckConstraint("(about = 'expense') = (expense_id IS NOT NULL AND row_hash IS NOT NULL)",
                           name="a_row_names_its_expense"),
        capped("subject", SHORT), sa.CheckConstraint("length(subject) >= 1", name="subject_named"),
        one_of("what", *CORRECTED), an_id("checkin_id"), an_id("job_id"), a_time("seen_at"),
        sa.UniqueConstraint("expense_id", "row_hash", name="each_change_once"),
    )  # fmt: skip
    op.create_table(
        "plan_seen",
        sa.Column("line", sa.String(), nullable=False), sa.Column("basis", sa.String(), nullable=False),
        sa.Column("centavos", sa.Integer(), nullable=False), sa.Column("seen_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("line"),
        capped("line", SHORT), sa.CheckConstraint("length(line) >= 1", name="line_named"), an_id("basis"),
        sa.CheckConstraint("typeof(centavos) = 'integer'", name="centavos_whole"), a_time("seen_at"),
    )  # fmt: skip


def downgrade() -> None:
    op.drop_table("plan_seen")
    op.drop_table("corrections")
