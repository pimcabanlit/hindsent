"""The memory page (build plan, Phase 5, task 4): `form_tokens`, the one-time tokens her site's forms carry (safety
promise 17), and `memory_choices`, each note the owner forgot or settled there, with its state before. No text. The
rules are copied here as they were on Dec 27, so a later change to tables.py can't change this step.

Written beside corrections' 0011 (Phase 5, task 2), which comes before it. Until 0011 is on main, this one follows
dreaming's 0010."""

import sqlalchemy as sa
from alembic import op

revision = "0012"
down_revision = "0010"

SHORT = 80
TIME = "[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9] [0-9][0-9]:[0-9][0-9]:[0-9][0-9].[0-9][0-9][0-9][0-9][0-9][0-9]"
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
        "form_tokens",
        sa.Column("hash", sa.String(), nullable=False), sa.Column("purpose", sa.String(), nullable=False),
        sa.Column("made_at", sa.DateTime(), nullable=False), sa.Column("used_at", sa.DateTime(), nullable=True),
        sa.PrimaryKeyConstraint("hash"),
        sa.CheckConstraint(
            "typeof(hash) = 'text' AND length(hash) = 64 AND hash NOT GLOB '*[^0-9a-f]*' AND instr(hash, char(0)) = 0",
            name="hash_is_a_hash",
        ),
        one_of("purpose", "memory"), a_time("made_at"), a_time("used_at"),
    )  # fmt: skip
    op.create_table(
        "memory_choices",
        sa.Column("choice_id", sa.String(), nullable=False), sa.Column("note_id", sa.String(), nullable=False),
        sa.Column("act", sa.String(), nullable=False), sa.Column("was", sa.String(), nullable=False),
        sa.Column("now", sa.String(), nullable=False), sa.Column("made_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("choice_id", "note_id"),
        an_id("choice_id"), an_id("note_id"), one_of("act", "forgot", "settled"), one_of("was", *NOTE_STATES),
        one_of("now", *NOTE_STATES), a_time("made_at"),
    )  # fmt: skip


def downgrade() -> None:
    op.drop_table("memory_choices")
    op.drop_table("form_tokens")
