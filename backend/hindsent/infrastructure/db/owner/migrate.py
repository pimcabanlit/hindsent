"""Where owner.db sits, and how it is brought up to date. Both live here, not in core/settings.py or db/migrate.py, so
that the layers test can keep them away from code the public site or the rehearsal loads (tests/test_layers.py)."""

from pathlib import Path

from ..migrate import upgrade

FOLDER, FILE = "owner", "owner.db"


def owner_db(data_dir: Path) -> Path:
    """In a folder of its own beside practice.db, which the public site has to read."""
    return data_dir / FOLDER / FILE


def upgrade_owner(path: Path) -> None:
    """Only the user that runs this can open the folder or the file, SQLite's own -wal and -journal files included."""
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    path.parent.chmod(0o700)  # mkdir leaves a folder that was already there as it was
    upgrade(path, Path(__file__).parent)
    path.chmod(0o600)
