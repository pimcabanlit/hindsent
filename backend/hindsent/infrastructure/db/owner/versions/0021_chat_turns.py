"""The chat (Pim, Dec 28): `chat_turns`, each of the owner's messages and her reply as plain code rendered it, with
how it ended, in counts. The rules are copied here as they were on Dec 28, so a later change to tables.py can't change
this step.

It follows the planner's map, 0020."""

import sqlalchemy as sa
from alembic import op

revision = "0021"
down_revision = "0020"

TIME = "[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9] [0-9][0-9]:[0-9][0-9]:[0-9][0-9].[0-9][0-9][0-9][0-9][0-9][0-9]"


def check(rule, name):
    return sa.CheckConstraint(rule, name=name)


def a_time(column):
    return check(f"{column} GLOB '{TIME}' AND instr({column}, char(0)) = 0", f"{column}_a_time")


def a_count(column):
    return check(f"typeof({column}) = 'integer' AND {column} >= 0", f"{column}_a_count")


def upgrade() -> None:
    op.create_table(
        "chat_turns",
        sa.Column("id", sa.String(), nullable=False), sa.Column("asked_at", sa.DateTime(), nullable=False),
        sa.Column("text", sa.String(), nullable=False), sa.Column("state", sa.String(), nullable=False),
        sa.Column("started_at", sa.DateTime(), nullable=True), sa.Column("ended_at", sa.DateTime(), nullable=True),
        sa.Column("reply", sa.String(), nullable=True), sa.Column("why", sa.String(), nullable=True),
        sa.Column("tries", sa.Integer(), nullable=False), sa.Column("steps", sa.Integer(), nullable=False),
        sa.Column("cost", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        check(
            "length(id) BETWEEN 1 AND 80 AND id NOT GLOB '*[^A-Za-z0-9_.:!#-]*' AND instr(id, char(0)) = 0",
            "id_is_an_id",
        ),
        a_time("asked_at"),
        check("length(text) <= 500 AND instr(text, char(0)) = 0", "text_capped"),
        check("length(text) >= 1", "text_not_empty"),
        check("state IN ('waiting', 'working', 'answered', 'failed')", "state_known"),
        a_time("started_at"), a_time("ended_at"),
        check(
            "reply IS NULL OR (json_valid(reply) AND json_type(reply) = 'object' AND length(reply) <= 30000"
            " AND instr(reply, char(0)) = 0)",
            "reply_is_json",
        ),
        check("(state = 'answered') = (reply IS NOT NULL)", "reply_when_answered"),
        check(
            "why IS NULL OR (length(why) BETWEEN 1 AND 40 AND why NOT GLOB '*[^a-z_]*' AND instr(why, char(0)) = 0)",
            "why_is_a_name",
        ),
        check("(state = 'failed') = (why IS NOT NULL)", "why_when_failed"),
        check("(state IN ('answered', 'failed')) = (ended_at IS NOT NULL)", "ended_when_done"),
        a_count("tries"), a_count("steps"), a_count("cost"),
    )  # fmt: skip
    op.create_index(
        "one_chat_turn_waiting",
        "chat_turns",
        ["state"],
        unique=True,
        sqlite_where=sa.text("state = 'waiting'"),
    )
    op.create_index(
        "one_chat_turn_working",
        "chat_turns",
        ["state"],
        unique=True,
        sqlite_where=sa.text("state = 'working'"),
    )


def downgrade() -> None:
    op.drop_index("one_chat_turn_working", "chat_turns")
    op.drop_index("one_chat_turn_waiting", "chat_turns")
    op.drop_table("chat_turns")
