"""Scores for one question, and their averages for a run.

Evidence is a list of items, each with the places in the corpus that state the fact. A
chunk covers an item if it contains at least half of one of those passages.
"""

import math
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from statistics import mean
from typing import Any

K = 5  # cutoff for recall, hit rate, and nDCG


@dataclass(frozen=True)
class Passage:
    document_id: str
    start: int
    end: int


def covers(chunk: Passage, passage: Passage) -> bool:
    shared = min(chunk.end, passage.end) - max(chunk.start, passage.start)
    return (
        chunk.document_id == passage.document_id and shared * 2 >= passage.end - passage.start > 0
    )


def retrieval_scores(
    evidence: Sequence[Sequence[Passage]], chunks: Sequence[Passage]
) -> dict[str, float]:
    """Empty for questions without evidence: nothing could have been found."""
    if not evidence:
        return {}
    found: set[int] = set()
    new_per_rank: list[int] = []  # evidence items first covered at each rank
    first_rank = 0
    for rank, chunk in enumerate(chunks, start=1):
        covered = {i for i, item in enumerate(evidence) if any(covers(chunk, p) for p in item)}
        if covered and not first_rank:
            first_rank = rank
        new_per_rank.append(len(covered - found))
        found |= covered
    top = new_per_rank[:K]
    # Ideal order: one item per chunk, best first. A chunk covering several can beat that,
    # so the score is capped at 1.
    ideal = sum(1 / math.log2(rank + 1) for rank in range(1, min(len(evidence), K) + 1))
    gained = sum(new / math.log2(rank + 1) for rank, new in enumerate(top, start=1))
    return {
        f"recall@{K}": sum(top) / len(evidence),
        "recall_all": len(found) / len(evidence),  # everything the model was shown
        f"hit@{K}": float(any(top)),
        "mrr": 1 / first_rank if first_rank else 0.0,
        f"ndcg@{K}": min(1.0, gained / ideal),
    }


def percentile(values: Sequence[float], share: float) -> float:
    """Nearest rank."""
    ordered = sorted(values)
    return ordered[max(0, math.ceil(share * len(ordered)) - 1)]


def summarize(results: Iterable[dict[str, Any]]) -> dict[str, float]:
    """Average each score over the questions that have it. Which questions those are is
    decided when a question is scored; see runner.score_answer."""
    values: dict[str, list[float]] = {}
    errors = 0
    for scores in results:
        errors += "error" in scores
        for name, value in scores.items():
            if isinstance(value, int | float):
                values.setdefault(name, []).append(float(value))
    summary = {name: round(mean(v), 4) for name, v in values.items() if name != "seconds"}
    if seconds := values.get("seconds"):
        summary["seconds_p50"] = round(percentile(seconds, 0.5), 2)
        summary["seconds_p95"] = round(percentile(seconds, 0.95), 2)
    return summary | {"errors": errors}
