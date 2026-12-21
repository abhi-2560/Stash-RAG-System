"""The harness itself: metrics, dataset loading, caching, resuming, reports, and the gate."""

import json
from pathlib import Path

import pytest
from conftest import FakeLLM
from pydantic import ValidationError
from sqlalchemy import Engine, delete, func, select, text
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db.models import Document, EvalDataset, EvalQuestion, EvalResult, EvalRun, Tenant
from app.documents.indexes import DEFAULTS
from app.evals import labels, report, runner
from app.evals.cache import CachedLLM, OfflineLLM, export_embeddings, import_embeddings
from app.evals.config import EVALS_DIR, ExperimentConfig, load_config
from app.evals.dataset import DatasetError, find_quote, load_dataset, read_corpus, read_questions
from app.evals.judge import judge
from app.evals.metrics import Passage, percentile, retrieval_scores, summarize
from app.evals.report import RunView
from app.providers.llm import LLMError, LLMQuotaExhausted
from app.rag.service import TOP_K, Answer

# --- Metrics ---


def p(start: int, end: int, doc: str = "d") -> Passage:
    return Passage(doc, start, end)


def test_retrieval_scores() -> None:
    evidence = [[p(100, 120)], [p(500, 520), p(0, 20, "other")]]
    chunks = [p(0, 90), p(90, 200), p(90, 200, "x"), p(0, 50, "other"), p(490, 600)]
    scores = retrieval_scores(evidence, chunks)
    assert scores["recall@5"] == scores["recall_all"] == scores["hit@5"] == 1
    assert scores["mrr"] == 0.5
    assert scores["ndcg@5"] == pytest.approx((0.6309 + 0.4307) / (1 + 0.6309), abs=1e-3)


def test_retrieval_scores_at_the_cutoff() -> None:
    scores = retrieval_scores([[p(0, 10)]], [p(50, 60)] * 5 + [p(0, 10)])
    assert (scores["recall@5"], scores["recall_all"], scores["hit@5"]) == (0, 1, 0)
    assert scores["mrr"] == pytest.approx(1 / 6)


def test_a_chunk_must_hold_half_of_the_quote() -> None:
    assert retrieval_scores([[p(0, 10)]], [p(5, 50)])["mrr"] == 1
    assert retrieval_scores([[p(0, 10)]], [p(6, 50)])["mrr"] == 0


def test_no_evidence_gives_no_retrieval_scores() -> None:
    assert retrieval_scores([], [p(0, 10)]) == {}


def test_one_chunk_with_all_evidence_is_a_perfect_score() -> None:
    assert retrieval_scores([[p(0, 10)], [p(20, 30)]], [p(0, 40)])["ndcg@5"] == 1


def test_summary_averages_only_questions_that_have_a_score() -> None:
    results = [
        {"correctness": 1.0, "seconds": 1.0, "judge": {}},
        {"correctness": 0.0, "seconds": 3.0},
        {"refusal": 1.0},
        {"error": "x"},
    ]
    assert summarize(results) == {
        "correctness": 0.5,
        "refusal": 1.0,
        "seconds_p50": 1.0,
        "seconds_p95": 3.0,
        "errors": 1,
    }
    assert percentile([3, 1, 2], 0.5) == 2


def test_score_answer_covers_each_case() -> None:
    good = Answer("x [S1]", True, [])
    refused = Answer("no", False, [])
    verdict = judge(
        judge_llm("partial", [True, False]),
        model="j",
        question="q",
        reference="r",
        sources=["s"],
        answer="a",
    )
    scores = runner.score_answer(True, good, verdict)
    assert (scores["correctness"], scores["false_refusal"]) == (0.5, 0)
    assert (scores["faithfulness"], scores["citation_accuracy"]) == (0.5, 1)
    assert "refusal" not in scores

    scores = runner.score_answer(True, refused, None)
    assert (scores["correctness"], scores["false_refusal"]) == (0, 1)
    assert "faithfulness" not in scores

    assert runner.score_answer(False, refused, None)["refusal"] == 1
    scores = runner.score_answer(False, good, verdict)
    assert scores["refusal"] == 0 and "correctness" not in scores


