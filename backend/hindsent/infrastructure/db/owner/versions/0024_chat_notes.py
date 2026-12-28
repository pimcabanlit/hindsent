"""Remembering what the owner says in the chat (Phase 9, task 4, part 4): a note may come from the chat, as an
`owner_said` note quoting the owner's own words, kept on their "Remember it" under her reply (domain/notes.py).
SQLite can't change a rule in place, so `notes` is made again with the new rule and its rows copied over, as `jobs`
was in 0023. The rules are copied here as they were on Dec 28, so a later change to tables.py can't change this step.

It follows her log from the chat, 0023."""

import sqlalchemy as sa
from alembic import op

revision = "0024"
down_revision = "0023"

SHORT, LONG, NAME = 80, 200, 40
TIME = "[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9] [0-9][0-9]:[0-9][0-9]:[0-9][0-9].[0-9][0-9][0-9][0-9][0-9][0-9]"
BEFORE = ("answer", "correction", "outcome", "planner")
SOURCES = ("answer", "chat", "correction", "outcome", "planner")
COLUMNS = "id, namespace, kind, subject, value, source, source_id, made_at, used_at, state"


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


def capped(column, most):
    return sa.CheckConstraint(f"length({column}) <= {most} AND {no_nul(column)}", name=f"{column}_capped")


def one_of(column, *values):
    return sa.CheckConstraint(f"{column} IN ({', '.join(repr(v) for v in values)})", name=f"{column}_known")


def a_time(column):
    return sa.CheckConstraint(f"{column} GLOB '{TIME}' AND {no_nul(column)}", name=f"{column}_a_time")


def text(column, nullable=False):
    return sa.Column(column, sa.String(), nullable=nullable)


def time(column, nullable=False):
    return sa.Column(column, sa.DateTime(), nullable=nullable)


def _notes(sources: tuple[str, ...]) -> None:
    op.create_table(
        "notes",
        text("id"), text("namespace"), text("kind"), text("subject"), text("value"), text("source"),
        text("source_id"), time("made_at"), time("used_at", True), text("state"),
        sa.PrimaryKeyConstraint("id"),
        an_id("id"), one_of("namespace", "owner", "fleur"), name("kind"), capped("subject", SHORT),
        capped("value", LONG),
        one_of("source", *sources), capped("source_id", SHORT),
        one_of("state", "kept", "merged", "clashing", "forgotten"),
        a_time("made_at"), a_time("used_at"),
    )  # fmt: skip
    op.create_index("notes_by_kind", "notes", ["namespace", "kind", "state"])


def _remake(sources: tuple[str, ...], where: str = "") -> None:
    # the old table is moved aside first, so the new one is made by its own name, as tables.py would make it
    op.drop_index("notes_by_kind", "notes")
    op.rename_table("notes", "notes_before")
    _notes(sources)
    op.execute(f"INSERT INTO notes ({COLUMNS}) SELECT {COLUMNS} FROM notes_before{where}")
    op.drop_table("notes_before")


def upgrade() -> None:
    _remake(SOURCES)


def downgrade() -> None:
    # a note from the chat goes: what the owner told her is in the chat itself, and the index drops it at its next sync
    _remake(BEFORE, " WHERE source != 'chat'")
