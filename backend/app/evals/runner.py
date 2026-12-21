"""Runs one experiment: index the corpus, then answer and grade every question."""

import logging
import subprocess
import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from typing import Any
from uuid import UUID

from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from app.config import REPO_ROOT
from app.db.models import Chunk, EvalQuestion, EvalResult, EvalRun, IndexVersion
from app.documents.indexes import create_index_version
from app.documents.ingestion import chunk_and_embed
from app.documents.parsing import ParsedDocument
from app.evals.cache import CachedLLM
from app.evals.config import ExperimentConfig
from app.evals.dataset import LoadedDataset, evidence_passages
from app.evals.judge import CORRECTNESS_SCORE, Verdict, judge
from app.evals.metrics import Passage, retrieval_scores, summarize
from app.providers.llm import LLMClient, LLMError, LLMUnavailable
from app.providers.vector_store import NewChunk, PgVectorStore
from app.rag.service import Answer, SearchIndex, generate_answer, retrieve

logger = logging.getLogger(__name__)
Progress = Callable[[str], None]


def prepare_index(
    session: Session,
    llm: LLMClient,
    config: ExperimentConfig,
    dataset: LoadedDataset,
    progress: Progress,
) -> SearchIndex:
    """Find or create the index version for these settings and add whatever it lacks."""
    settings = config.model_dump(include={"chunker", "chunk_size", "overlap", "embed_model"})
    index = session.scalar(
        select(IndexVersion).filter_by(tenant_id=dataset.tenant_id, **settings).limit(1)
    )
    if index is None:
        index = create_index_version(session, dataset.tenant_id, **settings)
    search_index = SearchIndex(index.id, index.embed_model)
    session.commit()

    indexed = set(
        session.scalars(
            select(Chunk.document_id)
            .where(
                Chunk.tenant_id == dataset.tenant_id,
                Chunk.index_version_id == search_index.version_id,
            )
            .distinct()
        )
    )
    session.commit()
    missing = [item for item in dataset.texts.items() if item[0] not in indexed]
    for number, (document_id, (title, text)) in enumerate(missing, start=1):
        progress(f"indexing {number}/{len(missing)}: {title}")
        chunks = embed_document(llm, config, title, text)
        PgVectorStore(session).replace_document(
            tenant_id=dataset.tenant_id,
            index_version_id=search_index.version_id,
            document_id=document_id,
            doc_title=title,
            doc_type="md",
            chunks=chunks,
        )
        session.commit()
    return search_index


def embed_document(
    llm: LLMClient, config: ExperimentConfig, title: str, text: str
) -> list[NewChunk]:
    return chunk_and_embed(
        llm,
        ParsedDocument(text),
        title=title,
        chunk_size=config.chunk_size,
        overlap=config.overlap,
        embed_model=config.embed_model,
    )


def start_run(
    session: Session,
    config: ExperimentConfig,
    dataset: LoadedDataset,
    index: SearchIndex,
    *,
    retrieval_only: bool,
) -> UUID:
    run = EvalRun(
        tenant_id=dataset.tenant_id,
        dataset_id=dataset.dataset_id,
        index_version_id=index.version_id,
        config=config.model_dump()
        | {"retrieval_only": retrieval_only, "dataset_hash": dataset.content_hash},
        config_hash=config.hash,
        git_sha=git_sha(),
    )
    session.add(run)
    session.commit()
    return run.id


