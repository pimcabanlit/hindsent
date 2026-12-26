"""Every setting in one place. None of them is a secret: keys live in Fly's connectors."""

from functools import lru_cache
from pathlib import Path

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


@lru_cache
def settings() -> Settings:
    return Settings()
