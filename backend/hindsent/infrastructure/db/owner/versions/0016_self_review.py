"""Her weekly self-review (build plan, Phase 7, task 4): `reviews`, each week reviewed once; `review_issues`, the
repeated failures it found, each with one fix of a fixed kind and the fingerprint the owner's yes must match;
`review_links`, the corrections, expenses and trace lines each rests on, by ID; and `shop_rules`, the fixes the owner
accepted that put a shop on a line. A shop and a line capped as a title, no other text. The rules are copied here as
they were on Dec 28, so a later change to tables.py can't change this step.

It follows how each month ended's 0015."""

import sqlalchemy as sa
from alembic import op

revision = "0016"
down_revision = "0015"

SHORT = 80
TIME = "[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9] [0-9][0-9]:[0-9][0-9]:[0-9][0-9].[0-9][0-9][0-9][0-9][0-9][0-9]"
DAY = "[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]"
ISSUE_KINDS = ("shop_line", "tool_refused", "task_fault", "run_fault")
ISSUE_FIXES = ("shop_rule", "check_connector", "check_task", "check_step")
ISSUE_STATES = ("waiting", "accepted", "declined", "undone")
ISSUE_LINKS = ("correction", "expense", "diary")
ISSUES_KEPT = 20


def no_nul(column):
    return f"instr({column}, char(0)) = 0"


def an_id(column):
    return sa.CheckConstraint(
        f"length({column}) BETWEEN 1 AND {SHORT} AND {column} NOT GLOB '*[^A-Za-z0-9_.:!#-]*' AND {no_nul(column)}",
        name=f"{column}_is_an_id",
    )


def capped(column, most):
    return sa.CheckConstraint(f"length({column}) <= {most} AND {no_nul(column)}", name=f"{column}_capped")


def one_of(column, *values):
    return sa.CheckConstraint(f"{column} IN ({', '.join(repr(v) for v in values)})", name=f"{column}_known")


def a_time(column):
    return sa.CheckConstraint(f"{column} GLOB '{TIME}' AND {no_nul(column)}", name=f"{column}_a_time")


def a_day(column):
    return sa.CheckConstraint(f"{column} GLOB '{DAY}' AND {no_nul(column)}", name=f"{column}_a_day")


def count(column):
    return sa.CheckConstraint(f"typeof({column}) = 'integer' AND {column} >= 0", name=f"{column}_a_count")


