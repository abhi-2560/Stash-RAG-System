"""Run summaries, comparisons, and the CI gate, as Markdown."""

from dataclasses import dataclass
from typing import Any

from app.evals.metrics import K

# (metric, label, higher is better)
METRICS = [
    (f"recall@{K}", f"Recall@{K}", True),
    ("recall_all", "Recall, all retrieved", True),
    (f"hit@{K}", f"Hit rate@{K}", True),
    ("mrr", "MRR", True),
    (f"ndcg@{K}", f"nDCG@{K}", True),
    ("faithfulness", "Faithfulness", True),
    ("correctness", "Answer correctness", True),
    ("relevance", "Answer relevance", True),
    ("citation_accuracy", "Citation accuracy", True),
    ("refusal", "Correct refusal", True),
    ("false_refusal", "Wrong refusal", False),
    ("seconds_p50", "Answer time p50 (s)", False),
    ("seconds_p95", "Answer time p95 (s)", False),
    ("tokens_in", "Input tokens per answer", False),
    ("tokens_out", "Output tokens per answer", False),
    ("errors", "Errors", False),
]

# Largest drop the gate accepts. Retrieval is repeatable, so it is held tightly; answers and
# their grading vary from run to run.
GATE = {
    f"recall@{K}": 0.02,
    "mrr": 0.03,
    "faithfulness": 0.05,
    "correctness": 0.05,
    "refusal": 0.13,  # one of the eight unanswerable questions
}

# Scores that mark a question as having got worse, with their direction.
PER_QUESTION = [(f"recall@{K}", 1), ("correctness", 1), ("faithfulness", 1), ("refusal", 1)]


@dataclass(frozen=True)
class RunView:
    label: str
    config: dict[str, Any]
    metrics: dict[str, float]
    # question key -> {"scores", "answer", "retrieved", "category"}
    results: dict[str, dict[str, Any]]


def summary_table(runs: list[RunView]) -> str:
    """One column per run; with two runs, a column with the change."""
    changes = len(runs) == 2
    header = ["Metric", *(run.label for run in runs), *(["Change"] if changes else [])]
    lines = [_row(header), _row(["---"] * len(header))]
    for name, label, higher_is_better in METRICS:
        values = [run.metrics.get(name) for run in runs]
        if all(value is None for value in values):
            continue
        cells = [label, *("-" if v is None else f"{v:.3f}".rstrip("0").rstrip(".") for v in values)]
        if changes:
            cells.append(_change(*values, higher_is_better))
        lines.append(_row(cells))
    return "\n".join(lines)


# Shown per question category: where search and answers are strong or weak.
CATEGORY_METRICS = [(f"recall@{K}", f"Recall@{K}"), ("correctness", "Correctness")]


def category_table(runs: list[RunView]) -> str:
    """Averages per question category, one column per run and metric."""
    categories = sorted(
        {result.get("category") or "-" for run in runs for result in run.results.values()}
    )
    header = ["Category", "Questions"]
    for _, label in CATEGORY_METRICS:
        header += [f"{label} {run.label}" if len(runs) > 1 else label for run in runs]
    lines = [_row(header), _row(["---"] * len(header))]
    for category in categories:
        counts = {
            sum((r.get("category") or "-") == category for r in run.results.values())
            for run in runs
        }
        cells = [category, "/".join(str(count) for count in sorted(counts))]
        for name, _ in CATEGORY_METRICS:
            for run in runs:
                values = [
                    r["scores"][name]
                    for r in run.results.values()
                    if (r.get("category") or "-") == category and name in r["scores"]
                ]
                cells.append(f"{sum(values) / len(values):.3f}" if values else "-")
        lines.append(_row(cells))
    return "\n".join(lines)


def _change(before: float | None, after: float | None, higher_is_better: bool) -> str:
    if before is None or after is None:
        return "-"
    delta = after - before
    if abs(delta) < 0.0005:
        return "="
    return f"{delta:+.3f} {'better' if (delta > 0) == higher_is_better else 'worse'}"


