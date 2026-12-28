"""Her chat's steps as she works (Phase 9, task 4, part 2): `chat_steps`, each tool she started on her fork for a turn,
with the file and tab it reads, shown on the chat page before her answer comes. The rules are copied here as they
were on Dec 28, so a later change to tables.py can't change this step.

It follows the chat's turns, 0021."""

import sqlalchemy as sa
from alembic import op

revision = "0022"
down_revision = "0021"

TIME = "[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9] [0-9][0-9]:[0-9][0-9]:[0-9][0-9].[0-9][0-9][0-9][0-9][0-9][0-9]"


def check(rule, name):
    return sa.CheckConstraint(rule, name=name)


def upgrade() -> None:
    op.create_table(
        "chat_steps",
        sa.Column("turn_id", sa.String(), nullable=False), sa.Column("n", sa.Integer(), nullable=False),
        sa.Column("tool", sa.String(), nullable=False), sa.Column("file", sa.String(), nullable=True),
        sa.Column("tab", sa.String(), nullable=True), sa.Column("at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("turn_id", "n"),
        check(
            "length(turn_id) BETWEEN 1 AND 80 AND turn_id NOT GLOB '*[^A-Za-z0-9_.:!#-]*'"
            " AND instr(turn_id, char(0)) = 0",
            "turn_id_is_an_id",
        ),
        check("typeof(n) = 'integer' AND n BETWEEN 1 AND 40", "n_in_range"),
        check("length(tool) BETWEEN 1 AND 40 AND tool NOT GLOB '*[^a-z_]*' AND instr(tool, char(0)) = 0", "tool_is_a_name"),
        check("file IS NULL OR file IN ('budget', 'planner', 'fleur')", "file_known"),
        check("tab IS NULL OR (length(tab) BETWEEN 1 AND 100 AND instr(tab, char(0)) = 0)", "tab_capped"),
        check("tab IS NULL OR file IS NOT NULL", "tab_with_its_file"),
        check(f"at GLOB '{TIME}' AND instr(at, char(0)) = 0", "at_a_time"),
    )  # fmt: skip


def downgrade() -> None:
    op.drop_table("chat_steps")
