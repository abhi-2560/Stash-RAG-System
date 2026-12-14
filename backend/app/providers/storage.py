"""File storage. Paths are relative and always start with the tenant ID."""

import os
import shutil
from functools import lru_cache
from pathlib import Path
from typing import Protocol
from uuid import UUID, uuid4

from app.config import get_settings


def tenant_dir(tenant_id: UUID) -> str:
    return str(tenant_id)


def document_dir(tenant_id: UUID, document_id: UUID) -> str:
    return f"{tenant_dir(tenant_id)}/docs/{document_id}"


class Storage(Protocol):
    def write(self, path: str, data: bytes) -> None: ...

    def read(self, path: str) -> bytes: ...

    def delete_dir(self, path: str) -> None:
        """Deleting something that doesn't exist is fine."""
        ...


class LocalStorage:
    def __init__(self, root: Path) -> None:
        self._root = root.resolve()

    def _resolve(self, path: str) -> Path:
        full = (self._root / path).resolve()
        if full == self._root or not full.is_relative_to(self._root):
            raise ValueError(f"path is outside the storage folder: {path}")
        return full

    def write(self, path: str, data: bytes) -> None:
        target = self._resolve(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        # Rename into place, so readers never see half a file.
        temporary = target.with_name(f".{target.name}.{uuid4().hex}")
        temporary.write_bytes(data)
        os.replace(temporary, target)

    def read(self, path: str) -> bytes:
        return self._resolve(path).read_bytes()

    def delete_dir(self, path: str) -> None:
        shutil.rmtree(self._resolve(path), ignore_errors=True)


@lru_cache
def get_storage() -> Storage:
    return LocalStorage(get_settings().data_dir)
