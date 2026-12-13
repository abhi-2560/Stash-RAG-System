import random

import pytest

from app.documents.chunking import Span, chunk_pages, chunk_text


def chunks(text: str, size: int, overlap: int = 0) -> list[str]:
    return [text[s.start : s.end] for s in chunk_text(text, chunk_size=size, overlap=overlap)]


def test_short_text_is_one_chunk() -> None:
    assert chunks("  One. Two.\n\nThree.  \n", 100, 10) == ["One. Two.\n\nThree."]


@pytest.mark.parametrize("text", ["", "   \n\n \t "])
def test_blank_text_has_no_chunks(text: str) -> None:
    assert chunks(text, 100) == []


def test_breaks_at_sentences_and_overlaps_by_whole_sentences() -> None:
    text = "Alpha one two. Bravo one two. Charlie one. Delta one two."
    assert chunks(text, 30) == ["Alpha one two. Bravo one two.", "Charlie one. Delta one two."]
    assert chunks(text, 45, 20) == [
        "Alpha one two. Bravo one two. Charlie one.",
        "Charlie one. Delta one two.",
    ]


def test_heading_stays_with_its_text() -> None:
    text = "Intro sentence here.\n\n# Title\n\nBody of the section, which is long."
    assert chunks(text, 50) == ["Intro sentence here.", text[text.index("# Title") :]]


def test_long_words_are_cut() -> None:
    assert chunks("x" * 25, 10) == ["x" * 10, "x" * 10, "x" * 5]


def test_bad_overlap() -> None:
    with pytest.raises(ValueError):
        chunk_text("x", chunk_size=10, overlap=10)


def test_nothing_is_lost_on_random_text() -> None:
    rng = random.Random(1)
    pieces = ["word", "Sentence end.", "\n", "\n\n", "# Heading\n", " ", "é漢字", "a" * 70, "| x |"]
    for _ in range(500):
        text = " ".join(rng.choices(pieces, k=rng.randint(1, 80)))
        size = rng.randint(10, 200)
        overlap = rng.randint(0, size - 1)
        spans = chunk_text(text, chunk_size=size, overlap=overlap)
        covered = set()
        for span in spans:
            assert 0 < span.end - span.start <= size
            covered.update(range(span.start, span.end))
        assert all(c.isspace() for i, c in enumerate(text) if i not in covered)
        # Each chunk moves forward and adds something new.
        for before, after in zip(spans, spans[1:], strict=False):
            assert before.start < after.start and before.end < after.end
            assert before.end - after.start <= overlap


def test_chunks_never_cross_a_page() -> None:
    text = "Page one.\n\n\n\nPage three.\n\n"
    starts = (0, 11, 13)  # page 2 is blank
    spans = chunk_pages(text, starts, chunk_size=100, overlap=10)
    assert [text[s.start : s.end] for s in spans] == ["Page one.", "Page three."]
    assert chunk_pages(text, (), chunk_size=100, overlap=10) == [Span(0, len(text) - 2)]