def upgrade() -> None:
    op.create_table(
        "reviews",
        sa.Column("week", sa.Date(), nullable=False), sa.Column("outcome", sa.String(), nullable=False),
        sa.Column("lines", sa.Integer(), nullable=False), sa.Column("corrections", sa.Integer(), nullable=False),
        sa.Column("issues", sa.Integer(), nullable=False), sa.Column("issues_cut", sa.Integer(), nullable=False),
        sa.Column("answered", sa.Integer(), nullable=False), sa.Column("job_id", sa.String(), nullable=True),
        sa.Column("reviewed_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("week"),
        a_day("week"), one_of("outcome", "done", "couldnt_finish"), count("lines"), count("corrections"),
        sa.CheckConstraint(f"typeof(issues) = 'integer' AND issues BETWEEN 0 AND {ISSUES_KEPT}", name="issues_kept"),
        count("issues_cut"), count("answered"),
        sa.CheckConstraint("outcome = 'done' OR issues = 0", name="no_issues_unless_done"),
        an_id("job_id"), a_time("reviewed_at"),
    )  # fmt: skip
    op.create_table(
        "review_issues",
        sa.Column("id", sa.String(), nullable=False), sa.Column("week", sa.Date(), nullable=False),
        sa.Column("kind", sa.String(), nullable=False), sa.Column("key", sa.String(), nullable=False),
        sa.Column("shop", sa.String(), nullable=True), sa.Column("line", sa.String(), nullable=True),
        sa.Column("was", sa.String(), nullable=True), sa.Column("times", sa.Integer(), nullable=False),
        sa.Column("runs", sa.Integer(), nullable=False), sa.Column("again", sa.Integer(), nullable=False),
        sa.Column("links_cut", sa.Integer(), nullable=False), sa.Column("first_at", sa.DateTime(), nullable=False),
        sa.Column("last_at", sa.DateTime(), nullable=False), sa.Column("fix", sa.String(), nullable=False),
        sa.Column("fingerprint", sa.String(), nullable=False), sa.Column("state", sa.String(), nullable=False),
        sa.Column("answered_at", sa.DateTime(), nullable=True), sa.Column("job_id", sa.String(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        an_id("id"), a_day("week"), one_of("kind", *ISSUE_KINDS),
        capped("key", SHORT), sa.CheckConstraint("length(key) >= 1", name="key_named"),
        capped("shop", SHORT), capped("line", SHORT), capped("was", SHORT),
        sa.CheckConstraint("(kind = 'shop_line') = (shop IS NOT NULL AND line IS NOT NULL)",
                           name="a_shop_and_its_line"),
        sa.CheckConstraint("kind = 'shop_line' OR was IS NULL", name="was_only_for_a_shop"),
        sa.CheckConstraint("typeof(times) = 'integer' AND times >= 2", name="repeated"), count("runs"),
        count("again"), count("links_cut"), a_time("first_at"), a_time("last_at"),
        sa.CheckConstraint("first_at <= last_at", name="first_seen_first"),
        one_of("fix", *ISSUE_FIXES),
        sa.CheckConstraint(
            "(kind = 'shop_line' AND fix = 'shop_rule') OR (kind = 'tool_refused' AND fix = 'check_connector')"
            " OR (kind = 'task_fault' AND fix = 'check_task') OR (kind = 'run_fault' AND fix = 'check_step')",
            name="its_kinds_fix",
        ),
        sa.CheckConstraint(
            "typeof(fingerprint) = 'text' AND length(fingerprint) = 64 AND fingerprint NOT GLOB '*[^0-9a-f]*'",
            name="fingerprint_a_hash",
        ),
        one_of("state", *ISSUE_STATES), a_time("answered_at"),
        sa.CheckConstraint("(state = 'waiting') = (answered_at IS NULL)", name="answered_when_not_waiting"),
        sa.CheckConstraint("state != 'undone' OR fix = 'shop_rule'", name="only_a_rule_is_undone"),
        an_id("job_id"),
    )  # fmt: skip
    op.create_index("review_issues_by_week", "review_issues", ["week"])
    op.create_table(
        "review_links",
        sa.Column("issue_id", sa.String(), nullable=False), sa.Column("kind", sa.String(), nullable=False),
        sa.Column("ref", sa.String(), nullable=False),
        sa.PrimaryKeyConstraint("issue_id", "kind", "ref"),
        an_id("issue_id"), one_of("kind", *ISSUE_LINKS), an_id("ref"),
    )  # fmt: skip
    op.create_table(
        "shop_rules",
        sa.Column("key", sa.String(), nullable=False), sa.Column("shop", sa.String(), nullable=False),
        sa.Column("line", sa.String(), nullable=False), sa.Column("issue_id", sa.String(), nullable=False),
        sa.Column("made_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("key"),
        capped("key", SHORT), sa.CheckConstraint("length(key) >= 1", name="key_named"),
        sa.CheckConstraint("key NOT GLOB '*[ .,-]*'", name="key_squashed"),
        capped("shop", SHORT), sa.CheckConstraint("length(shop) >= 1", name="shop_named"),
        capped("line", SHORT), sa.CheckConstraint("length(line) >= 1", name="line_named"),
        an_id("issue_id"), a_time("made_at"),
    )  # fmt: skip


def downgrade() -> None:
    op.drop_table("shop_rules")
    op.drop_table("review_links")
    op.drop_index("review_issues_by_week", "review_issues")
    op.drop_table("review_issues")
    op.drop_table("reviews")
