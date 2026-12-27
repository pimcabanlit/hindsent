"""Her log writer (build plan, Phase 4, task 1): `log_writes`, one row for each write to her tab. The rules are copied
here as they were on Dec 27, so a later change to tables.py can't change this step."""

import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"

SHORT, ROWS_A_WRITE = 80, 200
TIME = "[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9] [0-9][0-9]:[0-9][0-9]:[0-9][0-9].[0-9][0-9][0-9][0-9][0-9][0-9]"


def no_nul(column):
    return f"instr({column}, char(0)) = 0"


def a_time(column):
    return sa.CheckConstraint(f"{column} GLOB '{TIME}' AND {no_nul(column)}", name=f"{column}_a_time")


def time(column, nullable=False):
    return sa.Column(column, sa.DateTime(), nullable=nullable)


def upgrade() -> None:
    op.create_table(
        "log_writes",
        sa.Column("id", sa.String(), nullable=False), sa.Column("place", sa.String(), nullable=False),
        sa.Column("first_row", sa.Integer(), nullable=False), sa.Column("rows", sa.Integer(), nullable=False),
        sa.Column("hashes", sa.String(), nullable=False), sa.Column("sources", sa.Text(), nullable=False),
        sa.Column("state", sa.String(), nullable=False), sa.Column("kept", sa.Integer(), nullable=False),
        time("planned_at"), time("sent_at", True), time("done_at", True), time("undone_at", True),
        sa.PrimaryKeyConstraint("id"),
        sa.CheckConstraint(
            f"length(id) BETWEEN 1 AND {SHORT} AND id NOT GLOB '*[^A-Za-z0-9_.:!#-]*' AND {no_nul('id')}",
            name="id_is_an_id",
        ),
        sa.CheckConstraint(f"length(place) <= {SHORT} AND {no_nul('place')}", name="place_capped"),
        sa.CheckConstraint("typeof(first_row) = 'integer' AND first_row >= 2", name="first_row_after_the_heading"),
        sa.CheckConstraint(f"typeof(rows) = 'integer' AND rows BETWEEN 1 AND {ROWS_A_WRITE}", name="rows_one_write"),
        sa.CheckConstraint(
            "typeof(hashes) = 'text' AND length(hashes) = rows * 64 AND hashes NOT GLOB '*[^0-9a-f]*'"
            " AND instr(hashes, char(0)) = 0",
            name="hashes_are_hashes",
        ),
        # a list of the rows' receipt IDs: each one quoted, none empty, no comma or bracket inside one
        sa.CheckConstraint(
            "json_valid(sources) AND json_type(sources) = 'array' AND json_array_length(sources) = rows"
            " AND length(sources) <= 17000 AND sources NOT GLOB '*[^]A-Za-z0-9_.:!#\",[-]*'"
            " AND length(sources) - length(replace(sources, '\"', '')) = 2 * rows"
            " AND length(sources) - length(replace(sources, ',', '')) = rows - 1"
            " AND length(sources) - length(replace(sources, '[', '')) = 1 AND instr(sources, '\"\"') = 0"
            " AND instr(sources, char(0)) = 0",
            name="sources_are_ids",
        ),
        sa.CheckConstraint(
            "place = 'Fleur!A' || first_row || '\\:H' || (first_row + rows - 1) AND first_row + rows - 1 <= 20000",
            name="place_is_its_rows",
        ),
        sa.CheckConstraint(
            "state IN ('planned', 'sent', 'done', 'undone', 'not_written')", name="state_known"
        ),
        sa.CheckConstraint("typeof(kept) = 'integer' AND kept BETWEEN 0 AND rows", name="kept_a_count"),
        a_time("planned_at"), a_time("sent_at"), a_time("done_at"), a_time("undone_at"),
    )  # fmt: skip
    op.create_index("log_writes_open", "log_writes", ["state", "planned_at"])


def downgrade() -> None:
    op.drop_table("log_writes")
