"""Her map of the owner's planner (build plan, Phase 4, task 8, part 1): `planner_maps`, where each month of a calendar
and each dated list sits in the planner, by places, columns and numbers, never what the cells hold, with a hash of the
planner's layout and the fingerprint the owner says yes to. The rules are copied here as they were on Dec 28, so a
later change to tables.py can't change this step.

It follows the limits' 0019."""

import sqlalchemy as sa
from alembic import op

revision = "0020"
down_revision = "0019"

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
        "planner_maps",
        text("id"), text("body"), text("layout"), text("fingerprint"),
        sa.Column("months", sa.Integer(), nullable=False), sa.Column("lists", sa.Integer(), nullable=False),
        text("state"), text("job_id"),
        sa.Column("made_at", sa.DateTime(), nullable=False), sa.Column("decided_at", sa.DateTime(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        an_id("id"),
        check(
            "json_valid(body) AND json_type(body) = 'object' AND length(body) <= 20000 AND instr(body, char(0)) = 0",
            "body_is_a_map",
        ),
        a_hash("layout"), a_hash("fingerprint"),
        check("typeof(months) = 'integer' AND months BETWEEN 0 AND 60", "months_a_count"),
        check("typeof(lists) = 'integer' AND lists BETWEEN 0 AND 10", "lists_a_count"),
        check("months + lists >= 1", "maps_something"),
        check("state IN ('waiting', 'confirmed', 'replaced', 'declined')", "state_known"), an_id("job_id"),
        a_time("made_at"), a_time("decided_at"),
        check("(state = 'waiting') = (decided_at IS NULL)", "decided_unless_waiting"),
        check("decided_at IS NULL OR decided_at >= made_at", "decided_after_made"),
    )  # fmt: skip
    op.create_index(
        "one_planner_map_waiting",
        "planner_maps",
        ["state"],
        unique=True,
        sqlite_where=sa.text("state = 'waiting'"),
    )
    op.create_index(
        "one_planner_map_confirmed", "planner_maps", ["state"], unique=True,
        sqlite_where=sa.text("state = 'confirmed'"),
    )  # fmt: skip


def downgrade() -> None:
    op.drop_index("one_planner_map_confirmed", "planner_maps")
    op.drop_index("one_planner_map_waiting", "planner_maps")
    op.drop_table("planner_maps")
