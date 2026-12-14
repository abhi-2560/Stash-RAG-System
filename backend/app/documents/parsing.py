"""Turn an uploaded file into plain Markdown text, remembering where each page starts."""

import io
import json
import logging
import threading
import time
from bisect import bisect_right
from dataclasses import asdict, dataclass
from functools import lru_cache
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from docling.document_converter import DocumentConverter
    from docling_core.types.doc import DoclingDocument

logger = logging.getLogger(__name__)

PARSER = "docling-v1"  # change it if the same file would now give different text
PAGE_SEPARATOR = "\n\n"
# Large PDFs are read in parts, taking turns with other files. Reading several at the same
# time would be no faster, and would multiply the memory needed.
PAGES_AT_ONCE = 10
PDF_TIMEOUT_SECONDS = 5 * 60  # for one part
UNREADABLE = "This file could not be read. It may be damaged, password-protected, or too large."

_pdf_lock = threading.Lock()
_office_lock = threading.Lock()


class UnreadableDocument(Exception):
    """The file can't be processed. The message is shown to the user."""


@dataclass(frozen=True)
class ParsedDocument:
    text: str
    # Offset in text where each page starts. Empty for formats without pages.
    page_starts: tuple[int, ...] = ()

    def page_at(self, offset: int) -> int | None:
        return bisect_right(self.page_starts, offset) or None

    def to_json(self) -> bytes:
        return json.dumps({"parser": PARSER, **asdict(self)}).encode()

    @staticmethod
    def from_json(data: bytes) -> "ParsedDocument | None":
        """None if an older version of this code wrote it."""
        content = json.loads(data)
        if content.pop("parser") != PARSER:
            return None
        return ParsedDocument(content["text"], tuple(content["page_starts"]))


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
    if doc_type != "pdf":
        with _office_lock:
            return ParsedDocument(_export(_convert(_office_converter(), data, doc_type)))

    # One page at a time: in a full export, blank pages get no page break of their own,
    # which would shift the page number of everything after them.
    text, starts = "", []
    for first, last in _page_ranges(data):
        with _pdf_lock:
            document = _convert(_pdf_converter(), data, "pdf", page_range=(first, last))
        for page_no in range(first, last + 1):
            starts.append(len(text))
            text += _export(document, page_no) + PAGE_SEPARATOR
        time.sleep(0.05)  # lets a waiting file take the lock
    return ParsedDocument(text, tuple(starts))


def _page_ranges(data: bytes) -> list[tuple[int, int]]:
    import pypdfium2

    with _pdf_lock:  # PDFium isn't thread-safe
        try:
            pdf = pypdfium2.PdfDocument(data)
            count = len(pdf)
            pdf.close()
        except pypdfium2.PdfiumError as exc:
            logger.warning("pdfium: %s", exc)
            raise UnreadableDocument(UNREADABLE) from exc
    return [
        (first, min(first + PAGES_AT_ONCE - 1, count))
        for first in range(1, count + 1, PAGES_AT_ONCE)
    ]


def _convert(
    converter: "DocumentConverter", data: bytes, doc_type: str, **options: Any
) -> "DoclingDocument":
    from docling.datamodel.base_models import ConversionStatus, DocumentStream

    stream = DocumentStream(name=f"document.{doc_type}", stream=io.BytesIO(data))
    result = converter.convert(stream, raises_on_error=False, **options)
    # A partial result would silently miss pages, so it counts as a failure.
    if result.status != ConversionStatus.SUCCESS:
        logger.warning("docling: %s %s", result.status, [e.error_message for e in result.errors])
        raise UnreadableDocument(UNREADABLE)
    return result.document


def _export(document: "DoclingDocument", page_no: int | None = None) -> str:
    return _clean(
        document.export_to_markdown(
            page_no=page_no,
            # Docling sometimes takes a table for a picture. Without this option, the text
            # inside it would silently disappear.
            traverse_pictures=True,
            image_placeholder="",
            escape_underscores=False,
            escape_html=False,
        )
    )


def _clean(text: str) -> str:
    """Drop what Postgres can't store (NUL) or UTF-8 can't encode (lone surrogates)."""
    text = text.replace("\x00", "").replace("\r\n", "\n").replace("\r", "\n")
    return text.encode("utf-8", errors="replace").decode("utf-8")


# Docling is imported in these functions because only the worker needs it. Each converter is
# built once per process, and used by one thread at a time.


@lru_cache
def _office_converter() -> "DocumentConverter":
    from docling.datamodel.base_models import InputFormat
    from docling.document_converter import DocumentConverter

    return DocumentConverter(allowed_formats=[InputFormat.DOCX, InputFormat.HTML])


@lru_cache
def _pdf_converter() -> "DocumentConverter":
    """Loading its models takes seconds. They come from DOCLING_ARTIFACTS_PATH if set;
    otherwise they are downloaded on first use."""
    from docling.datamodel.base_models import InputFormat
    from docling.datamodel.pipeline_options import PdfPipelineOptions
    from docling.document_converter import DocumentConverter, PdfFormatOption

    options = PdfPipelineOptions(do_ocr=False, document_timeout=PDF_TIMEOUT_SECONDS)
    return DocumentConverter(
        allowed_formats=[InputFormat.PDF],
        format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=options)},
    )
