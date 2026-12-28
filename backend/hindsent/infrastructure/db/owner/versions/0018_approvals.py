"""What she may do (build plan, Phase 8, task 3): `proposals`, a change to the plan waiting for the owner's yes, with
its fingerprint; `approvals`, the owner's yes on that fingerprint, good once and for a day; `changes`, each cell the
worker writes, saved before it is touched; and `jobs`, the work her site asks the worker for. A line's name and a
cell's text capped as a title, no other text. The rules are copied here as they were on Dec 28, so a later change to
tables.py can't change this step.

It follows the 8 AM note's memory line, 0017."""

import sqlalchemy as sa
from alembic import op

revision = "0018"
down_revision = "0017"

SHORT = 80
NAME = 40
TIME = "[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9] [0-9][0-9]:[0-9][0-9]:[0-9][0-9].[0-9][0-9][0-9][0-9][0-9][0-9]"
DAY = "[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]"
PROPOSAL_STATES = ("waiting", "replaced", "declined", "approved", "refused", "applied", "stopped", "undone")
PROPOSAL_BODY_MAX = 20_000
CELLS_A_PROPOSAL = 50
APPROVAL_OUTCOMES = ("applied", "changed", "expired", "used", "stopped", "unavailable")
CHANGE_STATES = ("planned", "sent", "done", "undone", "not_written")
JOB_KINDS = ("apply", "finish", "undo_change", "undo_day")
JOB_STATES = ("waiting", "running", "done", "refused", "stopped")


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


def count(column):
    return sa.CheckConstraint(f"typeof({column}) = 'integer' AND {column} >= 0", name=f"{column}_a_count")


def a_hash(column):
    return sa.CheckConstraint(
        f"typeof({column}) = 'text' AND length({column}) = 64 AND {column} NOT GLOB '*[^0-9a-f]*'"
        f" AND {no_nul(column)}",
        name=f"{column}_a_hash",
    )


def column(name_, kind, nullable=False):
    return sa.Column(name_, kind, nullable=nullable)


