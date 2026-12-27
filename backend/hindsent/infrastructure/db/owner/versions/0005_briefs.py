"""The 8 AM note (build plan, Phase 4, task 5): `briefs`, one morning's note as fixed fields, and
`push_subscriptions`, the phones signed up for it. The rules are copied here as they were on Dec 27, so a later change
to tables.py can't change this step.

The sheet map (Phase 4, task 7) is written at the same time as 0006; whichever merges second points its
`down_revision` at the other."""

import sqlalchemy as sa
from alembic import op

revision = "0005"
down_revision = "0004"

SHORT = 80
NAME = 40
TIME = "[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9] [0-9][0-9]:[0-9][0-9]:[0-9][0-9].[0-9][0-9][0-9][0-9][0-9][0-9]"
DAY = "[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]"
TROUBLE = ("mail", "sheets", "planner", "thinking", "log", "other", "no_start", "no_run")
PUSH_HOST = "web.push.apple.com"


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


def whole(column):
    return sa.CheckConstraint(f"{column} IS NULL OR typeof({column}) = 'integer'", name=f"{column}_whole")


def a_time(column):
    return sa.CheckConstraint(f"{column} GLOB '{TIME}' AND {no_nul(column)}", name=f"{column}_a_time")


def a_day(column):
    return sa.CheckConstraint(f"{column} GLOB '{DAY}' AND {no_nul(column)}", name=f"{column}_a_day")


def column(column, kind, nullable=False):
    return sa.Column(column, kind, nullable=nullable)


def upgrade() -> None:
    op.create_table(
        "briefs",
        column("day", sa.Date()), column("made_at", sa.DateTime()), column("job_id", sa.String(), True),
        column("outcome", sa.String()), column("trouble", sa.String(), True), column("logged", sa.Integer()),
        column("logged_pesos", sa.Integer()), column("not_logged", sa.Integer()),
        column("looked_ahead", sa.Integer()), column("coming", sa.Integer()), column("asks", sa.Integer()),
        column("nudge_days", sa.Integer(), True), column("items", sa.Text()), column("state", sa.String()),
        column("sent_at", sa.DateTime(), True), column("pushed", sa.Integer()), column("push_failed", sa.Integer()),
        sa.PrimaryKeyConstraint("day"),
        a_day("day"), an_id("job_id"), name("outcome"), one_of("trouble", *TROUBLE),
        count("logged"), whole("logged_pesos"), count("not_logged"), count("coming"), count("asks"),
        sa.CheckConstraint("nudge_days IS NULL OR (typeof(nudge_days) = 'integer' AND nudge_days >= 0)",
                           name="nudge_days_a_count"),
        sa.CheckConstraint("typeof(looked_ahead) = 'integer' AND looked_ahead IN (0, 1)", name="looked_ahead_a_flag"),
        sa.CheckConstraint(
            "json_valid(items) AND json_type(items) = 'object' AND length(items) <= 4000 AND instr(items, char(0)) = 0",
            name="items_capped",
        ),
        one_of("state", "made", "sending", "sent"),
        count("pushed"), count("push_failed"),
        a_time("made_at"), a_time("sent_at"),
    )  # fmt: skip
    op.create_table(
        "push_subscriptions",
        column("id", sa.String()), column("endpoint", sa.String()), column("p256dh", sa.String()),
        column("auth", sa.String()), column("added_at", sa.DateTime()), column("state", sa.String()),
        column("sent_at", sa.DateTime(), True), column("last_status", sa.Integer(), True),
        sa.PrimaryKeyConstraint("id"),
        an_id("id"),
        sa.CheckConstraint(
            f"length(endpoint) BETWEEN 30 AND 1024 AND endpoint GLOB 'https://{PUSH_HOST}/*'"
            " AND endpoint NOT GLOB '*[^A-Za-z0-9_.~:/?#@!$&()*+,;=%-]*' AND instr(endpoint, char(0)) = 0",
            name="endpoint_is_apples",
        ),
        sa.CheckConstraint("length(p256dh) = 87 AND p256dh NOT GLOB '*[^A-Za-z0-9_-]*'", name="p256dh_a_key"),
        sa.CheckConstraint("length(auth) = 22 AND auth NOT GLOB '*[^A-Za-z0-9_-]*'", name="auth_a_key"),
        sa.UniqueConstraint("endpoint", name="each_phone_once"),
        one_of("state", "active", "gone", "replaced"),
        sa.CheckConstraint(
            "last_status IS NULL OR (typeof(last_status) = 'integer' AND last_status BETWEEN 0 AND 999)",
            name="last_status_a_status",
        ),
        a_time("added_at"), a_time("sent_at"),
    )  # fmt: skip


def downgrade() -> None:
    op.drop_table("push_subscriptions")
    op.drop_table("briefs")
