"""Checks on uploaded files, before anything is stored."""

import io
import zipfile
from pathlib import PurePath

MAX_UPLOAD_BYTES = 25 * 1024 * 1024
MAX_UNPACKED_BYTES = 250 * 1024 * 1024
TITLE_LENGTH = 200

DOC_TYPES = {
    ".pdf": "pdf",
    ".docx": "docx",
    ".html": "html",
    ".htm": "html",
    ".md": "md",
    ".markdown": "md",
}


class InvalidUpload(Exception):
    """The message is shown to the user."""


def check_upload(filename: str, data: bytes) -> tuple[str, str]:
    """Return (title, doc_type). The filename is only used for these, never as a path."""
    name = PurePath(filename.replace("\\", "/")).name
    doc_type = DOC_TYPES.get(PurePath(name).suffix.lower())
    if doc_type is None:
        raise InvalidUpload("Only PDF, DOCX, HTML, and Markdown files are supported.")
    if not data:
        raise InvalidUpload("The file is empty.")
    if len(data) > MAX_UPLOAD_BYTES:
        raise InvalidUpload(f"The file is larger than {MAX_UPLOAD_BYTES // 2**20} MB.")
    if not _content_matches(data, doc_type):
        raise InvalidUpload(f"The content of this file is not valid {doc_type.upper()}.")
    title = "".join(c for c in PurePath(name).stem if c.isprintable()).strip()
    return title[:TITLE_LENGTH] or "Untitled", doc_type


def _content_matches(data: bytes, doc_type: str) -> bool:
    if doc_type == "pdf":
        return b"%PDF-" in data[:1024]
    if doc_type == "docx":
        return _is_docx(data)
    try:
        return "\x00" not in data.decode("utf-8")
    except UnicodeDecodeError:
        return False


def _is_docx(data: bytes) -> bool:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            entries = archive.infolist()
    except zipfile.BadZipFile:
        return False
    # A small zip can unpack to something enormous.
    if sum(entry.file_size for entry in entries) > MAX_UNPACKED_BYTES:
        raise InvalidUpload("The file is too large once unpacked.")
    return any(entry.filename == "word/document.xml" for entry in entries)
