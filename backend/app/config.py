import base64
import binascii
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_ANSWER_MODEL = "gemini-3.5-flash-lite"


class Settings(BaseSettings):
    """Read from environment variables, then from the repo-root .env file."""

    model_config = SettingsConfigDict(
        env_file=REPO_ROOT / ".env", extra="ignore", hide_input_in_errors=True
    )

    # Plain libpq URL. Procrastinate uses it as is; SQLAlchemy uses sqlalchemy_url().
    database_url: str
    # Uploaded files and their extracted text.
    data_dir: Path = REPO_ROOT / "data"
    # Comma-separated addresses the frontend is served from. Browsers may call the API from
    # these only, and Clerk tokens issued to other sites are rejected. Invitation emails link
    # to the first one.
    frontend_origins: str = "http://localhost:3001"
    # List prices in US dollars per million tokens, (input, output), for the usage report.
    # From https://ai.google.dev/gemini-api/docs/pricing, read 2026-12-19. Output includes
    # thinking. Set MODEL_PRICES to JSON to change them; past usage keeps its cost.
    model_prices: dict[str, tuple[float, float]] = {
        "gemini-3.5-flash-lite": (0.30, 2.50),
        "gemini-embedding-001": (0.15, 0.0),
    }
    # How questions find chunks: "vector" (by meaning) or "hybrid" (by meaning and by words,
    # merged). See docs/hybrid-search.md.
    search_mode: Literal["vector", "hybrid"] = "vector"

    @field_validator("database_url")
    @classmethod
    def _require_plain_postgres_url(cls, value: str) -> str:
        if not value.startswith("postgresql://"):
            raise ValueError("DATABASE_URL must start with postgresql://")
        return value

    @property
    def allowed_origins(self) -> frozenset[str]:
        origins = (origin.strip().rstrip("/") for origin in self.frontend_origins.split(","))
        return frozenset(origin for origin in origins if origin)

    @property
    def app_url(self) -> str:
        """Where people open the app: the first of FRONTEND_ORIGINS."""
        return self.frontend_origins.split(",")[0].strip().rstrip("/")


def sqlalchemy_url(database_url: str) -> str:
    """Select the psycopg 3 driver, which SQLAlchemy needs named in the URL."""
    return database_url.replace("postgresql://", "postgresql+psycopg://", 1)


class ClerkSettings(BaseSettings):
    """Only the API needs these, so migrations and the worker run without them."""

    model_config = SettingsConfigDict(
        env_file=REPO_ROOT / ".env", extra="ignore", hide_input_in_errors=True
    )

    clerk_secret_key: SecretStr
    # Shared with the Next.js frontend, hence the prefix.
    publishable_key: str = Field(validation_alias="NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY")

    @field_validator("clerk_secret_key")
    @classmethod
    def _check_secret_key(cls, value: SecretStr) -> SecretStr:
        if not value.get_secret_value().startswith("sk_"):
            raise ValueError("CLERK_SECRET_KEY must start with sk_")
        return value

    @field_validator("publishable_key")
    @classmethod
    def _check_publishable_key(cls, value: str) -> str:
        _frontend_api_host(value)
        return value

    @property
    def issuer(self) -> str:
        """Clerk's Frontend API URL, which is also the `iss` claim of its tokens."""
        return f"https://{_frontend_api_host(self.publishable_key)}"


class GeminiSettings(BaseSettings):
    """Needed by the API (questions) and the worker (embeddings)."""

    model_config = SettingsConfigDict(
        env_file=REPO_ROOT / ".env", extra="ignore", hide_input_in_errors=True
    )

    gemini_api_key: SecretStr = Field(min_length=1)
    answer_model: str = DEFAULT_ANSWER_MODEL
    # Browser and load tests point this at tests/fake_gemini.py.
    gemini_base_url: str = "https://generativelanguage.googleapis.com/v1beta"


def _frontend_api_host(publishable_key: str) -> str:
    """Publishable keys look like pk_test_<base64 of "host$">."""
    error = ValueError("NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY is not a valid Clerk publishable key")
    prefix, _, encoded = publishable_key.rpartition("_")
    if prefix not in ("pk_test", "pk_live"):
        raise error
    try:
        padded = encoded + "=" * (-len(encoded) % 4)
        host = base64.b64decode(padded, validate=True).decode("ascii")
    except (binascii.Error, UnicodeDecodeError):
        raise error from None
    if not host.endswith("$") or "." not in host or "/" in host:
        raise error
    return host.removesuffix("$")


@lru_cache
def get_settings() -> Settings:
    return Settings()


@lru_cache
def get_clerk_settings() -> ClerkSettings:
    return ClerkSettings()


@lru_cache
def get_gemini_settings() -> GeminiSettings:
    return GeminiSettings()
