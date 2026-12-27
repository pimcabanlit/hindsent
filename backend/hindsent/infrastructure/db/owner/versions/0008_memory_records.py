"""Her memory (build plan, Phase 5, task 1): `memory_records`, which notes are in the Pinecone index and the hash of
each as it was sent. No text. The rules are copied here as they were on Dec 27, so a later change to tables.py can't
change this step.

It follows the 8 AM note's 0007."""

import sqlalchemy as sa
from alembic import op

revision = "0008"
down_revision = "0007"

TIME = "[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9] [0-9][0-9]:[0-9][0-9]:[0-9][0-9].[0-9][0-9][0-9][0-9][0-9][0-9]"


def upgrade() -> None:
    op.create_table(
        "memory_records",
        sa.Column("note_id", sa.String(), nullable=False), sa.Column("namespace", sa.String(), nullable=False),
        sa.Column("hash", sa.String(), nullable=False), sa.Column("sent_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("note_id"),
        sa.CheckConstraint(
            "length(note_id) BETWEEN 1 AND 80 AND note_id NOT GLOB '*[^A-Za-z0-9_.:!#-]*'"
            " AND instr(note_id, char(0)) = 0",
            name="note_id_is_an_id",
        ),
        sa.CheckConstraint("namespace IN ('owner', 'fleur')", name="namespace_known"),
        sa.CheckConstraint(
            "typeof(hash) = 'text' AND length(hash) = 64 AND hash NOT GLOB '*[^0-9a-f]*' AND instr(hash, char(0)) = 0",
            name="hash_is_a_hash",
        ),
        sa.CheckConstraint(f"sent_at GLOB '{TIME}' AND instr(sent_at, char(0)) = 0", name="sent_at_a_time"),
    )  # fmt: skip


def downgrade() -> None:
    op.drop_table("memory_records")
