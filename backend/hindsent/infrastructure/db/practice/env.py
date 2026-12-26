"""Run by Alembic, always with a connection from migrate.py."""

from alembic import context

from hindsent.infrastructure.db.practice.tables import Base

# SQLite can't change most of a table in place, so Alembic copies it ("batch").
context.configure(
    connection=context.config.attributes["connection"], target_metadata=Base.metadata, render_as_batch=True
)
with context.begin_transaction():
    context.run_migrations()
