"""Merges the results of two searches with Reciprocal Rank Fusion. See docs/hybrid-search.md."""

from collections.abc import Sequence
from dataclasses import replace

from app.providers.vector_store import Hit

# The usual constant: it keeps first place in one list from outweighing everything else.
RRF_K = 60


def fuse(
    by_meaning: Sequence[Hit], by_words: Sequence[Hit], *, limit: int, k: int = RRF_K
) -> list[Hit]:
    """The best `limit` chunks of two best-first lists. Each list a chunk is in adds
    1 / (k + its position there), so chunks both searches found come first. Only positions
    count, never the scores, which aren't comparable between the two searches. Ties go to
    the better position by meaning, then the lower chunk ID, so results are repeatable."""
    scores: dict[int, float] = {}
    hits: dict[int, Hit] = {}
    meaning_rank: dict[int, int] = {}
    for position, hit in enumerate(by_meaning, start=1):
        if hit.chunk_id in hits:
            continue
        scores[hit.chunk_id] = 1 / (k + position)
        hits[hit.chunk_id] = hit
        meaning_rank[hit.chunk_id] = position
    counted: set[int] = set()
    for position, hit in enumerate(by_words, start=1):
        if hit.chunk_id in counted:
            continue
        counted.add(hit.chunk_id)
        scores[hit.chunk_id] = scores.get(hit.chunk_id, 0.0) + 1 / (k + position)
        hits.setdefault(hit.chunk_id, hit)
    unranked = len(by_meaning) + 1
    best = sorted(
        scores, key=lambda chunk: (-scores[chunk], meaning_rank.get(chunk, unranked), chunk)
    )[:limit]
    return [replace(hits[chunk], score=scores[chunk]) for chunk in best]