def finish_run(
    engine: Engine, llm: LLMClient, run_id: UUID, progress: Progress, *, workers: int = 4
) -> bool:
    """Answer the questions that have no result yet. Returns False if the model became
    unavailable first; calling this again continues."""
    with Session(engine) as session:
        run = session.get_one(EvalRun, run_id)
        config = ExperimentConfig.model_validate(
            {k: v for k, v in run.config.items() if k in ExperimentConfig.model_fields}
        )
        retrieval_only = run.config["retrieval_only"]
        tenant_id, index_id = run.tenant_id, run.index_version_id
        done = select(EvalResult.question_id).where(EvalResult.run_id == run_id)
        questions = session.scalars(
            select(EvalQuestion)
            .where(EvalQuestion.dataset_id == run.dataset_id, EvalQuestion.id.not_in(done))
            .order_by(EvalQuestion.id)
        ).all()
        session.expunge_all()
        run = session.get_one(EvalRun, run_id)
        run.status = "running"
        session.commit()

    index = SearchIndex(index_id, config.embed_model)
    stop = threading.Event()
    failures: list[LLMUnavailable] = []
    finished = 0
    lock = threading.Lock()

    def work(question: EvalQuestion) -> None:
        nonlocal finished
        if stop.is_set():
            return
        try:
            with Session(engine) as session:
                cached = CachedLLM(session, tenant_id, llm)
                try:
                    result = evaluate(
                        session, cached, tenant_id, config, index, question, retrieval_only
                    )
                except LLMUnavailable:
                    raise
                except LLMError as exc:
                    # Only this question is affected. Recorded, so the run can still finish;
                    # the gate fails on any error.
                    logger.warning("%s: %s", question.question, exc)
                    result = {"retrieved": [], "scores": {"error": str(exc)}}
                session.add(EvalResult(run_id=run_id, question_id=question.id, **result))
                session.commit()
        except LLMUnavailable as exc:
            stop.set()  # no point in trying the rest now
            with lock:
                failures.append(exc)
            return
        with lock:
            finished += 1
            progress(f"answered {finished}/{len(questions)}")

    with ThreadPoolExecutor(1 if retrieval_only else workers) as pool:
        list(pool.map(work, questions))

    with Session(engine) as session:
        run = session.get_one(EvalRun, run_id)
        if failures:
            run.status = "paused"
            session.commit()
            progress(f"paused: {failures[0]}")
            return False
        scores = session.scalars(select(EvalResult.scores).where(EvalResult.run_id == run_id))
        run.summary_metrics = summarize(scores)
        run.status = "completed"
        session.commit()
        return True


def evaluate(
    session: Session,
    llm: LLMClient,
    tenant_id: UUID,
    config: ExperimentConfig,
    index: SearchIndex,
    question: EvalQuestion,
    retrieval_only: bool,
) -> dict[str, Any]:
    """The values of one eval_results row."""
    hits = retrieve(
        session,
        llm,
        tenant_id=tenant_id,
        question=question.question,
        index=index,
        top_k=config.top_k,
        mode=config.search,
    )
    scores: dict[str, Any] = retrieval_scores(
        evidence_passages(question.evidence),
        [Passage(str(hit.document_id), hit.char_start, hit.char_end) for hit in hits],
    )
    answer = None
    if not retrieval_only:
        answer = generate_answer(
            llm, question=question.question, hits=hits, model=config.answer_model
        )
        verdict = None
        if answer.answered:
            verdict = judge(
                llm,
                model=config.judge_model,
                question=question.question,
                reference=question.reference_answer,
                sources=[hit.content for hit in hits],
                answer=answer.text,
            )
        scores |= score_answer(question.reference_answer is not None, answer, verdict)
    return {
        "answer": answer.text if answer else None,
        "retrieved": [
            {
                "title": hit.doc_title,
                "document_id": str(hit.document_id),
                "char_start": hit.char_start,
                "char_end": hit.char_end,
                "score": round(hit.score, 4),
            }
            for hit in hits
        ],
        "scores": scores,
        "latency_ms": round(answer.seconds * 1000) if answer else None,
    }


def score_answer(answerable: bool, answer: Answer, verdict: Verdict | None) -> dict[str, Any]:
    """Leave out scores that don't apply, so averages only cover the questions they concern:

    correctness          answerable questions; refusing one scores 0
    refusal              unanswerable questions; 1 if it was refused
    false_refusal        answerable questions; 1 if it was wrongly refused
    faithfulness, relevance, citation_accuracy    whatever was answered
    """
    scores: dict[str, Any] = {}
    if answerable:
        scores["correctness"] = CORRECTNESS_SCORE[verdict.correctness] if verdict else 0.0
        scores["false_refusal"] = float(not answer.answered)
    else:
        scores["refusal"] = float(not answer.answered)
    if verdict:
        scores["faithfulness"] = verdict.faithfulness
        scores["relevance"] = float(verdict.relevant)
        scores["citation_accuracy"] = verdict.citation_accuracy
        scores["judge"] = verdict.raw
    return scores | {
        "seconds": answer.seconds,
        "tokens_in": answer.tokens_in,
        "tokens_out": answer.tokens_out,
    }


def git_sha() -> str | None:
    def git(*args: str) -> str:
        command = ["git", "-C", str(REPO_ROOT), *args]
        return subprocess.run(command, capture_output=True, text=True, check=True).stdout.strip()

    try:
        return git("rev-parse", "--short", "HEAD") + ("-dirty" if git("status", "-s") else "")
    except (OSError, subprocess.CalledProcessError):
        return None
