"""Turn an uploaded file into plain Markdown text, remembering where each page starts."""

import io
import logging
from bisect import bisect_right
from dataclasses import dataclass
from functools import lru_cache
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from docling.document_converter import DocumentConverter

logger = logging.getLogger(__name__)

PAGE_SEPARATOR = "\n\n"
PDF_TIMEOUT_SECONDS = 15 * 60


class UnreadableDocument(Exception):
    """The file can't be processed. The message is shown to the user."""


@dataclass(frozen=True)
class ParsedDocument:
    text: str
    # Offset in text where each page starts. Empty for formats without pages.
    page_starts: tuple[int, ...] = ()

    def page_at(self, offset: int) -> int | None:
        return bisect_right(self.page_starts, offset) or None


def parse(data: bytes, doc_type: str) -> ParsedDocument:
    if doc_type == "md":
        # Already Markdown; converting it could only lose something.
        parsed = ParsedDocument(_clean(data.decode("utf-8-sig", errors="replace")))
    else:
        parsed = _parse_with_docling(data, doc_type)
    if not parsed.text.strip():
        raise UnreadableDocument(
            "No text found in this file. Scanned documents are not supported yet."
        )
    return parsed


def _parse_with_docling(data: bytes, doc_type: str) -> ParsedDocument:
    from docling.datamodel.base_models import ConversionStatus, DocumentStream

    stream = DocumentStream(name=f"document.{doc_type}", stream=io.BytesIO(data))
    result = _converter().convert(stream, raises_on_error=False)
    # A partial result would silently miss pages, so it counts as a failure.
    if result.status != ConversionStatus.SUCCESS:
        logger.warning("docling: %s %s", result.status, [e.error_message for e in result.errors])
        raise UnreadableDocument(
            "This file could not be read. It may be damaged, password-protected, or too large."
        )

    def export(page_no: int | None = None) -> str:
        return _clean(
            result.document.export_to_markdown(
                page_no=page_no,
                # Docling sometimes takes a table for a picture. Without this option, the
                # text inside it would silently disappear.
                traverse_pictures=True,
                image_placeholder="",
                escape_underscores=False,
                escape_html=False,
            )
        )

    if doc_type != "pdf":
        return ParsedDocument(export())

    # One page at a time: in a full export, blank pages get no page break of their own,
    # which would shift the page number of everything after them.
    text, starts = "", []
    for page_no in range(1, max(result.document.pages, default=0) + 1):
        starts.append(len(text))
        text += export(page_no) + PAGE_SEPARATOR
    return ParsedDocument(text, tuple(starts))


def _clean(text: str) -> str:
    """Drop what Postgres can't store (NUL) or UTF-8 can't encode (lone surrogates)."""
    text = text.replace("\x00", "").replace("\r\n", "\n").replace("\r", "\n")
    return text.encode("utf-8", errors="replace").decode("utf-8")


@lru_cache
def _converter() -> "DocumentConverter":
    """Built once per process: loading the PDF models takes seconds. Imported here because
    only the worker needs Docling. Model files come from DOCLING_ARTIFACTS_PATH if set;
    otherwise they are downloaded on first use."""
    from docling.datamodel.base_models import InputFormat
    from docling.datamodel.pipeline_options import PdfPipelineOptions
    from docling.document_converter import DocumentConverter, PdfFormatOption

    pdf_options = PdfPipelineOptions(do_ocr=False, document_timeout=PDF_TIMEOUT_SECONDS)
    return DocumentConverter(
        allowed_formats=[InputFormat.PDF, InputFormat.DOCX, InputFormat.HTML],
        format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=pdf_options)},
    )