def compare(before: RunView, after: RunView) -> str:
    parts = [f"# {before.label} vs {after.label}", ""]
    if before.config["dataset_hash"] != after.config["dataset_hash"]:
        parts += ["**Not comparable: the questions or documents differ.**", ""]
    ignored = {"name", "dataset_hash", "retrieval_only"}
    differences = [
        f"- `{key}`: {before.config.get(key)} → {after.config.get(key)}"
        for key in sorted((before.config.keys() | after.config.keys()) - ignored)
        if before.config.get(key) != after.config.get(key)
    ]
    parts += ["Settings that differ:", *(differences or ["- none"]), ""]
    if any("judge" in line for line in differences):
        parts += ["**The judge differs, so answer scores can't be compared.**", ""]
    parts += [
        summary_table([before, after]),
        "",
        "By category:",
        "",
        category_table([before, after]),
        "",
    ]

    worse, better = _changed_questions(before, after)
    for title, changes in (("Got worse", worse), ("Got better", better)):
        parts += [f"## {title} ({len(changes)})", "", *(changes or ["None."]), ""]
    parts.append(
        f"With {len(after.results)} questions, one answer changes an average by about "
        f"{1 / max(1, len(after.results)):.2f}. Treat smaller differences as noise."
    )
    return "\n".join(parts) + "\n"


def _changed_questions(before: RunView, after: RunView) -> tuple[list[str], list[str]]:
    worse, better = [], []
    for key in sorted(before.results.keys() & after.results.keys()):
        old, new = before.results[key]["scores"], after.results[key]["scores"]
        deltas = {
            name: (old[name], new[name])
            for name, _ in PER_QUESTION
            if name in old and name in new and old[name] != new[name]
        }
        for target, sign in ((worse, -1), (better, 1)):
            moved = [
                f"{name} {a:.2f} → {b:.2f}" for name, (a, b) in deltas.items() if (b - a) * sign > 0
            ]
            if moved:
                target.append(f"- `{key}`: {', '.join(moved)}")
    return worse, better


def problems(run: RunView) -> str:
    """Questions that fell short, for reading rather than averaging."""
    lines = []
    for key, result in sorted(run.results.items()):
        scores = result["scores"]
        notes = []
        if "error" in scores:
            notes.append(f"error: {scores['error']}")
        if scores.get(f"recall@{K}", 1) < 1:
            notes.append(f"recall@{K} {scores[f'recall@{K}']:.2f}")
        if scores.get("false_refusal"):
            notes.append("wrongly refused")
        elif scores.get("correctness", 1) < 1:
            notes.append(f"correctness {scores['correctness']}: {scores['judge']['reason']}")
        if scores.get("refusal", 1) < 1:
            notes.append("answered although the documents don't say")
        if scores.get("faithfulness", 1) < 1:
            claims = [c["claim"] for c in scores["judge"]["claims"] if not c["supported"]]
            notes.append(f"unsupported: {'; '.join(claims)}")
        if notes:
            lines.append(f"- `{key}`: {' | '.join(notes)}")
    return "\n".join(lines) or "None."


def gate(baseline: dict[str, Any], run: RunView) -> list[str]:
    """Reasons to fail, empty if the run is good enough."""
    failures = []
    if baseline["dataset_hash"] != run.config["dataset_hash"]:
        failures.append(
            "The questions or documents changed since the baseline was recorded. "
            "Record a new one with `./rag-eval set-baseline`."
        )
    if run.metrics.get("errors"):
        failures.append(f"{run.metrics['errors']:.0f} questions failed with an error")
    for name, allowed in GATE.items():
        before, after = baseline["metrics"].get(name), run.metrics.get(name)
        if before is None or after is None:
            continue  # a retrieval-only run has no answer scores
        if before - after > allowed + 1e-9:
            failures.append(f"{name} fell from {before:.3f} to {after:.3f} (allowed: {allowed})")
    return failures


def _row(cells: list[str]) -> str:
    return f"| {' | '.join(cells)} |"
