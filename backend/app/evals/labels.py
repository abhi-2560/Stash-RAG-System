"""Checks the judge: against answers whose grade is known, and against a person's grades."""

import csv
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from pydantic import BaseModel, ConfigDict

from app.evals.judge import CORRECTNESS_SCORE, Correctness, judge
from app.evals.report import RunView
from app.providers.llm import LLMClient


class JudgeCase(BaseModel):
    """An answer written to deserve a certain grade."""

    model_config = ConfigDict(extra="forbid")
    id: str
    question: str
    reference: str | None
    sources: list[str]
    answer: str
    correctness: Correctness
    faithful: bool


@dataclass(frozen=True)
class Agreement:
    total: int
    correctness: int
    faithful: int
    disagreements: list[str]

    def report(self) -> str:
        if not self.total:
            return "No graded answers found."
        lines = [
            f"Correctness: {self.correctness}/{self.total} agree "
            f"({self.correctness / self.total:.0%})",
            f"Faithfulness: {self.faithful}/{self.total} agree ({self.faithful / self.total:.0%})",
        ]
        return "\n".join([*lines, *(f"- {line}" for line in self.disagreements)])


@dataclass(frozen=True)
class Grade:
    correctness: str
    faithful: bool


def agreement(pairs: Sequence[tuple[str, Grade, Grade]]) -> Agreement:
    """pairs: (name, expected grade, the judge's grade)"""
    disagreements = [
        f"{name}: expected {expected.correctness}, {_word(expected.faithful)}; "
        f"judge said {actual.correctness}, {_word(actual.faithful)}"
        for name, expected, actual in pairs
        if expected != actual
    ]
    return Agreement(
        total=len(pairs),
        correctness=sum(e.correctness == a.correctness for _, e, a in pairs),
        faithful=sum(e.faithful == a.faithful for _, e, a in pairs),
        disagreements=disagreements,
    )


def _word(faithful: bool) -> str:
    return "faithful" if faithful else "unfaithful"


def check_cases(llm: LLMClient, model: str, cases: Sequence[JudgeCase]) -> Agreement:
    pairs = []
    for case in cases:
        verdict = judge(
            llm,
            model=model,
            question=case.question,
            reference=case.reference,
            sources=case.sources,
            answer=case.answer,
        )
        actual = Grade(verdict.correctness, verdict.faithfulness == 1)
        pairs.append((case.id, Grade(case.correctness, case.faithful), actual))
    return agreement(pairs)


COLUMNS = [
    "question_id",
    "question",
    "reference_answer",
    "answer",
    "sources",
    "correctness (correct/partial/incorrect)",
    "faithful (yes/no)",
]


def export_labels(run: RunView, questions: dict[str, tuple[str, str]], path: Path) -> int:
    """A sheet for a person to grade. The judge's grades are left out on purpose: seeing
    them first would sway the person."""
    rows = [
        [key, *questions[key], result["answer"], "\n\n".join(result["sources"]), "", ""]
        for key, result in sorted(run.results.items())
        if "judge" in result["scores"] and "correctness" in result["scores"]
    ]
    with path.open("w", newline="", encoding="utf-8") as file:
        csv.writer(file).writerows([COLUMNS, *rows])
    return len(rows)


def score_labels(run: RunView, path: Path) -> Agreement:
    """Compare a filled-in sheet with the judge. Rows left blank are skipped."""
    by_score = {score: name for name, score in CORRECTNESS_SCORE.items()}
    pairs = []
    with path.open(newline="", encoding="utf-8-sig") as file:
        for row in csv.DictReader(file):
            correctness = row[COLUMNS[5]].strip().lower()
            faithful = row[COLUMNS[6]].strip().lower()
            if not correctness and not faithful:
                continue
            if correctness not in CORRECTNESS_SCORE or faithful not in ("yes", "no"):
                raise ValueError(f"{row['question_id']}: grade is incomplete or misspelled")
            result = run.results.get(row["question_id"])
            if result is None or result["answer"] != row["answer"].replace("\r\n", "\n"):
                raise ValueError(f"{row['question_id']}: this sheet is from another run")
            scores = result["scores"]
            judged = Grade(by_score[scores["correctness"]], scores["faithfulness"] == 1)
            pairs.append((row["question_id"], Grade(correctness, faithful == "yes"), judged))
    return agreement(pairs)
