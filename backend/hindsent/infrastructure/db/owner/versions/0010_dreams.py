"""Dreaming (build plan, Phase 5, task 3): `dreams`, each night's dream and where the next starts, and `note_marks`, each
change a dream made to a note with its state before, so a dream can be undone. No text. The rules are copied here as
they were on Dec 27, so a later change to tables.py can't change this step.

Written beside corrections' 0009 (Phase 5, task 2). Whichever of the two merges second follows the other: until 0009
is on main, this one follows the memory's 0008."""

import sqlalchemy as sa
from alembic import op

revision = "0010"
down_revision = "0008"

SHORT = 80
TIME = "[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9] [0-9][0-9]:[0-9][0-9]:[0-9][0-9].[0-9][0-9][0-9][0-9][0-9][0-9]"
MARKS = ("merged", "clashing", "old", "retired")
NOTE_STATES = ("kept", "merged", "clashing", "forgotten")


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


def upgrade() -> None:
    op.create_table(
        "dreams",
        sa.Column("id", sa.String(), nullable=False), sa.Column("at", sa.DateTime(), nullable=False),
        sa.Column("through_at", sa.DateTime(), nullable=True), sa.Column("through_id", sa.String(), nullable=True),
        sa.Column("undone_at", sa.DateTime(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        an_id("id"), a_time("at"), a_time("through_at"), an_id("through_id"), a_time("undone_at"),
        sa.CheckConstraint("(through_at IS NULL) = (through_id IS NULL)", name="through_whole"),
    )  # fmt: skip
    op.create_table(
        "note_marks",
        sa.Column("dream_id", sa.String(), nullable=False), sa.Column("note_id", sa.String(), nullable=False),
        sa.Column("mark", sa.String(), nullable=False), sa.Column("other", sa.String(), nullable=True),
        sa.Column("was", sa.String(), nullable=False), sa.Column("made_at", sa.DateTime(), nullable=False),
        sa.Column("undone_at", sa.DateTime(), nullable=True),
        sa.PrimaryKeyConstraint("dream_id", "note_id"),
        an_id("dream_id"), an_id("note_id"), one_of("mark", *MARKS), an_id("other"), one_of("was", *NOTE_STATES),
        a_time("made_at"), a_time("undone_at"),
    )  # fmt: skip


def downgrade() -> None:
    op.drop_table("note_marks")
    op.drop_table("dreams")
