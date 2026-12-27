"""Reaching out first (build plan, Phase 4, task 3): `sheet_copies`, a hash of what each of the owner's spreadsheets
held when she last read it, for the quiet-days count. The rules are copied here as they were on Dec 27, so a later
change to tables.py can't change this step.

It follows 0002 so that it stands alone. The daily run's 0003 is written at the same time; whichever merges second
points its `down_revision` at the other."""

import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"

TIME = "[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9] [0-9][0-9]:[0-9][0-9]:[0-9][0-9].[0-9][0-9][0-9][0-9][0-9][0-9]"


def a_time(column):
    return sa.CheckConstraint(
        f"{column} GLOB '{TIME}' AND instr({column}, char(0)) = 0", name=f"{column}_a_time"
    )


def time(column, nullable=False):
    return sa.Column(column, sa.DateTime(), nullable=nullable)


def upgrade() -> None:
    op.create_table(
        "sheet_copies",
        sa.Column("sheet", sa.String(), nullable=False), sa.Column("hash", sa.String(), nullable=False),
        sa.Column("tabs", sa.Integer(), nullable=False),
        time("first_read_at"), time("read_at"), time("changed_at", True),
        sa.PrimaryKeyConstraint("sheet"),
        sa.CheckConstraint("sheet IN ('budget', 'planner')", name="sheet_known"),
        sa.CheckConstraint(
            "typeof(hash) = 'text' AND length(hash) = 64 AND hash NOT GLOB '*[^0-9a-f]*' AND instr(hash, char(0)) = 0",
            name="hash_is_a_hash",
        ),
        sa.CheckConstraint("typeof(tabs) = 'integer' AND tabs >= 0", name="tabs_a_count"),
        a_time("first_read_at"), a_time("read_at"), a_time("changed_at"),
        sa.CheckConstraint("first_read_at <= read_at", name="first_read_first"),
        sa.CheckConstraint("changed_at IS NULL OR changed_at BETWEEN first_read_at AND read_at", name="changed_between"),
    )  # fmt: skip


def downgrade() -> None:
    op.drop_table("sheet_copies")
