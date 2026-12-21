"""Command line for the eval harness. Run ./rag-eval from the repo root."""

import json
import logging
from pathlib import Path
from typing import Annotated
from uuid import UUID

import typer
from pydantic import ValidationError
from sqlalchemy import String, cast, select
from sqlalchemy.orm import Session

from app.config import get_gemini_settings
from app.db.models import Chunk, EvalQuestion, EvalResult, EvalRun
from app.db.session import get_owner_engine
from app.evals import labels, report, runner
from app.evals.cache import CachedLLM, OfflineLLM, export_embeddings, import_embeddings
from app.evals.config import EVALS_DIR, ExperimentConfig, load_config
from app.evals.dataset import DatasetError, dump, load_dataset, question_key
from app.providers.llm import GeminiClient, LLMClient, LLMError

app = typer.Typer(no_args_is_help=True, pretty_exceptions_enable=False, help=__doc__)
RunArg = Annotated[str, typer.Argument(help="Run ID (or its first characters) or config name")]
PAUSED = 3  # exit code


def fail(message: str, code: int = 1) -> typer.Exit:
    typer.secho(message, fg="red", err=True)
    return typer.Exit(code)


def get_llm() -> LLMClient:
    try:
        key = get_gemini_settings().gemini_api_key.get_secret_value()
    except ValidationError:
        return OfflineLLM()
    return GeminiClient(key, retries=8, max_wait=70, timeout=180)


def progress(message: str) -> None:
    typer.echo(message, err=True)


def find_run(session: Session, text: str) -> EvalRun:
    """By ID prefix, otherwise the latest completed run of that config."""
    runs = session.scalars(
        select(EvalRun).where(cast(EvalRun.id, String).startswith(text, autoescape=True)).limit(2)
    ).all()
    if len(runs) == 1 and len(text) >= 4:
        return runs[0]
    run = session.scalar(
        select(EvalRun)
        .where(EvalRun.config["name"].astext == text, EvalRun.status == "completed")
        .order_by(EvalRun.created_at.desc())
        .limit(1)
    )
    if run is None:
        raise fail(f"no run found for {text!r}; see ./rag-eval list")
    return run


def view(session: Session, run: EvalRun) -> report.RunView:
    if run.status != "completed":
        raise fail(f"run {str(run.id)[:8]} is {run.status}; finish it with ./rag-eval resume")
    keys = question_key(run.dataset_id, run.config["dataset"])
    rows = session.scalars(select(EvalResult).where(EvalResult.run_id == run.id)).all()
    categories = dict(
        session.execute(
            select(EvalQuestion.id, EvalQuestion.category).where(
                EvalQuestion.dataset_id == run.dataset_id
            )
        ).all()
    )
    return report.RunView(
        label=f"{run.config['name']} ({str(run.id)[:8]})",
        config=run.config,
        metrics=run.summary_metrics or {},
        results={
            keys[row.question_id]: {
                "scores": row.scores,
                "answer": row.answer,
                "retrieved": row.retrieved,
                "category": categories.get(row.question_id),
            }
            for row in rows
        },
    )


def finish(run_id: UUID, workers: int) -> None:
    short = str(run_id)[:8]
    if not runner.finish_run(get_owner_engine(), get_llm(), run_id, progress, workers=workers):
        raise fail(f"Progress is saved. Continue with: ./rag-eval resume {short}", PAUSED)
    with Session(get_owner_engine()) as session:
        result = view(session, session.get_one(EvalRun, run_id))
        typer.echo(
            f"\n{report.summary_table([result])}\n\nBy category:\n\n"
            f"{report.category_table([result])}\n\nFell short:\n{report.problems(result)}"
        )
        typer.echo(f"\nRun {short} completed.")


Workers = Annotated[int, typer.Option(min=1, max=16, help="Questions answered at once")]


