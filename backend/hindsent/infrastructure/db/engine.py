"""Opens a SQLite file, and stores times in UTC."""

from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import DateTime, Engine, create_engine, event
from sqlalchemy.types import TypeDecorator


class UtcTime(TypeDecorator):
    """SQLite keeps no time zone. This refuses a time without one, and always gives back UTC."""

    impl = DateTime
    cache_ok = True

    def process_bind_param(self, value: datetime | None, dialect):
        if value is None:
            return None
        if value.tzinfo is None:
            raise ValueError("a time without a time zone")
        return value.astimezone(UTC).replace(tzinfo=None)

    def process_result_value(self, value: datetime | None, dialect):
        return value and value.replace(tzinfo=UTC)


def open_db(path: Path, *, read_only: bool = False) -> Engine:
    """`read_only` is enforced by SQLite itself, and never creates the file."""
    mode = "ro" if read_only else "rwc"
    # Without `hide_parameters`, a failed query prints the mail it carried into the log.
    engine = create_engine(f"sqlite:///{path.resolve().as_uri()}?mode={mode}&uri=true", hide_parameters=True)

    @event.listens_for(engine, "connect")
    def check_links(connection, _):
        connection.execute("PRAGMA foreign_keys = ON")

    return engine
