"""Golden questions and their corpus: read from evals/, checked, and loaded into a tenant of
their own so they never mix with real documents."""

import json
import re
from dataclasses import dataclass
from pathlib import Path
from uuid import UUID, uuid5

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.db.models import Document, EvalDataset, EvalQuestion, EvalRun
from app.evals.config import EVALS_DIR, digest
from app.evals.metrics import Passage
from app.tenants import service as tenants

NAMESPACE = UUID("6f1c7c1e-5a3f-4f0e-9d59-3f7b8f0a2c11")
CATEGORIES = ("factual", "multi_hop", "unanswerable", "ambiguous", "injection")


class DatasetError(Exception):
    pass


class Quote(BaseModel):
    model_config = ConfigDict(extra="forbid")
    doc: str
    quote: str = Field(min_length=10)


class Evidence(Quote):
    """One fact the answer needs. `also` lists other passages that state the same fact."""

    also: list[Quote] = []


class Question(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str
    category: str
    question: str
    reference_answer: str | None
    evidence: list[Evidence]


@dataclass(frozen=True)
class LoadedDataset:
    tenant_id: UUID
    dataset_id: UUID
    content_hash: str
    texts: dict[UUID, tuple[str, str]]  # document ID -> (title, text)


def read_questions(path: Path) -> list[Question]:
    lines = path.read_text(encoding="utf-8").splitlines()
    questions = [Question.model_validate_json(line) for line in lines if line.strip()]
    problems = [
        f"{q.id}: {problem}"
        for q in questions
        for problem, wrong in (
            ("unknown category", q.category not in CATEGORIES),
            (
                "only unanswerable questions lack evidence and a reference answer",
                {bool(q.evidence), bool(q.reference_answer)} != {q.category != "unanswerable"},
            ),
        )
        if wrong
    ]
    if len({q.id for q in questions}) != len(questions):
        problems.append("question IDs are not unique")
    if problems:
        raise DatasetError("; ".join(problems))
    return questions


def read_corpus(folder: Path) -> dict[str, str]:
    """Document name -> text, from every subfolder."""
    paths = sorted(folder.glob("*/*.md"))
    corpus = {path.stem: path.read_text(encoding="utf-8") for path in paths}
    if not corpus or len(corpus) != len(paths):
        raise DatasetError(f"{folder} is empty or has two documents with the same name")
    return corpus


def find_quote(text: str, quote: str) -> list[tuple[int, int]]:
    """Every place the quote occurs, ignoring differences in line breaks and spacing."""
    pattern = r"\s+".join(re.escape(word) for word in quote.split())
    return [match.span() for match in re.finditer(pattern, text)]


def load_dataset(
    session: Session, name: str, *, replace: bool = False, root: Path = EVALS_DIR
) -> LoadedDataset:
    """Bring the database in line with the files. Commits.

    Runs are only comparable on identical questions and documents, so changing a dataset
    that has runs is refused unless `replace` is set, which deletes those runs.
    """
    match = re.fullmatch(r"([a-z0-9-]+)-v(\d+)", name)
    path = root / "datasets" / f"{name}.jsonl"
    if not match or not path.exists():
        raise DatasetError(f"no dataset named {name} in {root / 'datasets'}")
    questions, corpus = read_questions(path), read_corpus(root / "corpus")
    content_hash = digest([[q.model_dump() for q in questions], corpus])

    tenant_id = uuid5(NAMESPACE, name)
    tenants.create_tenant(session, slug=f"eval-{name}", name=f"Eval: {name}", tenant_id=tenant_id)
    document_ids = {doc: uuid5(tenant_id, digest([doc, text])) for doc, text in corpus.items()}
    dataset_id = uuid5(tenant_id, "dataset")
    loaded = LoadedDataset(
        tenant_id=tenant_id,
        dataset_id=dataset_id,
        content_hash=content_hash,
        texts={document_ids[doc]: (doc, text) for doc, text in corpus.items()},
    )

    stale = select(EvalRun.id).where(
        EvalRun.dataset_id == dataset_id,
        EvalRun.config["dataset_hash"].astext != content_hash,
    )
    if session.scalar(select(func.count()).select_from(stale.subquery())):
        if not replace:
            raise DatasetError(
                f"{name} or its corpus changed since it was last run. Save the new questions "
                "as the next version, or pass --replace to delete the old runs."
            )
        session.execute(delete(EvalRun).where(EvalRun.id.in_(stale)))

    if session.get(EvalDataset, dataset_id) is None:
        version = int(match[2])
        session.add(EvalDataset(id=dataset_id, tenant_id=tenant_id, name=match[1], version=version))
        session.flush()

    existing = set(session.scalars(select(Document.id).where(Document.tenant_id == tenant_id)))
    # Chunks of removed or changed documents go with them.
    session.execute(
        delete(Document).where(
            Document.tenant_id == tenant_id, Document.id.not_in(document_ids.values())
        )
    )
    session.add_all(
        Document(
            id=document_id,
            tenant_id=tenant_id,
            title=title,
            doc_type="md",
            storage_path=f"evals/corpus/{title}.md",  # in the repo, not in file storage
            content_hash=digest([title, text]),
            status="ready",
        )
        for document_id, (title, text) in loaded.texts.items()
        if document_id not in existing
    )

    question_ids = {question.id: uuid5(dataset_id, question.id) for question in questions}
    session.execute(
        delete(EvalQuestion).where(
            EvalQuestion.dataset_id == dataset_id, EvalQuestion.id.not_in(question_ids.values())
        )
    )
    for question in questions:
        session.merge(
            EvalQuestion(
                id=question_ids[question.id],
                dataset_id=dataset_id,
                question=question.question,
                reference_answer=question.reference_answer,
                category=question.category,
                evidence=_locate(question, corpus, document_ids),
            )
        )
    session.commit()
    return loaded


def _locate(question: Question, corpus: dict[str, str], ids: dict[str, UUID]) -> list[dict]:
    """Turn quotes into character ranges. Every passage that states a fact becomes an entry
    with that fact's item number: finding any of them is enough."""
    located = []
    for item, evidence in enumerate(question.evidence):
        for quote in (evidence, *evidence.also):
            spans = find_quote(corpus.get(quote.doc, ""), quote.quote)
            if not spans:
                raise DatasetError(f"{question.id}: quote not found in {quote.doc}")
            located += [
                {
                    "item": item,
                    "document_id": str(ids[quote.doc]),
                    "char_start": start,
                    "char_end": end,
                }
                for start, end in spans
            ]
    return located


def evidence_passages(evidence: list[dict]) -> list[list[Passage]]:
    items: dict[int, list[Passage]] = {}
    for entry in evidence:
        passage = Passage(entry["document_id"], entry["char_start"], entry["char_end"])
        items.setdefault(entry["item"], []).append(passage)
    return list(items.values())


def question_key(dataset_id: UUID, name: str, root: Path = EVALS_DIR) -> dict[UUID, str]:
    """Database ID -> readable ID, for reports."""
    questions = read_questions(root / "datasets" / f"{name}.jsonl")
    return {uuid5(dataset_id, question.id): question.id for question in questions}


def dump(value: object) -> str:
    return json.dumps(value, indent=2, ensure_ascii=False, sort_keys=True) + "\n"


def holds_evals(session: Session, tenant_id: UUID) -> bool:
    return (
        session.scalar(select(EvalDataset.id).where(EvalDataset.tenant_id == tenant_id)) is not None
    )
