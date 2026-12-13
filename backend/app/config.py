from functools import lru_cache
from pathlib import Path

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    """Read from environment variables, then from the repo-root .env file."""

    model_config = SettingsConfigDict(env_file=REPO_ROOT / ".env", extra="ignore")

    # Plain libpq URL. Procrastinate uses it as is; SQLAlchemy uses sqlalchemy_url().
    database_url: str

    @field_validator("database_url")
    @classmethod
    def _require_plain_postgres_url(cls, value: str) -> str:
        if not value.startswith("postgresql://"):
            raise ValueError("DATABASE_URL must start with postgresql://")
        return value


def sqlalchemy_url(database_url: str) -> str:
    """Select the psycopg 3 driver, which SQLAlchemy needs named in the URL."""
    return database_url.replace("postgresql://", "postgresql+psycopg://", 1)


@lru_cache
def get_settings() -> Settings:
    return Settings()
