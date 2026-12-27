"""Her map of the owner's sheet (build plan, Phase 4, task 7): `sheet_maps`, the tab that holds the plan and the places
of its cells, never what they hold, a hash of the tab's layout and the fingerprint the owner says yes to. The rules are
copied here as they were on Dec 27, so a later change to tables.py can't change this step.

The 8 AM note's 0005 is written at the same time (Phase 4, task 5). Until it merges this step follows 0004; whichever
of the two merges second points its `down_revision` at the other."""

import sqlalchemy as sa
from alembic import op

revision = "0006"
down_revision = "0004"

TIME = "[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9] [0-9][0-9]:[0-9][0-9]:[0-9][0-9].[0-9][0-9][0-9][0-9][0-9][0-9]"


def check(rule, name):
    return sa.CheckConstraint(rule, name=name)


def an_id(column):
    return check(
        f"length({column}) BETWEEN 1 AND 80 AND {column} NOT GLOB '*[^A-Za-z0-9_.:!#-]*' AND instr({column}, char(0)) = 0",
        f"{column}_is_an_id",
    )


def a_hash(column):
    return check(
        f"typeof({column}) = 'text' AND length({column}) = 64 AND {column} NOT GLOB '*[^0-9a-f]*'"
        f" AND instr({column}, char(0)) = 0",
        f"{column}_is_a_hash",
    )


def a_time(column):
    return check(f"{column} GLOB '{TIME}' AND instr({column}, char(0)) = 0", f"{column}_a_time")


def text(column):
    return sa.Column(column, sa.String(), nullable=False)


def upgrade() -> None:
    op.create_table(
        "sheet_maps",
        text("id"), text("sheet"), text("tab"), text("body"), text("layout"), text("fingerprint"),
        sa.Column("lines", sa.Integer(), nullable=False), text("state"), text("job_id"),
        sa.Column("made_at", sa.DateTime(), nullable=False), sa.Column("decided_at", sa.DateTime(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        an_id("id"), check("sheet IN ('budget')", "sheet_known"),
        check("length(tab) <= 100 AND instr(tab, char(0)) = 0", "tab_capped"), check("length(tab) >= 1", "tab_named"),
        check(
            "json_valid(body) AND json_type(body) = 'object' AND length(body) <= 20000 AND instr(body, char(0)) = 0",
            "body_is_a_map",
        ),
        a_hash("layout"), a_hash("fingerprint"),
        check("typeof(lines) = 'integer' AND lines BETWEEN 1 AND 100", "lines_a_count"),
        check("state IN ('waiting', 'confirmed', 'replaced', 'declined')", "state_known"), an_id("job_id"),
        a_time("made_at"), a_time("decided_at"),
        check("(state = 'waiting') = (decided_at IS NULL)", "decided_unless_waiting"),
        check("decided_at IS NULL OR decided_at >= made_at", "decided_after_made"),
    )  # fmt: skip
    op.create_index(
        "one_map_waiting", "sheet_maps", ["state"], unique=True, sqlite_where=sa.text("state = 'waiting'")
    )
    op.create_index(
        "one_map_confirmed", "sheet_maps", ["state"], unique=True, sqlite_where=sa.text("state = 'confirmed'")
    )


def downgrade() -> None:
    op.drop_index("one_map_confirmed", "sheet_maps")
    op.drop_index("one_map_waiting", "sheet_maps")
    op.drop_table("sheet_maps")
