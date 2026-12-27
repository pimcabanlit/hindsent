"""Fleur's daily run (build plan, Phase 4, task 1): `mail_seen`, one row for each message a run handled, and `cursors`,
where the next run reads from. The rules are copied here as they were on Dec 27, so a later change to tables.py can't
change this step."""

import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"

SHORT = 80
TIME = "[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9] [0-9][0-9]:[0-9][0-9]:[0-9][0-9].[0-9][0-9][0-9][0-9][0-9][0-9]"
HANDLED = (
    "logged", "already_logged", "refund", "money_in", "asks_to_pay", "not_money", "asked", "held_code",
    "held_full_number", "repeat", "unreadable", "sent",
)  # fmt: skip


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
        "mail_seen",
        sa.Column("message_id", sa.String(), nullable=False), sa.Column("received_at", sa.DateTime(), nullable=True),
        sa.Column("words", sa.String(), nullable=True), sa.Column("outcome", sa.String(), nullable=False),
        sa.Column("job_id", sa.String(), nullable=False), sa.Column("handled_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("message_id"),
        an_id("message_id"), an_id("job_id"), one_of("outcome", *HANDLED),
        sa.CheckConstraint(
            "words IS NULL OR (typeof(words) = 'text' AND length(words) = 64 AND words NOT GLOB '*[^0-9a-f]*' AND instr(words, char(0)) = 0)",
            name="words_a_hash",
        ),
        a_time("received_at"), a_time("handled_at"),
    )  # fmt: skip
    op.create_index("mail_seen_by_time", "mail_seen", ["received_at"])
    op.create_table(
        "cursors",
        sa.Column("name", sa.String(), nullable=False), sa.Column("since", sa.DateTime(), nullable=False),
        sa.Column("set_by", sa.String(), nullable=False), sa.Column("job_id", sa.String(), nullable=True),
        sa.Column("moved_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("name"),
        one_of("name", "mail"), an_id("job_id"), one_of("set_by", "owner", "run"), a_time("since"),
        a_time("moved_at"),
    )  # fmt: skip


def downgrade() -> None:
    op.drop_table("cursors")
    op.drop_table("mail_seen")
