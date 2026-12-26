"""The dates of the history test (docs/history-test.md, Periods)."""

from dataclasses import dataclass
from datetime import datetime, timedelta

from .cutcopy import HOME

WINDOW = timedelta(days=90)


@dataclass(frozen=True)
class Period:
    name: str
    cutoff: datetime

    @property
    def ends(self) -> datetime:
        """The first moment that no longer counts."""
        return self.cutoff + WINDOW


LEARNING = (
    Period("learn1", datetime(2025, 12, 1, tzinfo=HOME)),
    Period("learn2", datetime(2026, 3, 1, tzinfo=HOME)),
    Period("learn3", datetime(2026, 5, 30, tzinfo=HOME)),
)
FINAL = Period("final", datetime(2026, 9, 1, tzinfo=HOME))
PRESENT = datetime(2026, 12, 1, tzinfo=HOME)
PERIODS = (*LEARNING, FINAL)
