"""Upload, ingest, ask, delete: the whole path, with a fake model."""

from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from conftest import FakeLLM, as_user
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.db.models import Chunk, Document, IndexVersion, Query, UsageEvent
from app.documents import tasks
from app.documents.indexes import ensure_active_index
from app.documents.ingestion import ingest
from app.documents.parsing import ParsedDocument
from app.main import app
from app.providers.llm import LLMError, LLMQuotaExhausted, LLMUnavailable
from app.providers.storage import LocalStorage, get_storage
from app.providers.vector_store import EF_SEARCH, PgVectorStore
from app.rag.prompt import CITE_REMINDER, extract_citations
from app.rag.service import NO_ANSWER

BACKUPS = b"# Backups\n\nBackups run every night at two and are kept for 35 days."
LUNCH = b"# Lunch\n\nThe cafeteria serves lunch from noon."


def upload(client, data=BACKUPS, name="ops.md", tenant="a", user="admin_a"):
    return client.post(
        f"/tenants/{tenant}/documents", files={"file": (name, data)}, headers=as_user(user)
    )


def jobs(session: Session) -> list[dict]:
    return list(
        session.scalars(
            text("SELECT args FROM procrastinate_jobs WHERE task_name='ingest_document'")
        )
    )


@pytest.fixture
def run_job(session: Session, storage: LocalStorage, llm: FakeLLM, monkeypatch):
    """Run the worker's task for a document, using the test's database and fakes."""

    class SameSession:
        def __init__(self, _engine) -> None: ...

        def __enter__(self) -> Session:
            return session

        def __exit__(self, *_) -> None:
            session.info.pop("tenant_id", None)  # a real job's session ends here

    monkeypatch.setattr(tasks, "Session", SameSession)
    monkeypatch.setattr(tasks, "get_storage", lambda: storage)
    monkeypatch.setattr(tasks, "get_patient_llm", lambda: llm)

    def run(args: dict, attempts: int = 0) -> None:
        context = SimpleNamespace(job=SimpleNamespace(attempts=attempts))
        tasks.ingest_document.func(context, **args)

    return run


@pytest.fixture
def add(client, session, run_job):
    """Upload and process a document, returning its ID."""

    def add(data=BACKUPS, name="ops.md", tenant="a", user="admin_a") -> UUID:
        response = upload(client, data, name, tenant, user)
        assert response.status_code == 202, response.text
        run_job(jobs(session)[-1])
        return UUID(response.json()["id"])

    return add


def ask(client, question="When do backups run?", tenant="a", user="member_a"):
    return client.post(
        f"/tenants/{tenant}/query", json={"question": question}, headers=as_user(user)
    )


# --- Uploading ---


def test_upload_stores_the_file_and_queues_a_job(client, session, storage, world) -> None:
    response = upload(client, name="../Ops Guide.md")
    body = response.json()
    assert response.status_code == 202
    assert (body["title"], body["docType"], body["status"]) == ("Ops Guide", "md", "pending")
    document = session.get(Document, UUID(body["id"]))
    assert document.uploaded_by == world.admin_a.id
    assert document.storage_path.startswith(f"{world.a.id}/docs/")
    assert storage.read(document.storage_path) == BACKUPS
    assert jobs(session) == [{"tenant_id": str(world.a.id), "document_id": body["id"]}]


def test_bad_upload_stores_nothing(client, session, storage, world) -> None:
    assert upload(client, b"MZ", "run.exe").status_code == 422
    assert jobs(session) == []
    assert not storage._root.exists()


def test_failure_to_queue_stores_nothing(client, session, storage, world, monkeypatch) -> None:
    def fail(*_, **__):
        raise RuntimeError("queue down")

    monkeypatch.setattr("app.api.documents.enqueue_ingestion", fail)
    with pytest.raises(RuntimeError):
        upload(client)
    session.rollback()
    assert session.scalar(select(func.count()).select_from(Document)) == 2  # only world's
    assert not any(storage._root.rglob("*.md"))


def test_duplicates(client, session, world, add) -> None:
    first = add()
    assert upload(client).status_code == 409
    assert upload(client, tenant="b", user="admin_b").status_code == 202

    # A failed document can be uploaded again, and waiting twice queues one job.
    session.get(Document, first).status = "failed"
    session.execute(text("DELETE FROM procrastinate_jobs"))
    session.commit()
    for _ in range(2):
        again = upload(client)
        assert (again.status_code, again.json()["id"]) == (202, str(first))
        assert again.json()["status"] == "pending"
    assert len(jobs(session)) == 1


