"""Remembers model responses in llm_cache, so repeating a run costs nothing and an
interrupted one continues where it stopped.

Keys don't depend on the machine: eval tenants have fixed IDs. That lets the embeddings be
exported to a file for CI, which then needs no API key.
"""

import base64
import gzip
import json
import struct
from collections.abc import Sequence
from dataclasses import asdict
from pathlib import Path
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.db.models import EMBEDDING_DIMENSIONS, LlmCache
from app.evals.config import digest
from app.providers.llm import EMBED_BATCH_SIZE, Generation, LLMClient, LLMError

# Half precision: a quarter of the size, and far more exact than search needs.
_VECTOR = struct.Struct(f"<{EMBEDDING_DIMENSIONS}e")


class OfflineLLM:
    """Stands in for the real model when there is no API key."""

    def _fail(self, *_: Any, **__: Any) -> Any:
        raise LLMError(
            "a model response is not in the cache, and GEMINI_API_KEY is not set. In CI this "
            "means the search settings, corpus, or questions changed: run "
            "`./rag-eval run evals/configs/baseline.yaml`, then `./rag-eval cache-export`, "
            "and commit the cache file."
        )

    embed_documents = embed_query = generate_json = _fail


class CachedLLM:
    """Commits after every response, so nothing paid for is lost."""

    def __init__(self, session: Session, tenant_id: UUID, llm: LLMClient) -> None:
        self._session = session
        self._tenant_id = tenant_id
        self._llm = llm
        self.used: set[str] = set()

    def embed_documents(self, model: str, texts: Sequence[str], *, title: str) -> list[list[float]]:
        keys = [self._key("document", model, title, text) for text in texts]
        stored = self._read(keys)
        by_key = dict(zip(keys, texts, strict=True))
        items = [(key, text) for key, text in by_key.items() if key not in stored]
        for start in range(0, len(items), EMBED_BATCH_SIZE):
            batch = items[start : start + EMBED_BATCH_SIZE]
            vectors = self._llm.embed_documents(model, [text for _, text in batch], title=title)
            self._write({key: _pack(v) for (key, _), v in zip(batch, vectors, strict=True)})
        if items:
            stored = self._read(keys)
        return [_unpack(stored[key]) for key in keys]

    def embed_query(self, model: str, text: str) -> list[float]:
        key = self._key("query", model, text)
        if key not in (stored := self._read([key])):
            self._write({key: _pack(self._llm.embed_query(model, text))})
            stored = self._read([key])
        return _unpack(stored[key])

    def generate_json(
        self, model: str, *, system: str, prompt: str, schema: dict[str, Any]
    ) -> Generation:
        key = self._key("generate", model, system, prompt, schema)
        if key not in (stored := self._read([key])):
            generation = self._llm.generate_json(model, system=system, prompt=prompt, schema=schema)
            self._write({key: asdict(generation)})
            return generation
        return Generation(**stored[key])

    def _key(self, *parts: Any) -> str:
        return digest([str(self._tenant_id), *parts])

    def _read(self, keys: Sequence[str]) -> dict[str, dict[str, Any]]:
        self.used.update(keys)
        rows = self._session.execute(
            select(LlmCache.cache_key, LlmCache.response).where(LlmCache.cache_key.in_(keys))
        )
        found = {key: response for key, response in rows}
        self._session.commit()  # don't hold a connection during the model call
        return found

    def _write(self, entries: dict[str, dict[str, Any]]) -> None:
        _store(self._session, self._tenant_id, entries)


def _store(session: Session, tenant_id: UUID, entries: dict[str, dict[str, Any]]) -> None:
    if entries:
        rows = [{"cache_key": k, "tenant_id": tenant_id, "response": r} for k, r in entries.items()]
        session.execute(insert(LlmCache).values(rows).on_conflict_do_nothing())
    session.commit()


def _pack(vector: Sequence[float]) -> dict[str, str]:
    return {"vector": base64.b64encode(_VECTOR.pack(*vector)).decode()}


def _unpack(response: dict[str, str]) -> list[float]:
    return list(_VECTOR.unpack(base64.b64decode(response["vector"])))


def export_embeddings(session: Session, keys: set[str], path: Path) -> int:
    rows = session.execute(
        select(LlmCache.cache_key, LlmCache.response["vector"].astext)
        .where(LlmCache.cache_key.in_(keys), LlmCache.response.has_key("vector"))
        .order_by(LlmCache.cache_key)
    ).all()
    path.parent.mkdir(exist_ok=True)
    content = "".join(json.dumps([key, vector]) + "\n" for key, vector in rows)
    # mtime=0: the same content always gives the same file, so git shows no false changes.
    path.write_bytes(gzip.compress(content.encode(), mtime=0))
    return len(rows)


def import_embeddings(session: Session, tenant_id: UUID, path: Path) -> int:
    lines = gzip.decompress(path.read_bytes()).decode().splitlines()
    entries = {key: {"vector": vector} for key, vector in map(json.loads, lines)}
    _store(session, tenant_id, entries)
    return len(entries)