@app.command()
def run(
    config: Annotated[Path, typer.Argument(exists=True, dir_okay=False)],
    retrieval_only: Annotated[
        bool, typer.Option("--retrieval-only", help="Skip answers and grading")
    ] = False,
    replace: Annotated[
        bool, typer.Option("--replace", help="Dataset changed: delete its old runs")
    ] = False,
    workers: Workers = 4,
) -> None:
    """Run an experiment described by a YAML file."""
    settings = load_config(config)
    with Session(get_owner_engine()) as session:
        dataset = load_dataset(session, settings.dataset, replace=replace)
        cached = CachedLLM(session, dataset.tenant_id, get_llm())
        index = runner.prepare_index(session, cached, settings, dataset, progress)
        run_id = runner.start_run(session, settings, dataset, index, retrieval_only=retrieval_only)
    progress(f"run {str(run_id)[:8]} started")
    finish(run_id, workers)


@app.command()
def resume(run: RunArg, workers: Workers = 4) -> None:
    """Continue a run that was paused or interrupted."""
    with Session(get_owner_engine()) as session:
        run_id = find_run(session, run).id
    finish(run_id, workers)


@app.command("list")
def list_runs() -> None:
    """Show recent runs."""
    with Session(get_owner_engine()) as session:
        for run in session.scalars(select(EvalRun).order_by(EvalRun.created_at.desc()).limit(30)):
            metrics = run.summary_metrics or {}
            scores = "  ".join(
                f"{name}={metrics[name]:.3f}"
                for name in ("recall@5", "correctness", "faithfulness")
                if name in metrics
            )
            typer.echo(
                f"{str(run.id)[:8]}  {run.created_at:%Y-%m-%d %H:%M}  {run.status:<9}  "
                f"{run.config['name']:<20}  {run.git_sha or '-':<14}  {scores}"
            )


@app.command()
def show(run: RunArg) -> None:
    """Show one run's scores and the questions that fell short."""
    with Session(get_owner_engine()) as session:
        result = view(session, find_run(session, run))
    typer.echo(
        f"{report.summary_table([result])}\n\nBy category:\n\n"
        f"{report.category_table([result])}\n\nFell short:\n{report.problems(result)}"
    )


@app.command()
def compare(
    before: RunArg,
    after: RunArg,
    output: Annotated[Path | None, typer.Option(help="Write the report to a file")] = None,
) -> None:
    """Compare two runs, question by question."""
    with Session(get_owner_engine()) as session:
        text = report.compare(
            view(session, find_run(session, before)), view(session, find_run(session, after))
        )
    if output:
        output.write_text(text, encoding="utf-8")
    else:
        typer.echo(text)


def baseline_path(dataset: str) -> Path:
    return EVALS_DIR / "baselines" / f"{dataset}.json"


@app.command()
def set_baseline(run: RunArg) -> None:
    """Make a full run the standard that later changes are held to. Commit the file."""
    with Session(get_owner_engine()) as session:
        result = view(session, find_run(session, run))
    if result.config["retrieval_only"] or result.metrics.get("errors"):
        raise fail("the baseline must be a full run without errors")
    path = baseline_path(result.config["dataset"])
    path.parent.mkdir(exist_ok=True)
    content = {
        "run": result.label,
        "dataset_hash": result.config["dataset_hash"],
        "config": result.config,
        "metrics": result.metrics,
    }
    path.write_text(dump(content), encoding="utf-8")
    typer.echo(f"wrote {path}")


@app.command()
def gate(run: RunArg) -> None:
    """Fail if a run is clearly worse than the baseline. Used by CI."""
    with Session(get_owner_engine()) as session:
        result = view(session, find_run(session, run))
    path = baseline_path(result.config["dataset"])
    if not path.exists():
        raise fail(f"no baseline at {path}; record one with ./rag-eval set-baseline")
    baseline = json.loads(path.read_text(encoding="utf-8"))
    recorded = report.RunView("baseline", baseline["config"], baseline["metrics"], {})
    typer.echo(report.summary_table([recorded, result]))
    if failures := report.gate(baseline, result):
        raise fail("\nGate failed:\n" + "\n".join(f"- {failure}" for failure in failures))
    typer.echo("\nGate passed.")


def cache_path(dataset: str) -> Path:
    return EVALS_DIR / "cache" / f"{dataset}.jsonl.gz"