def test_oversized_body_is_rejected_before_sign_in(client) -> None:
    headers = {"Content-Length": str(10**9)}
    assert client.post("/tenants/a/documents", headers=headers).status_code == 413
    chunked = client.post("/tenants/a/documents", content=iter([b"x"]))
    assert chunked.status_code == 411


# --- Ingesting ---


def test_ingestion(client, session, storage, llm, world, add) -> None:
    document = session.get(Document, add())
    assert (document.status, document.error, document.chunk_count) == ("ready", None, 1)
    (chunk,) = session.scalars(select(Chunk))
    parsed = ParsedDocument.from_json(storage.read(document.parsed_path)).text
    assert parsed[chunk.char_start : chunk.char_end] == chunk.content == BACKUPS.decode()
    assert (chunk.tenant_id, chunk.doc_title) == (world.a.id, "ops")

    # Running it again replaces the chunks.
    ingest(session, storage, llm, tenant_id=world.a.id, document_id=document.id)
    assert session.scalar(select(func.count()).select_from(Chunk)) == 1


def test_pages_are_cited_exactly(client, session, llm, world, add, monkeypatch) -> None:
    pages = ParsedDocument("About apples.\n\nAbout oranges.\n\n", (0, 15))
    monkeypatch.setattr("app.documents.ingestion.parse", lambda data, doc_type: pages)
    add(b"%PDF-", "fruit.pdf")
    body = ask(client, "What about oranges?").json()
    assert [(c["page"], c["snippet"]) for c in body["citations"]] == [(2, "About oranges.")]


def test_each_tenant_gets_one_index_with_its_own_vector_index(session, world) -> None:
    first = ensure_active_index(session, world.a.id)
    assert ensure_active_index(session, world.a.id).id == first.id
    other = ensure_active_index(session, world.b.id)
    names = session.scalars(
        text("SELECT indexname FROM pg_indexes WHERE indexname LIKE 'chunks_hnsw_v%'")
    )
    assert set(names) == {f"chunks_hnsw_v{first.id}", f"chunks_hnsw_v{other.id}"}


def test_unreadable_file_fails_with_a_reason(client, session, world, add) -> None:
    document = session.get(Document, add(b"  \n  "))
    assert document.status == "failed"
    assert "No text found" in document.error


def test_temporary_failure_is_retried_then_reported(session, client, llm, world, run_job) -> None:
    document = session.get(Document, UUID(upload(client).json()["id"]))
    llm.error = LLMUnavailable("busy")
    with pytest.raises(LLMUnavailable):
        run_job(jobs(session)[0], attempts=0)
    assert document.status == "processing"
    with pytest.raises(LLMUnavailable):
        run_job(jobs(session)[0], attempts=tasks.RETRIES)
    assert document.status == "failed" and "unavailable" in document.error

    llm.error = None
    run_job(jobs(session)[0])
    assert (document.status, document.error) == ("ready", None)


def test_retry_doesnt_read_the_file_again(session, client, llm, world, run_job, monkeypatch):
    parsed = []

    def parse(data: bytes, doc_type: str) -> ParsedDocument:
        parsed.append(doc_type)
        return ParsedDocument("About apples.\n\nAbout oranges.\n\n", (0, 15))

    monkeypatch.setattr("app.documents.ingestion.parse", parse)
    upload(client, b"%PDF-", "fruit.pdf")
    llm.error = LLMUnavailable("busy")
    with pytest.raises(LLMUnavailable):
        run_job(jobs(session)[0])
    llm.error = None
    run_job(jobs(session)[0], attempts=1)
    assert parsed == ["pdf"]
    assert session.scalars(select(Chunk.page).order_by(Chunk.page)).all() == [1, 2]


def test_other_failures_are_reported(session, client, llm, world, run_job) -> None:
    document = session.get(Document, UUID(upload(client).json()["id"]))
    llm.error = LLMQuotaExhausted("day")
    run_job(jobs(session)[0])  # not raised: retrying within minutes is pointless
    assert document.status == "failed" and "daily limit" in document.error

    llm.error = LLMError("secret internal detail")
    with pytest.raises(LLMError):
        run_job(jobs(session)[0])
    assert document.status == "failed" and "secret" not in document.error


def test_file_that_keeps_killing_the_worker_is_given_up(session, client, world, run_job) -> None:
    document = session.get(Document, UUID(upload(client).json()["id"]))
    run_job(jobs(session)[0], attempts=tasks.RETRIES + 1)
    assert document.status == "failed"


