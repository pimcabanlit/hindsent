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
    "claude-opus-5-5": Price(4, 5, 0.20, 20),  # what the API falls back to
    "claude-opus-5": Price(5, 6.25, 0.50, 25),
    "claude-opus-4-8": Price(5, 6.25, 0.50, 25),
    "claude-sonnet-5-6": Price(2, 2.50, 0.10, 10),
    "claude-sonnet-5-5": Price(2, 2.50, 0.10, 10),
    "claude-haiku-5-5": Price(0.10, 0.125, 0.01, 0.50),
}
LONG_PROMPT = 100_000  # tokens. Over this, Haiku costs five times as much
LONG_PRICES = {"claude-haiku-5-5": Price(0.50, 0.625, 0.05, 2.50)}


def price_of(model: str, prompt_tokens: int) -> Price:
    """An unknown model gets the highest price, so that a limit on spending stops early and never late."""
    if prompt_tokens > LONG_PROMPT and model in LONG_PRICES:
        return LONG_PRICES[model]
    return PRICES.get(model) or max(PRICES.values(), key=lambda p: p.out)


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


@lru_cache
def settings() -> Settings:
    return Settings()
