"""Brings a database up to date. Tables change only through the files in each database's `versions` folder."""

from pathlib import Path

from alembic import command
from alembic.config import Config

from .engine import open_db


def upgrade_practice(path: Path) -> None:
    upgrade(path, Path(__file__).with_name("practice"))


def upgrade(path: Path, folder: Path) -> None:
    """The database at `path`, brought up to the newest file in `folder`/versions. owner.db's own call is in
    db/owner/migrate.py, which the layers test keeps the public site and the rehearsal from importing."""
    path.parent.mkdir(parents=True, exist_ok=True)
    config = Config()
    config.set_main_option("script_location", str(folder).replace("%", "%%"))
    engine = open_db(path)
    with engine.begin() as connection:
        config.attributes["connection"] = connection
        command.upgrade(config, "head")
    engine.dispose()
