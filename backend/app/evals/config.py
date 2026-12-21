"""Experiment settings. Anything a YAML file leaves out is what the app itself uses, so
baseline.yaml always measures the app as it ships."""

import hashlib
import json
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.config import DEFAULT_ANSWER_MODEL, REPO_ROOT, get_settings
from app.documents.chunking import CHUNKER
from app.documents.indexes import DEFAULTS
from app.evals.judge import JUDGE_VERSION
from app.rag.prompt import PROMPT_VERSION
from app.rag.service import TOP_K

EVALS_DIR = REPO_ROOT / "evals"


class ExperimentConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    name: str = Field(pattern=r"^[a-z0-9][a-z0-9-]*$")
    dataset: str = "kubernetes-v1"
    chunker: str = DEFAULTS["chunker"]
    chunk_size: int = Field(default=DEFAULTS["chunk_size"], ge=100)
    overlap: int = Field(default=DEFAULTS["overlap"], ge=0)
    embed_model: str = DEFAULTS["embed_model"]
    top_k: int = Field(default=TOP_K, ge=1, le=40)
    search: Literal["vector", "hybrid"] = Field(default_factory=lambda: get_settings().search_mode)
    answer_model: str = DEFAULT_ANSWER_MODEL
    # Not a stronger model: gemini-3.6-flash allows 20 free requests a day, a run needs ~42.
    judge_model: str = "gemini-3.1-flash-lite"
    # Recorded, not chosen: they follow the code.
    prompt_version: str = PROMPT_VERSION
    judge_version: str = JUDGE_VERSION

    @field_validator("chunker")
    @classmethod
    def _known_chunker(cls, value: str) -> str:
        if value != CHUNKER:
            raise ValueError(f"only {CHUNKER} exists")
        return value

    @property
    def hash(self) -> str:
        """Identical settings have identical hashes, whatever the experiment is called."""
        return digest(self.model_dump(exclude={"name"}))


def load_config(path: Path) -> ExperimentConfig:
    return ExperimentConfig.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")) or {})


def digest(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()[:16]