def judge_llm(correctness: str = "correct", claims=(True,)) -> FakeLLM:
    llm = FakeLLM()
    llm.reply = {
        "claims": [{"claim": f"c{i}", "supported": s} for i, s in enumerate(claims)],
        "citations": [{"marker": "S1", "supports": True}],
        "reason": "because",
        "correctness": correctness,
        "relevant": True,
    }
    return llm


@pytest.mark.parametrize("change", [{"claims": []}, {"correctness": "maybe"}, {"relevant": None}])
def test_unusable_verdicts_are_errors(change) -> None:
    llm = judge_llm()
    llm.reply |= change
    if change == {"relevant": None}:
        del llm.reply["relevant"]
    with pytest.raises(LLMError):
        judge(llm, model="j", question="q", reference="r", sources=["s"], answer="a")


# --- The committed files ---


def test_baseline_config_is_the_app_as_shipped() -> None:
    config = load_config(EVALS_DIR / "configs" / "baseline.yaml")
    assert config.model_dump(include=DEFAULTS.keys()) == DEFAULTS
    assert config.top_k == TOP_K


def test_all_configs_are_valid_and_uniquely_named() -> None:
    configs = [load_config(path) for path in (EVALS_DIR / "configs").glob("*.yaml")]
    assert len({c.name for c in configs}) == len(configs)
    assert len({c.hash for c in configs}) == len(configs)


@pytest.mark.parametrize(("name", "count"), [("kubernetes-v1", 50), ("kubernetes-v2", 68)])
def test_golden_dataset_quotes_exist(name: str, count: int) -> None:
    corpus = read_corpus(EVALS_DIR / "corpus")
    questions = read_questions(EVALS_DIR / "datasets" / f"{name}.jsonl")
    assert len(questions) == count
    for question in questions:
        for evidence in question.evidence:
            for quote in (evidence, *evidence.also):
                assert find_quote(corpus[quote.doc], quote.quote), question.id


def test_v2_keeps_every_v1_question_unchanged() -> None:
    """So scores on the shared questions stay comparable between the two."""
    v1, v2 = (
        (EVALS_DIR / "datasets" / f"kubernetes-{v}.jsonl").read_text().splitlines()
        for v in ("v1", "v2")
    )
    assert v2[: len(v1)] == v1


def test_search_mode_follows_the_app_unless_chosen(monkeypatch) -> None:
    assert ExperimentConfig(name="a").search == "vector"
    assert ExperimentConfig(name="a", search="hybrid").search == "hybrid"
    assert ExperimentConfig(name="a", search="hybrid").hash != ExperimentConfig(name="a").hash
    monkeypatch.setattr(get_settings(), "search_mode", "hybrid")
    assert ExperimentConfig(name="a").search == "hybrid"
    with pytest.raises(ValidationError):
        ExperimentConfig(name="a", search="bm25")


def test_config_hash_ignores_only_the_name() -> None:
    a, b = ExperimentConfig(name="a"), ExperimentConfig(name="b")
    assert a.hash == b.hash != ExperimentConfig(name="a", top_k=3).hash


# --- Dataset, cache, and runs, against the database ---

BACKUPS = "# Backups\n\nBackups run every night at two. They are kept for 35 days."
LUNCH = "# Lunch\n\nThe cafeteria serves lunch\nfrom noon until three."


@pytest.fixture
def root(tmp_path: Path) -> Path:
    for name, content in {"backups": BACKUPS, "lunch": LUNCH}.items():
        path = tmp_path / "corpus" / "x" / f"{name}.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)
    (tmp_path / "datasets").mkdir()
    write_questions(
        tmp_path,
        make_question("kept", "How long are backups kept?", "35 days.", "backups", "kept for 35"),
        make_question("lunch", "When is lunch served?", "Noon.", "lunch", "lunch from noon"),
        make_question("ceo", "Who is the CEO?", None),
    )
    return tmp_path