def test_document_deleted_during_processing(session, client, storage, llm, world, run_job) -> None:
    document_id = upload(client).json()["id"]
    embed = llm.embed_documents

    def delete_meanwhile(*args, **kwargs):
        url = f"/tenants/a/documents/{document_id}"
        assert client.delete(url, headers=as_user("admin_a")).status_code == 204
        return embed(*args, **kwargs)

    llm.embed_documents = delete_meanwhile
    run_job(jobs(session)[0])
    assert session.scalar(select(func.count()).select_from(Chunk)) == 0
    assert not any(storage._root.rglob("*.md"))
    run_job(jobs(session)[0])  # a late job for a deleted document does nothing


def test_delete(session, client, storage, world, add) -> None:
    document_id = add()
    url = f"/tenants/a/documents/{document_id}"
    foreign = f"/tenants/b/documents/{document_id}"
    assert client.delete(foreign, headers=as_user("admin_b")).status_code == 404
    assert session.scalar(select(func.count()).select_from(Chunk)) == 1

    assert client.delete(url, headers=as_user("admin_a")).status_code == 204
    assert session.scalar(select(func.count()).select_from(Chunk)) == 0
    assert not any(storage._root.rglob("*.md"))
    assert client.delete(url, headers=as_user("admin_a")).status_code == 404


# --- Asking ---


def test_answer_with_citations(client, session, llm, world, add) -> None:
    add(LUNCH, "lunch.md")
    backups = add()
    llm.reply = {"answerable": True, "answer": "Every night at two [S1]."}
    body = ask(client, "When do backups run every night?").json()
    assert (body["answer"], body["answered"]) == ("Every night at two [S1].", True)
    (citation,) = body["citations"]
    assert (citation["marker"], citation["docTitle"], citation["page"]) == ("S1", "ops", None)
    assert citation["documentId"] == str(backups)  # the closer document ranked first
    assert "kept for 35 days" in citation["snippet"]
    assert "cafeteria" in llm.prompts[0]  # both were offered to the model

    saved = session.get(Query, UUID(body["id"]))
    assert (saved.tenant_id, saved.user_id) == (world.a.id, world.member_a.id)
    assert (saved.model, saved.tokens_in, saved.tokens_out) == ("fake-model", 100, 10)
    assert saved.citations[0]["document_id"] == str(backups)


@pytest.mark.parametrize(
    "reply",
    [
        {"answerable": False, "answer": ""},
        {"answerable": False, "answer": "Maybe at noon [S1]"},
        {"answerable": True, "answer": "Trust me, no source"},
        {"answerable": True, "answer": "From a source that isn't there [S9]"},
        {},
    ],
)
def test_unsupported_answers_are_refused(client, llm, world, add, reply) -> None:
    add()
    llm.reply = reply
    body = ask(client).json()
    assert (body["answer"], body["answered"], body["citations"]) == (NO_ANSWER, False, [])


UNCITED = {"answerable": True, "answer": "35 days."}
CITED = {"answerable": True, "answer": "35 days [S1]."}
REFUSED = {"answerable": False, "answer": ""}


@pytest.mark.parametrize(
    ("replies", "answer"),
    [
        ([CITED], "35 days [S1]."),
        ([REFUSED], NO_ANSWER),
        ([{"answerable": True, "answer": ""}], NO_ANSWER),
        ([UNCITED, CITED], "35 days [S1]."),
        ([UNCITED, REFUSED], NO_ANSWER),  # it had no source after all
        ([UNCITED, UNCITED], NO_ANSWER),  # never a third try
    ],
)
def test_uncited_answer_gets_one_second_chance(
    client, session, llm, world, add, replies, answer
) -> None:
    add()
    llm.next_replies = [*replies]
    llm.reply = {"answerable": True, "answer": "asked too often [S1]"}
    body = ask(client).json()
    assert body["answer"] == answer
    assert len(llm.prompts) == len(replies)
    assert [CITE_REMINDER in prompt for prompt in llm.prompts] == [False, True][: len(replies)]
    # Both tries count towards what the question cost.
    assert session.get(Query, UUID(body["id"])).tokens_in == 100 * len(replies)


def test_no_documents_means_no_model_call(client, llm, world) -> None:
    assert ask(client).json()["answered"] is False
    assert llm.prompts == []


