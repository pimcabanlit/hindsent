"""Every setting in one place. None of them is a secret: keys live in Fly's connectors."""

from functools import lru_cache
from pathlib import Path
from typing import Literal, NamedTuple

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="HINDSENT_", extra="ignore")

    data_dir: Path = ROOT / "data"  # git-ignored
    site_dir: Path = ROOT / "frontend" / "out"  # written by `npm run build`, git-ignored
    page_size_max: int = Field(100, ge=50)  # the page asks for 50 at a time
    public_copy: Path | None = (
        None  # its public copy as made each morning, served at /try/ in place of the built one
    )

    @property
    def practice_db(self) -> Path:
        return self.data_dir / "practice.db"


class Price(NamedTuple):
    """Dollars per million tokens."""

    new: float
    saved: float  # writing to the cache, for five minutes
    cached: float
    out: float


# From Anthropic's own guide (docs/build-plan.md, Budget)
PRICES = {
    "claude-opus-5-6": Price(4, 5, 0.20, 20),
    "claude-sonnet-5-6": Price(2, 2.50, 0.10, 10),
    "claude-haiku-5-5": Price(0.10, 0.125, 0.01, 0.50),
}
LONG_PROMPT = 100_000  # tokens. Over this, Haiku costs five times as much
LONG_PRICES = {"claude-haiku-5-5": Price(0.50, 0.625, 0.05, 2.50)}


def price_of(model: str, prompt_tokens: int) -> Price:
    if prompt_tokens > LONG_PROMPT and model in LONG_PRICES:
        return LONG_PRICES[model]
    return PRICES[model]


class ModelSettings(BaseSettings):
    """Which model Fleur thinks with, and where one attempt has to stop. Set on the rehearsal Sprite."""

    model_config = SettingsConfigDict(env_prefix="HINDSENT_MODEL_", extra="ignore")

    connector: str = Field("", pattern=r"^[A-Za-z0-9_-]*$")  # Fly's ID for the Claude connector. Not a secret
    name: Literal["claude-opus-5-6", "claude-sonnet-5-6", "claude-haiku-5-5"] = "claude-opus-5-6"
    effort: Literal["low", "medium", "high", "xhigh", "max"] = "medium"
    steps_max: int = Field(30, ge=1, le=100)  # answers from Claude in one attempt
    prompt_tokens_max: int = Field(200_000, ge=1_000, le=900_000)  # how long the conversation may grow
    answer_tokens_max: int = Field(32_000, ge=2_000, le=64_000)  # its thinking counts too
    result_chars_max: int = Field(20_000, ge=1_000)  # one tool result
    dollars_max: float = Field(2.0, gt=0, le=10)  # one attempt
    seconds_max: int = Field(1_200, ge=10)  # one attempt


class LimitSettings(BaseSettings):
    """What her own work may spend on Claude in a Manila day and in any hour, and how many calls it may make to
    Composio (Gmail and Sheets) and to Pinecone in a Manila day (architecture.md, Limits; build plan, Phase 8, task 4).
    Read from the environment only, never from a run's settings file, so her site, her daily run and the commands
    that spend all work under the same numbers. First values, changed only in a PR that says so. None is a secret."""

    model_config = SettingsConfigDict(env_prefix="HINDSENT_LIMITS_", extra="ignore")

    dollars_a_day: float = Field(5.0, gt=0, le=20)  # on Claude, counted from the diary's task lines
    dollars_an_hour: float = Field(
        4.0, gt=0, le=20
    )  # the same, in the last 60 minutes: two whole tasks at most
    composio_a_day: int = Field(300, ge=10, le=10_000)  # Composio's free plan has 10,000 a month
    pinecone_a_day: int = Field(300, ge=10, le=10_000)
    agentmail_a_day: int = Field(300, ge=10, le=10_000)  # her own inbox, where the owner forwards receipts


@lru_cache
def settings() -> Settings:
    return Settings()