def make_question(key, question, reference, doc=None, quote=None) -> dict:
    return {
        "id": key,
        "category": "factual" if reference else "unanswerable",
        "question": question,
        "reference_answer": reference,
        "evidence": [{"doc": doc, "quote": quote}] if doc else [],
    }


def write_questions(root: Path, *questions: dict) -> None:
    path = root / "datasets" / "tiny-v1.jsonl"
    path.write_text("".join(json.dumps(q) + "\n" for q in questions))


@pytest.fixture
def db(engine: Engine):
    """The runner opens its own sessions, so these tests commit, then clean up."""
    with Session(engine) as session:
        yield session
        session.rollback()
        for table in ("eval_runs", "eval_datasets", "documents", "index_versions", "llm_cache"):
            session.execute(text(f"DELETE FROM {table}"))
        session.execute(delete(Tenant))
        indexes = text("SELECT indexname FROM pg_indexes WHERE indexname LIKE 'chunks_hnsw_v%'")
        for name in session.scalars(indexes).all():
            session.execute(text(f"DROP INDEX {name}"))
        session.commit()


def test_load_dataset(db: Session, root: Path) -> None:
    loaded = load_dataset(db, "tiny-v1", root=root)
    again = load_dataset(db, "tiny-v1", root=root)
    assert loaded == again
    assert db.scalar(select(func.count()).select_from(Document)) == 2
    assert db.scalars(select(EvalDataset.version)).all() == [1]

    question = db.scalars(select(EvalQuestion).where(EvalQuestion.question.like("%lunch%"))).one()
    (found,) = question.evidence
    quoted = LUNCH[found["char_start"] : found["char_end"]]
    assert quoted == "lunch\nfrom noon"  # the line break in the document didn't matter

    (root / "corpus" / "x" / "lunch.md").write_text(LUNCH + " Closed on Sundays.")
    changed = load_dataset(db, "tiny-v1", root=root)
    assert changed.content_hash != loaded.content_hash
    assert db.scalar(select(func.count()).select_from(Document)) == 2


@pytest.mark.parametrize(
    "bad",
    [
        make_question("a", "Question?", "x", "lunch", "words that are not there"),
        make_question("a", "Question?", "x", "nodoc", "lunch from noon"),
        make_question("a", "Question?", "x"),
        make_question("a", "Question?", "x", "lunch", "lunch from noon") | {"category": "odd"},
    ],
)
def test_bad_questions_are_rejected(db: Session, root: Path, bad: dict) -> None:
    write_questions(root, bad)
    with pytest.raises(DatasetError):
        load_dataset(db, "tiny-v1", root=root)


class EvalLLM(FakeLLM):
    """Answers as the app's model and grades as the judge. Counts real calls."""

    def __init__(self) -> None:
        super().__init__()
        self.calls = 0
        self.fail_on: dict[str, Exception] = {}

    def generate_json(self, model, *, system, prompt, schema):
        for word, error in self.fail_on.items():
            if word in prompt:
                raise error
        self.calls += 1
        if "claims" in schema["properties"]:
            self.reply = judge_llm().reply
        elif "CEO" in prompt:
            self.reply = {"answerable": False, "answer": ""}
        else:
            self.reply = {"answerable": True, "answer": "Yes [S1]"}
        return super().generate_json(model, system=system, prompt=prompt, schema=schema)


def start(db: Session, root: Path, llm, *, retrieval_only=False, **settings):
    config = ExperimentConfig(name="t", dataset="tiny-v1", **settings)
    dataset = load_dataset(db, "tiny-v1", root=root)
    index = runner.prepare_index(
        db, CachedLLM(db, dataset.tenant_id, llm), config, dataset, lambda _: None
    )
    return runner.start_run(db, config, dataset, index, retrieval_only=retrieval_only)