def test_one_tenants_documents_never_reach_another(client, session, llm, world, add) -> None:
    add(b"The secret launch code is 4711.", "secret.md", tenant="b", user="admin_b")
    body = ask(client, "What is the secret launch code?").json()
    assert body["answered"] is False
    assert llm.prompts == []  # a has no chunks at all

    add(LUNCH, "lunch.md")
    ask(client, "What is the secret launch code?")
    assert "4711" not in llm.prompts[-1]
    assert ask(client, tenant="b").status_code == 403


def test_search_requires_matching_tenant_and_version(session, llm, world, add) -> None:
    add()
    index = session.scalars(select(IndexVersion)).one()
    vector = llm.embed_query("m", "backups")
    store = PgVectorStore(session)

    def count(tenant_id, version) -> int:
        hits = store.search(
            tenant_id=tenant_id, index_version_id=version, embedding=vector, limit=5
        )
        return len(hits)

    assert count(world.a.id, index.id) == 1
    assert count(world.b.id, index.id) == 0
    assert count(world.a.id, index.id + 1) == 0


def test_version_is_a_literal_so_the_vector_index_is_usable(session, llm, world, add) -> None:
    """With a bound parameter, Postgres can't use the partial index in a generic plan."""
    add()
    statements = []
    execute = session.execute
    session.execute = lambda statement, *a, **k: (
        statements.append(statement) or execute(statement, *a, **k)
    )
    PgVectorStore(session).search(
        tenant_id=world.a.id, index_version_id=7, embedding=[0.1] * 1024, limit=5
    )
    del session.execute
    assert session.scalar(text("SHOW hnsw.ef_search")) == str(EF_SEARCH)
    assert "index_version_id = 7" in str(statements[-1].compile(session.connection()))


@pytest.mark.parametrize(("error", "status"), [(LLMUnavailable, 503), (LLMError, 502)])
def test_model_failure(client, session, llm, world, add, error, status) -> None:
    add()
    llm.error = error("internal detail")
    response = ask(client)
    assert response.status_code == status
    assert "internal detail" not in response.text
    assert session.scalars(select(Query.outcome)).all() == ["error"]


@pytest.mark.parametrize("question", ["", "   ", "x" * 2001])
def test_bad_questions(client, world, question) -> None:
    assert ask(client, question).status_code == 422


@pytest.mark.parametrize(
    ("answer", "expected"),
    [
        ("A [S2], b [S1][S2].", ("A [S2], b [S1][S2].", [2, 1])),
        ("A [S1, S3; S9].", ("A [S1][S3].", [1, 3])),
        ("Use items[1] and [2] [S1]", ("Use items[1] and [2] [S1]", [1])),
        ("None [S0] [S4]", ("None", [])),
    ],
)
def test_extract_citations(answer, expected) -> None:
    assert extract_citations(answer, 3) == expected


def test_upload_for_unknown_document_id_is_404(client, world) -> None:
    url = f"/tenants/a/documents/{uuid4()}"
    assert client.get(url, headers=as_user("member_a")).status_code == 404
    assert get_storage in app.dependency_overrides  # tests never touch the real data folder


# --- Retrying, opening, and replacing documents ---


def document_url(document_id, action="", tenant="a") -> str:
    return f"/tenants/{tenant}/documents/{document_id}{action}"


def upload_as(client, choice, data=LUNCH, name="ops.md"):
    return client.post(
        "/tenants/a/documents",
        files={"file": (name, data)},
        data={"sameName": choice},
        headers=as_user("admin_a"),
    )


def backdate(session: Session, document_id) -> None:
    """Tests run in one transaction, where now() stands still."""
    session.execute(
        text("UPDATE documents SET created_at = created_at - interval '1 hour' WHERE id = :id"),
        {"id": document_id},
    )
    session.commit()


def test_retry_uses_the_stored_file(client, session, llm, world, run_job) -> None:
    document = session.get(Document, UUID(upload(client).json()["id"]))
    llm.error = LLMQuotaExhausted("day")
    run_job(jobs(session)[0])
    assert document.status == "failed"
    session.execute(text("DELETE FROM procrastinate_jobs"))
    session.commit()

    llm.error = None
    response = client.post(document_url(document.id, "/retry"), headers=as_user("admin_a"))
    body = response.json()
    assert (response.status_code, body["status"], body["error"]) == (202, "pending", None)
    run_job(jobs(session)[0])
    assert document.status == "ready"

    again = client.post(document_url(document.id, "/retry"), headers=as_user("admin_a"))
    assert again.status_code == 409
    foreign = document_url(document.id, "/retry", tenant="b")
    assert client.post(foreign, headers=as_user("admin_b")).status_code == 404