def upgrade() -> None:
    op.create_table(
        "proposals",
        column("id", sa.String()), column("made_at", sa.DateTime()), column("kind", sa.String()),
        column("body", sa.String()), column("fingerprint", sa.String()), column("cells", sa.Integer()),
        column("state", sa.String()), column("job_id", sa.String(), True), column("decided_at", sa.DateTime(), True),
        sa.PrimaryKeyConstraint("id"),
        an_id("id"), a_time("made_at"), one_of("kind", "budget_change"),
        sa.CheckConstraint(
            f"json_valid(body) AND json_type(body) = 'object' AND length(body) <= {PROPOSAL_BODY_MAX}"
            f" AND {no_nul('body')}",
            name="body_capped",
        ),
        a_hash("fingerprint"),
        sa.CheckConstraint(f"typeof(cells) = 'integer' AND cells BETWEEN 1 AND {CELLS_A_PROPOSAL}",
                           name="cells_counted"),
        one_of("state", *PROPOSAL_STATES), an_id("job_id"), a_time("decided_at"),
        sa.CheckConstraint("(state = 'waiting') = (decided_at IS NULL)", name="decided_unless_waiting"),
    )  # fmt: skip
    op.create_index("proposals_by_state", "proposals", ["state", "made_at"])
    op.create_table(
        "approvals",
        column("id", sa.String()), column("proposal_id", sa.String()), column("fingerprint", sa.String()),
        column("approved_at", sa.DateTime()), column("used_at", sa.DateTime(), True),
        column("outcome", sa.String(), True),
        sa.PrimaryKeyConstraint("id"),
        an_id("id"), an_id("proposal_id"),
        a_hash("fingerprint"), a_time("approved_at"), a_time("used_at"),
        one_of("outcome", *APPROVAL_OUTCOMES),
        sa.CheckConstraint("outcome IS NULL OR outcome IN ('changed', 'expired', 'used', 'unavailable') OR used_at IS NOT NULL",
                           name="applied_only_once_used"),
    )  # fmt: skip
    op.create_index("approvals_by_proposal", "approvals", ["proposal_id", "approved_at"])
    op.create_table(
        "changes",
        column("approval_id", sa.String()), column("position", sa.Integer()), column("proposal_id", sa.String()),
        column("tab", sa.String()), column("cell", sa.String()), column("line", sa.String()),
        column("before", sa.String()), column("was", sa.Text()), column("after", sa.String()),
        column("state", sa.String()), column("kept", sa.Integer()), column("planned_at", sa.DateTime()),
        column("sent_at", sa.DateTime(), True), column("done_at", sa.DateTime(), True),
        column("undone_at", sa.DateTime(), True),
        sa.PrimaryKeyConstraint("approval_id", "position"),
        an_id("approval_id"), an_id("proposal_id"),
        sa.CheckConstraint(f"typeof(position) = 'integer' AND position BETWEEN 1 AND {CELLS_A_PROPOSAL}",
                           name="position_in_a_proposal"),
        capped("tab", SHORT), sa.CheckConstraint("length(tab) >= 1", name="tab_named"),
        sa.CheckConstraint(
            "length(cell) BETWEEN 2 AND 7 AND (cell GLOB '[A-Z][1-9]*' OR cell GLOB '[A-Z][A-Z][1-9]*')"
            f" AND cell NOT GLOB '*[^A-Z0-9]*' AND cell NOT GLOB '*[0-9][A-Z]*' AND {no_nul('cell')}",
            name="cell_is_one_cell",
        ),
        capped("line", SHORT), sa.CheckConstraint("length(line) >= 1", name="line_named"),
        capped("before", SHORT),
        sa.CheckConstraint(
            "json_valid(was) AND json_type(was) IN ('integer', 'real', 'text') AND length(was) <= 400"
            f" AND {no_nul('was')}",
            name="was_a_value",
        ),
        sa.CheckConstraint(f"length(after) BETWEEN 1 AND 11 AND after NOT GLOB '*[^0-9.]*' AND {no_nul('after')}",
                           name="after_an_amount"),
        one_of("state", *CHANGE_STATES),
        sa.CheckConstraint("typeof(kept) = 'integer' AND kept IN (0, 1)", name="kept_a_flag"),
        sa.CheckConstraint("kept = 0 OR state = 'undone'", name="kept_by_an_undo"),
        a_time("planned_at"), a_time("sent_at"), a_time("done_at"), a_time("undone_at"),
    )  # fmt: skip
    op.create_table(
        "jobs",
        column("id", sa.String()), column("kind", sa.String()), column("about", sa.String()),
        column("asked_at", sa.DateTime()), column("started_at", sa.DateTime(), True),
        column("ended_at", sa.DateTime(), True), column("state", sa.String()), column("outcome", sa.String(), True),
        column("total", sa.Integer()), column("done", sa.Integer()), column("kept", sa.Integer()),
        sa.PrimaryKeyConstraint("id"),
        an_id("id"), one_of("kind", *JOB_KINDS), an_id("about"),
        sa.CheckConstraint(f"kind != 'undo_day' OR about GLOB '{DAY}'", name="a_day_for_a_day"),
        a_time("asked_at"), a_time("started_at"), a_time("ended_at"),
        one_of("state", *JOB_STATES), name("outcome"),
        sa.CheckConstraint("(state IN ('waiting', 'running')) = (ended_at IS NULL)", name="ended_when_over"),
        sa.CheckConstraint("state = 'waiting' OR started_at IS NOT NULL", name="started_unless_waiting"),
        count("total"), count("done"), count("kept"),
    )  # fmt: skip
    op.create_index("jobs_by_state", "jobs", ["state", "asked_at"])


def downgrade() -> None:
    op.drop_index("jobs_by_state", "jobs")
    op.drop_table("jobs")
    op.drop_table("changes")
    op.drop_index("approvals_by_proposal", "approvals")
    op.drop_table("approvals")
    op.drop_index("proposals_by_state", "proposals")
    op.drop_table("proposals")