def finish(engine: Engine, llm, run_id) -> bool:
    return runner.finish_run(engine, llm, run_id, lambda _: None, workers=2)


def test_full_run(db: Session, engine: Engine, root: Path) -> None:
    llm = EvalLLM()
    run_id = start(db, root, llm)
    assert finish(engine, llm, run_id)
    run = db.get_one(EvalRun, run_id)
    assert run.status == "completed"
    assert {k: run.summary_metrics[k] for k in ("recall@5", "correctness", "refusal")} == {
        "recall@5": 1,
        "correctness": 1,
        "refusal": 1,
    }
    assert llm.calls == 5  # three answers, two grades

    # The same settings again cost nothing, and reuse the index.
    embedded = len(llm.embedded)
    second = start(db, root, llm)
    assert finish(engine, llm, second)
    assert (llm.calls, len(llm.embedded)) == (5, embedded)
    assert db.get_one(EvalRun, second).index_version_id == run.index_version_id


def test_paused_run_resumes_where_it_stopped(db: Session, engine: Engine, root: Path) -> None:
    llm = EvalLLM()
    run_id = start(db, root, llm)
    llm.fail_on = {"CEO": LLMQuotaExhausted("daily limit")}
    assert finish(engine, llm, run_id) is False
    db.expire_all()
    assert db.get_one(EvalRun, run_id).status == "paused"
    saved = db.scalar(select(func.count()).select_from(EvalResult))
    assert saved < 3

    llm.fail_on = {}
    assert finish(engine, llm, run_id) is True
    db.expire_all()
    assert db.scalar(select(func.count()).select_from(EvalResult)) == 3
    assert llm.calls == 5  # nothing was asked twice


def test_one_bad_reply_is_recorded_not_fatal(db: Session, engine: Engine, root: Path) -> None:
    llm = EvalLLM()
    run_id = start(db, root, llm)
    llm.fail_on = {"CEO": LLMError("blocked")}
    assert finish(engine, llm, run_id) is True
    run = db.get_one(EvalRun, run_id)
    assert (run.status, run.summary_metrics["errors"]) == ("completed", 1)


def test_changed_dataset_with_runs_needs_replace(db, engine, root) -> None:
    llm = EvalLLM()
    finish(engine, llm, start(db, root, llm))
    write_questions(root, make_question("ceo", "Who is the CEO?", None))
    with pytest.raises(DatasetError, match="--replace"):
        load_dataset(db, "tiny-v1", root=root)
    load_dataset(db, "tiny-v1", root=root, replace=True)
    assert db.scalars(select(EvalRun)).all() == []
    assert db.scalar(select(func.count()).select_from(EvalQuestion)) == 1


def test_ci_runs_offline_from_exported_embeddings(db, engine, root, tmp_path) -> None:
    llm = EvalLLM()
    tenant_id = load_dataset(db, "tiny-v1", root=root).tenant_id
    run_id = start(db, root, llm, retrieval_only=True)
    assert finish(engine, llm, run_id)
    assert llm.calls == 0
    online = db.get_one(EvalRun, run_id).summary_metrics

    keys = set(db.scalars(text("SELECT cache_key FROM llm_cache")))
    path = tmp_path / "cache" / "x.gz"
    assert export_embeddings(db, keys, path) == len(keys) == 5  # two chunks, three questions

    for table in ("eval_runs", "documents", "index_versions", "llm_cache"):
        db.execute(text(f"DELETE FROM {table}"))
    db.commit()
    import_embeddings(db, tenant_id, path)
    offline_id = start(db, root, OfflineLLM(), retrieval_only=True)
    assert finish(engine, OfflineLLM(), offline_id)
    assert db.get_one(EvalRun, offline_id).summary_metrics == online

    with pytest.raises(LLMError, match="cache-export"):
        start(db, root, OfflineLLM(), retrieval_only=True, embed_model="another")


