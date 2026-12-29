"""Her edits to the sheets from the chat (Pim, Dec 29): `sheet_edits`, each edit card waiting for the owner's yes on
its fingerprint, and `edit_steps`, each edit of an approved card as the worker wrote it, with what it changed saved
first for its undo; and two more kinds of the worker's jobs, `edit` and `undo_edit`, about a card. SQLite can't change
a rule in place, so `jobs` is made again with the new rules and its rows copied over, as in 0023. The rules are copied
here as they were on Dec 29, so a later change to tables.py can't change this step.

It follows remembering from the chat, 0024."""

import sqlalchemy as sa
from alembic import op

revision = "0025"
down_revision = "0024"

SHORT = 80
NAME = 40
TIME = "[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9] [0-9][0-9]:[0-9][0-9]:[0-9][0-9].[0-9][0-9][0-9][0-9][0-9][0-9]"
DAY = "[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]"
BEFORE = ("apply", "finish", "undo_change", "undo_day", "chat_log", "undo_log")
KINDS = (*BEFORE, "edit", "undo_edit")
STATES = ("waiting", "running", "done", "refused", "stopped")
EDIT_STATES = ("waiting", "replaced", "declined", "approved", "refused", "applied", "stopped", "undone")
STEP_STATES = ("sent", "done", "undone", "kept")
COLUMNS = "id, kind, about, asked_at, started_at, ended_at, state, outcome, total, done, kept"


def no_nul(column):
    return f"instr({column}, char(0)) = 0"


def an_id(column):
    return sa.CheckConstraint(
        f"length({column}) BETWEEN 1 AND {SHORT} AND {column} NOT GLOB '*[^A-Za-z0-9_.:!#-]*' AND {no_nul(column)}",
        name=f"{column}_is_an_id",
    )


def name(column):
    return sa.CheckConstraint(
        f"length({column}) BETWEEN 1 AND {NAME} AND {column} NOT GLOB '*[^a-z_]*' AND {no_nul(column)}",
        name=f"{column}_is_a_name",
    )


def one_of(column, *values):
    return sa.CheckConstraint(f"{column} IN ({', '.join(repr(v) for v in values)})", name=f"{column}_known")


def count(column):
    return sa.CheckConstraint(f"typeof({column}) = 'integer' AND {column} >= 0", name=f"{column}_a_count")


def a_time(column):
    return sa.CheckConstraint(f"{column} GLOB '{TIME}' AND {no_nul(column)}", name=f"{column}_a_time")


def a_hash(column):
    return sa.CheckConstraint(
        f"typeof({column}) = 'text' AND length({column}) = 64 AND {column} NOT GLOB '*[^0-9a-f]*'"
        f" AND {no_nul(column)}",
        name=f"{column}_a_hash",
    )


def column(name_, kind, nullable=False):
    return sa.Column(name_, kind, nullable=nullable)


def _jobs(kinds: tuple[str, ...], edits: bool) -> None:
    op.create_table(
        "jobs",
        column("id", sa.String()), column("kind", sa.String()), column("about", sa.String()),
        column("asked_at", sa.DateTime()), column("started_at", sa.DateTime(), True),
        column("ended_at", sa.DateTime(), True), column("state", sa.String()), column("outcome", sa.String(), True),
        column("total", sa.Integer()), column("done", sa.Integer()), column("kept", sa.Integer()),
        sa.PrimaryKeyConstraint("id"),
        an_id("id"), one_of("kind", *kinds), an_id("about"),
        sa.CheckConstraint(f"kind != 'undo_day' OR about GLOB '{DAY}'", name="a_day_for_a_day"),
        sa.CheckConstraint("kind != 'chat_log' OR about GLOB 'ct_*'", name="a_turn_for_a_chat_log"),
        sa.CheckConstraint("kind != 'undo_log' OR about GLOB 'w_*'", name="a_write_for_an_undo"),
        *([sa.CheckConstraint("kind NOT IN ('edit', 'undo_edit') OR about GLOB 'ed_*'", name="a_card_for_an_edit")]
          if edits else []),
        a_time("asked_at"), a_time("started_at"), a_time("ended_at"),
        one_of("state", *STATES), name("outcome"),
        sa.CheckConstraint("(state IN ('waiting', 'running')) = (ended_at IS NULL)", name="ended_when_over"),
        sa.CheckConstraint("state = 'waiting' OR started_at IS NOT NULL", name="started_unless_waiting"),
        count("total"), count("done"), count("kept"),
    )  # fmt: skip
    op.create_index("jobs_by_state", "jobs", ["state", "asked_at"])