@app.command()
def cache_export(config: Path = EVALS_DIR / "configs" / "baseline.yaml") -> None:
    """Save the embeddings a config needs, so CI can run without an API key. Commit the file."""
    settings = load_config(config)
    with Session(get_owner_engine()) as session:
        dataset = load_dataset(session, settings.dataset)
        cached = CachedLLM(session, dataset.tenant_id, get_llm())
        # Walk through everything a retrieval-only run embeds, to collect the cache keys.
        for title, text in dataset.texts.values():
            runner.embed_document(cached, settings, title, text)
        questions = select(EvalQuestion.question).where(
            EvalQuestion.dataset_id == dataset.dataset_id
        )
        for question in session.scalars(questions).all():
            cached.embed_query(settings.embed_model, question)
        path = cache_path(settings.dataset)
        count = export_embeddings(session, cached.used, path)
    typer.echo(f"wrote {count} embeddings to {path} ({path.stat().st_size / 1e6:.1f} MB)")


@app.command()
def cache_import(dataset: str = ExperimentConfig.model_fields["dataset"].default) -> None:
    """Load the saved embeddings into the database."""
    with Session(get_owner_engine()) as session:
        loaded = load_dataset(session, dataset)
        count = import_embeddings(session, loaded.tenant_id, cache_path(dataset))
    typer.echo(f"loaded {count} embeddings")


@app.command()
def judge_check(
    model: str = ExperimentConfig.model_fields["judge_model"].default,
    cases: Path = EVALS_DIR / "judge" / "constructed-v1.jsonl",
) -> None:
    """Grade answers whose correct grade is known, to see whether the judge can be trusted."""
    lines = cases.read_text(encoding="utf-8").splitlines()
    parsed = [labels.JudgeCase.model_validate_json(line) for line in lines if line.strip()]
    with Session(get_owner_engine()) as session:
        dataset = load_dataset(session, ExperimentConfig.model_fields["dataset"].default)
        result = labels.check_cases(CachedLLM(session, dataset.tenant_id, get_llm()), model, parsed)
    typer.echo(f"{model}\n{result.report()}")


@app.command()
def labels_export(run: RunArg, path: Path) -> None:
    """Write a CSV with a run's answers for a person to grade."""
    with Session(get_owner_engine()) as session:
        row = find_run(session, run)
        result = view(session, row)
        add_sources(session, row, result)
        keys = question_key(row.dataset_id, row.config["dataset"])
        questions = session.scalars(
            select(EvalQuestion).where(EvalQuestion.dataset_id == row.dataset_id)
        )
        texts = {keys[q.id]: (q.question, q.reference_answer or "") for q in questions}
    count = labels.export_labels(result, texts, path)
    typer.echo(f"wrote {count} answers to {path}. Fill in the last two columns.")


def add_sources(session: Session, run: EvalRun, result: report.RunView) -> None:
    """Add the text of the chunks each answer cites, numbered as the model saw them."""
    for item in result.results.values():
        item["sources"] = []
        for number, hit in enumerate(item["retrieved"], start=1):
            if f"[S{number}]" not in (item["answer"] or ""):
                continue
            content = session.scalar(
                select(Chunk.content).where(
                    Chunk.tenant_id == run.tenant_id,
                    Chunk.index_version_id == run.index_version_id,
                    Chunk.document_id == UUID(hit["document_id"]),
                    Chunk.char_start == hit["char_start"],
                )
            )
            item["sources"].append(f"[S{number}] {hit['title']}\n{content}")


@app.command()
def labels_score(run: RunArg, path: Path) -> None:
    """Compare a graded CSV with the judge. Aim for at least 85% agreement."""
    with Session(get_owner_engine()) as session:
        result = view(session, find_run(session, run))
    typer.echo(labels.score_labels(result, path).report())


def main() -> None:
    logging.basicConfig(level=logging.WARNING, format="%(message)s")
    try:
        app()
    except (DatasetError, LLMError, ValidationError, ValueError) as exc:
        typer.secho(str(exc), fg="red", err=True)
        raise SystemExit(1) from exc


if __name__ == "__main__":
    main()