def test_hybrid_retrieval_only_run_needs_no_model(db, engine, root) -> None:
    llm = EvalLLM()
    run_id = start(db, root, llm, retrieval_only=True, search="hybrid")
    assert finish(engine, llm, run_id)
    run = db.get_one(EvalRun, run_id)
    assert run.config["search"] == "hybrid"
    assert (run.summary_metrics["recall@5"], llm.calls) == (1, 0)


# --- Reports and the gate ---


def run_view(label="r", metrics=None, results=None, **config) -> RunView:
    settings = ExperimentConfig(name="x").model_dump() | {"dataset_hash": "h"} | config
    return RunView(label, settings, metrics or {}, results or {})


def test_compare() -> None:
    before = run_view(
        "a", {"recall@5": 0.9}, {"q1": {"scores": {"correctness": 1.0}}, "q2": {"scores": {}}}
    )
    after = run_view(
        "b", {"recall@5": 0.8}, {"q1": {"scores": {"correctness": 0.5}}}, top_k=3, judge_model="z"
    )
    result = report.compare(before, after)
    assert "`top_k`: 8 → 3" in result
    assert "-0.100 worse" in result
    assert "`q1`: correctness 1.00 → 0.50" in result
    assert "can't be compared" in result  # the judge changed
    assert "Not comparable" in report.compare(before, run_view(dataset_hash="other"))


def test_scores_by_category() -> None:
    def results(*rows):
        return {key: {"category": category, "scores": scores} for key, category, scores in rows}

    before = run_view(
        "a",
        results=results(
            ("q1", "factual", {"recall@5": 1.0, "correctness": 1.0}),
            ("q2", "factual", {"recall@5": 0.5, "correctness": 0.5}),
            ("q3", "exact_term", {"recall@5": 0.0}),
        ),
    )
    after = run_view("b", results=results(("q3", "exact_term", {"recall@5": 1.0})))
    table = report.category_table([before, after])
    assert "| exact_term | 1 | 0.000 | 1.000 | - | - |" in table
    assert "| factual | 0/2 | 0.750 | - | 0.750 | - |" in table
    assert "By category" in report.compare(before, after)


def test_gate() -> None:
    baseline = {"dataset_hash": "h", "metrics": {"recall@5": 0.9, "mrr": 0.8, "correctness": 0.9}}
    assert report.gate(baseline, run_view(metrics={"recall@5": 0.88, "mrr": 0.9})) == []
    assert len(report.gate(baseline, run_view(metrics={"recall@5": 0.87, "mrr": 0.7}))) == 2
    assert report.gate(baseline, run_view(metrics={"recall@5": 0.9, "errors": 1}))
    assert report.gate(baseline, run_view(metrics={"recall@5": 0.9}, dataset_hash="other"))


def test_label_sheet_round_trip(tmp_path: Path) -> None:
    def result(answer: str, correctness: float, faithfulness: float) -> dict:
        scores = {"correctness": correctness, "faithfulness": faithfulness, "judge": {}}
        return {"answer": answer, "sources": ["[S1] doc\ntext"], "scores": scores}

    run = run_view(results={"q1": result("a\nb", 1.0, 1.0), "q2": result("c", 0.5, 1.0)})
    path = tmp_path / "labels.csv"
    assert labels.export_labels(run, {"q1": ("Q1?", "r"), "q2": ("Q2?", "r")}, path) == 2
    sheet = path.read_text()
    assert labels.score_labels(run, path).total == 0  # nothing graded yet

    path.write_text(sheet.replace('text",,', 'text",correct,yes'))
    agreement = labels.score_labels(run, path)
    assert (agreement.total, agreement.correctness, agreement.faithful) == (2, 1, 2)
    assert "q2" in agreement.disagreements[0]

    path.write_text(sheet.replace('text",,', 'text",corect,yes'))
    with pytest.raises(ValueError, match="misspelled"):
        labels.score_labels(run, path)