def test_opening_the_original_file(client, storage, world) -> None:
    page = b"<script>alert(1)</script>Hello"
    document_id = upload(client, page, "page.html").json()["id"]
    response = client.get(document_url(document_id, "/file"), headers=as_user("member_a"))
    assert (response.status_code, response.content) == (200, page)
    assert response.headers["content-disposition"] == "attachment"  # never run as a page
    assert response.headers["content-security-policy"] == "sandbox"

    foreign = document_url(document_id, "/file", tenant="b")
    assert client.get(foreign, headers=as_user("member_b")).status_code == 404
    storage.delete_dir(str(world.a.id))
    gone = client.get(document_url(document_id, "/file"), headers=as_user("member_a"))
    assert (gone.status_code, "no longer stored" in gone.text) == (404, True)


def test_same_name_is_a_question_for_the_user(client, session, world, add) -> None:
    add()
    response = upload(client, LUNCH)
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "name_taken"
    assert upload(client, LUNCH, "ops.html").status_code == 202  # another type
    assert upload(client, LUNCH, tenant="b", user="admin_b").status_code == 202
    assert upload_as(client, "nonsense", b"# Other").status_code == 422


def test_keeping_both(client, session, world, add, run_job) -> None:
    first = add()
    backdate(session, first)
    second = upload_as(client, "keep").json()["id"]
    run_job(jobs(session)[-1])
    assert session.get(Document, first) and session.get(Document, UUID(second)).status == "ready"


def test_replacing_keeps_the_old_version_until_the_new_one_is_ready(
    client, session, storage, llm, world, add, run_job
) -> None:
    other = add(b"# Other\n\nSomething else.", "other.md")
    old = add()
    for document_id in (old, other):
        backdate(session, document_id)
    new = UUID(upload_as(client, "replace").json()["id"])

    llm.error = LLMQuotaExhausted("day")
    run_job(jobs(session)[-1])
    assert session.get(Document, new).status == "failed"
    assert session.get(Document, old).status == "ready"  # still answering

    llm.error = None
    run_job(jobs(session)[-1])
    session.expire_all()
    assert session.get(Document, old) is None
    assert session.get(Document, other) is not None
    assert session.scalars(select(Chunk.document_id).distinct()).all().count(old) == 0
    assert not (storage._root / str(world.a.id) / "docs" / str(old)).exists()
    assert (storage._root / str(world.a.id) / "docs" / str(new)).exists()


def test_corrected_version_of_a_failed_file_replaces_it(
    client, session, world, add, run_job
) -> None:
    failed = add(b"  \n ")
    backdate(session, failed)
    assert upload(client).status_code == 202  # no question asked
    run_job(jobs(session)[-1])
    session.expire_all()
    assert session.get(Document, failed) is None


# --- Earlier questions ---


def test_history_is_your_own_and_comes_in_pages(client, session, world, add) -> None:
    add()
    asked = [ask(client, f"Question {n}?").json()["id"] for n in range(5)]
    ask(client, "From a colleague?", user="admin_a")
    for hours, query_id in enumerate(asked):
        session.execute(
            text("UPDATE queries SET created_at = now() + :h * interval '1 hour' WHERE id = :id"),
            {"h": hours, "id": query_id},
        )
    session.commit()

    def history(user="member_a", tenant="a", **params):
        return client.get(f"/tenants/{tenant}/queries", params=params, headers=as_user(user))

    first = history(limit=2).json()
    assert [q["question"] for q in first] == ["Question 4?", "Question 3?"]
    assert first[0]["citations"][0]["docTitle"] == "ops"
    assert (first[0]["answered"], first[0]["answer"]) == (True, "Yes [S1]")
    rest = history(limit=50, before=first[-1]["id"]).json()
    assert [q["question"] for q in rest] == ["Question 2?", "Question 1?", "Question 0?"]

    assert [q["question"] for q in history("admin_a").json()] == ["From a colleague?"]
    assert history("admin_a", before=asked[0]).json() == []  # someone else's ID
    assert history("owner").json() == []
    assert history("member_b").status_code == 403
    assert history(limit=0).status_code == 422


def test_processing_a_document_records_what_it_used(session, client, llm, world, run_job):
    upload(client)
    run_job(jobs(session)[0])
    (event,) = session.scalars(select(UsageEvent)).all()
    assert (event.tenant_id, event.kind, event.estimated) == (world.a.id, "document", True)
    assert event.tokens_in > 0 and event.cost_usd > 0