def _remake(kinds: tuple[str, ...], edits: bool, where: str = "") -> None:
    # the old table is moved aside first, so the new one is made by its own name, as tables.py would make it
    op.drop_index("jobs_by_state", "jobs")
    op.rename_table("jobs", "jobs_before")
    _jobs(kinds, edits)
    op.execute(f"INSERT INTO jobs ({COLUMNS}) SELECT {COLUMNS} FROM jobs_before{where}")
    op.drop_table("jobs_before")


def upgrade() -> None:
    _remake(KINDS, True)
    op.create_table(
        "sheet_edits",
        column("id", sa.String()), column("made_at", sa.DateTime()), column("turn_id", sa.String()),
        column("body", sa.String()), column("fingerprint", sa.String()), column("cells", sa.Integer()),
        column("state", sa.String()), column("outcome", sa.String(), True), column("decided_at", sa.DateTime(), True),
        column("approved_at", sa.DateTime(), True), column("used_at", sa.DateTime(), True),
        sa.PrimaryKeyConstraint("id"),
        an_id("id"), a_time("made_at"), an_id("turn_id"),
        sa.CheckConstraint(
            f"json_valid(body) AND json_type(body) = 'object' AND length(body) <= 200000 AND {no_nul('body')}",
            name="body_capped",
        ),
        a_hash("fingerprint"),
        sa.CheckConstraint("typeof(cells) = 'integer' AND cells BETWEEN 1 AND 800", name="cells_counted"),
        one_of("state", *EDIT_STATES), name("outcome"),
        a_time("decided_at"), a_time("approved_at"), a_time("used_at"),
        sa.CheckConstraint("(state = 'waiting') = (decided_at IS NULL)", name="decided_unless_waiting"),
        sa.CheckConstraint("used_at IS NULL OR approved_at IS NOT NULL", name="used_once_approved"),
    )  # fmt: skip
    op.create_index(
        "one_edit_waiting", "sheet_edits", ["state"], unique=True, sqlite_where=sa.text("state = 'waiting'")
    )
    op.create_index("edits_by_turn", "sheet_edits", ["turn_id"])
    op.create_table(
        "edit_steps",
        column("edit_id", sa.String()), column("position", sa.Integer()), column("state", sa.String()),
        column("saved", sa.String()), column("kept", sa.Integer()), column("sent_at", sa.DateTime()),
        column("done_at", sa.DateTime(), True), column("undone_at", sa.DateTime(), True),
        sa.PrimaryKeyConstraint("edit_id", "position"),
        an_id("edit_id"),
        sa.CheckConstraint("typeof(position) = 'integer' AND position BETWEEN 1 AND 10", name="position_on_a_card"),
        one_of("state", *STEP_STATES),
        sa.CheckConstraint(
            f"json_valid(saved) AND json_type(saved) = 'object' AND length(saved) <= 1000000 AND {no_nul('saved')}",
            name="saved_capped",
        ),
        count("kept"),
        a_time("sent_at"), a_time("done_at"), a_time("undone_at"),
    )  # fmt: skip


def downgrade() -> None:
    # an edit already written stays in the sheet, as the owner approved it: only its undo here goes
    op.drop_table("edit_steps")
    op.drop_index("edits_by_turn", "sheet_edits")
    op.drop_index("one_edit_waiting", "sheet_edits")
    op.drop_table("sheet_edits")
    _remake(BEFORE, False, " WHERE kind NOT IN ('edit', 'undo_edit')")
