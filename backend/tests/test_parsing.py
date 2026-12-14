"""Real Docling conversions."""

import io
import time
from concurrent.futures import ThreadPoolExecutor

import docx
import pytest
from reportlab.lib import colors
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.pdfgen import canvas
from reportlab.platypus import Paragraph, SimpleDocTemplate, Table, TableStyle

from app.documents.parsing import (
    PAGES_AT_ONCE,
    ParsedDocument,
    UnreadableDocument,
    parse,
)
from app.documents.uploads import InvalidUpload, check_upload


def make_docx() -> bytes:
    document = docx.Document()
    document.add_heading("Leave policy", 1)
    document.add_paragraph("Employees get 24 days & more.")
    table = document.add_table(2, 2)
    for i, text in enumerate(["Type", "Days", "Sick", "12"]):
        table.cell(i // 2, i % 2).text = text
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def make_pdf(*pages: str) -> bytes:
    buffer = io.BytesIO()
    pdf = canvas.Canvas(buffer)
    for text in pages:
        pdf.drawString(72, 700, text)
        pdf.showPage()
    pdf.save()
    return buffer.getvalue()


def test_markdown_is_kept_as_is() -> None:
    parsed = parse(b"\xef\xbb\xbf# T\r\n\r\na_b *c* \x00<x>", "md")
    assert parsed.text == "# T\n\na_b *c* <x>"
    assert parsed.page_at(3) is None


def test_html() -> None:
    html = (
        b"<html><script>evil()</script><h1>Deploys</h1><p>On <b>Tuesdays</b> &amp; a_b</p></html>"
    )
    text = parse(html, "html").text
    assert "# Deploys" in text and "On **Tuesdays** & a_b" in text
    assert "evil" not in text


def test_docx() -> None:
    parsed = parse(make_docx(), "docx")
    assert "Employees get 24 days & more." in parsed.text
    assert "Sick" in parsed.text and "12" in parsed.text
    assert parsed.page_at(0) is None


@pytest.mark.parametrize(
    ("data", "doc_type"), [(b" \n ", "md"), (b"<p> </p>", "html"), (b"PK-not-a-zip", "docx")]
)
def test_unreadable_files(data: bytes, doc_type: str) -> None:
    with pytest.raises(UnreadableDocument):
        parse(data, doc_type)


def test_page_at() -> None:
    parsed = ParsedDocument("x" * 30, (0, 10, 10, 20))  # page 2 is blank
    assert [parsed.page_at(n) for n in (0, 9, 10, 19, 20)] == [1, 1, 3, 3, 4]


@pytest.mark.pdf
def test_pdf_pages_stay_correct_after_a_blank_page() -> None:
    parsed = parse(make_pdf("First page about apples.", "", "Third page about oranges."), "pdf")
    assert parsed.page_at(parsed.text.index("apples")) == 1
    assert parsed.page_at(parsed.text.index("oranges")) == 3


def test_text_from_another_parser_version_is_not_reused(monkeypatch) -> None:
    parsed = ParsedDocument("a\n\nb", (0, 3))
    stored = parsed.to_json()
    assert ParsedDocument.from_json(stored) == parsed
    monkeypatch.setattr("app.documents.parsing.PARSER", "newer")
    assert ParsedDocument.from_json(stored) is None


@pytest.mark.pdf
def test_large_pdf_takes_turns_with_a_small_one() -> None:
    parse(make_pdf("Warm up."), "pdf")  # loads the models
    pages = [f"Page number {n} is about topic{n}." for n in range(1, 8 * PAGES_AT_ONCE + 4)]
    finished = []

    def run(name: str, data: bytes) -> ParsedDocument:
        parsed = parse(data, "pdf")
        finished.append(name)
        return parsed

    with ThreadPoolExecutor() as pool:
        large = pool.submit(run, "large", make_pdf(*pages))
        time.sleep(0.3)
        small = pool.submit(run, "small", make_pdf("A small file."))
    assert "small file" in small.result().text
    assert finished == ["small", "large"]
    # Reading in parts changes nothing about where each page is.
    parsed = large.result()
    for number in (1, 10, 11, 20, 83):
        assert parsed.page_at(parsed.text.index(f"topic{number}.")) == number


@pytest.mark.pdf
def test_pdf_table_text_is_not_lost() -> None:
    """Docling takes this small table for a picture."""
    table = Table([["Plan", "Storage", "Price"], ["Free", "5 GB", "$0"], ["Team", "200 GB", "$12"]])
    table.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 1, colors.black)]))
    styles, buffer = getSampleStyleSheet(), io.BytesIO()
    SimpleDocTemplate(buffer).build(
        [
            Paragraph("Pricing", styles["Heading1"]),
            Paragraph("The plans are listed below.", styles["BodyText"]),
            table,
        ]
    )
    text = parse(buffer.getvalue(), "pdf").text
    for word in ("Pricing", "Team", "200 GB", "$12"):
        assert word in text


@pytest.mark.pdf
@pytest.mark.parametrize("data", [b"%PDF-1.4 broken", make_pdf("")], ids=["damaged", "no text"])
def test_unreadable_pdf(data: bytes) -> None:
    with pytest.raises(UnreadableDocument):
        parse(data, "pdf")


# --- Upload checks ---


@pytest.mark.parametrize(
    ("filename", "data", "expected"),
    [
        ("Guide.PDF", b"%PDF-1.7", ("Guide", "pdf")),
        ("page.htm", b"<p>x", ("page", "html")),
        ("../../etc/notes.md", b"x", ("notes", "md")),
        ("C:\\docs\\plan.markdown", b"x", ("plan", "md")),
        ("a\n\x00b.md", b"x", ("ab", "md")),
        ("x" * 300 + ".md", b"x", ("x" * 200, "md")),
        ("leave.docx", make_docx(), ("leave", "docx")),
    ],
)
def test_accepted_uploads(filename, data, expected) -> None:
    assert check_upload(filename, data) == expected


@pytest.mark.parametrize(
    ("filename", "data"),
    [
        ("run.exe", b"x"),
        ("noextension", b"x"),
        ("", b"x"),
        (".md", b"x"),
        ("empty.md", b""),
        ("fake.pdf", b"hello"),
        ("fake.docx", b"hello"),
        ("binary.md", b"\xff\xfe\x00"),
        ("huge.md", b"x" * (25 * 1024 * 1024 + 1)),
    ],
)
def test_rejected_uploads(filename, data) -> None:
    with pytest.raises(InvalidUpload):
        check_upload(filename, data)
