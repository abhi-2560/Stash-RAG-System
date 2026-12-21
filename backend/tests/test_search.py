"""Hybrid search: keyword search, merging with Reciprocal Rank Fusion, and retrieve()."""

from uuid import UUID, uuid4

import pytest
from conftest import FakeLLM, as_user
from sqlalchemy.orm import Session

from app.config import get_settings
from app.documents.indexes import create_index_version, ensure_active_index
from app.providers.vector_store import MAX_QUERY_TERMS, Hit, NewChunk, PgVectorStore
from app.rag.fusion import RRF_K, fuse
from app.rag.service import CANDIDATES, SearchIndex, retrieve

# --- Merging ---

DOC = uuid4()


def hit(chunk_id: int, score: float = 0.5) -> Hit:
    return Hit(chunk_id, DOC, "t", f"chunk {chunk_id}", 0, 1, None, score)


def ids(hits: list[Hit]) -> list[int]:
    return [h.chunk_id for h in hits]


def test_the_worked_example_in_the_docs() -> None:
    """docs/hybrid-search.md, section 6.1."""
    # Vector: A=1, C=2, B=3. Keyword: B=1, D=2, then filler, A=12.
    a, b, c, d = 1, 2, 3, 4
    by_meaning = [hit(a), hit(c), hit(b)]
    by_words = [hit(b), hit(d), *(hit(100 + n) for n in range(9)), hit(a)]
    result = fuse(by_meaning, by_words, limit=4)
    assert ids(result) == [b, a, c, d]
    assert [round(h.score, 4) for h in result] == [0.0323, 0.0303, 0.0161, 0.0161]
    # C and D tie: C was found by meaning, so it comes first.


def test_found_by_both_beats_found_by_one() -> None:
    result = fuse([hit(1), hit(2)], [hit(3), hit(2)], limit=3)
    assert ids(result) == [2, 1, 3]


def test_scores_are_from_positions_only() -> None:
    result = fuse([hit(1, score=0.9)], [hit(2, score=50.0)], limit=2)
    assert ids(result) == [1, 2]  # a tie, broken by meaning
    assert result[0].score == result[1].score == 1 / (RRF_K + 1)


def test_one_list_empty() -> None:
    meaning = [hit(n) for n in range(1, 11)]
    assert ids(fuse(meaning, [], limit=8)) == list(range(1, 9))
    assert ids(fuse([], meaning, limit=8)) == list(range(1, 9))
    assert fuse([], [], limit=8) == []


def test_limit_beyond_the_results_returns_each_chunk_once() -> None:
    result = fuse([hit(1), hit(2), hit(1)], [hit(2), hit(3), hit(3)], limit=10)
    assert ids(result) == [2, 1, 3]


def test_ties_are_repeatable() -> None:
    by_words = [hit(n) for n in (9, 5, 7)]
    assert ids(fuse([], by_words, limit=3)) == [9, 5, 7]  # position decides first
    assert ids(fuse([hit(4)], [hit(6)], limit=2)) == [4, 6]
    assert ids(fuse([], [hit(6), hit(6)], limit=2)) == [6]


def test_the_hit_from_the_meaning_search_is_kept() -> None:
    from_meaning = Hit(1, DOC, "by meaning", "x", 0, 1, 3, 0.9)
    from_words = Hit(1, DOC, "by words", "x", 0, 1, 3, 7.0)
    (result,) = fuse([from_meaning], [from_words], limit=1)
    assert result.doc_title == "by meaning"
    assert result.score == 2 / (RRF_K + 1)


# --- Keyword search, against the database ---


@pytest.fixture
def put(session: Session, world, llm: FakeLLM):
    """Index passages for a tenant's document; returns the index version."""

    def put(*texts: str, tenant: str = "a", version: int | None = None) -> int:
        owner = getattr(world, tenant)
        document = getattr(world, f"doc_{tenant}")
        index_id = version or ensure_active_index(session, owner.id).id
        PgVectorStore(session).replace_document(
            tenant_id=owner.id,
            index_version_id=index_id,
            document_id=document.id,
            doc_title=document.title,
            doc_type="md",
            chunks=[
                NewChunk(text, n * 1000, n * 1000 + len(text), None, llm.embed_query("m", text))
                for n, text in enumerate(texts)
            ],
        )
        session.commit()
        return index_id

    return put


def words(session: Session, world, version: int, question: str, tenant: str = "a") -> list[str]:
    hits = PgVectorStore(session).keyword_search(
        tenant_id=getattr(world, tenant).id,
        index_version_id=version,
        question=question,
        limit=CANDIDATES,
    )
    return [h.content for h in hits]


PAY = "Error PAY-409 means the card was declined twice."
LUNCH = "The cafeteria serves lunch from noon."
BACKUPS = "Backups run every night and are kept for 35 days."


def test_any_word_of_the_question_is_enough(session, world, put) -> None:
    version = put(PAY, LUNCH, BACKUPS)
    # No chunk has every word: an all-words search would find nothing.
    found = words(session, world, version, "How long are backups kept, and when is lunch?")
    assert set(found) == {LUNCH, BACKUPS}


def test_an_exact_code_is_found(session, world, put) -> None:
    version = put(LUNCH, BACKUPS, PAY)
    assert words(session, world, version, "What does PAY-409 mean?")[0] == PAY
    assert words(session, world, version, "error pay 409")[0] == PAY  # through "pay"


def test_more_matching_words_rank_higher(session, world, put) -> None:
    one = "Backups are stored offsite."
    version = put(one, BACKUPS)
    assert words(session, world, version, "how long are backups kept every night") == [
        BACKUPS,
        one,
    ]


@pytest.mark.parametrize("question", ["What is the?", "", "   ", "?!", "🙂"])
def test_no_usable_words_finds_nothing(session, world, put, question) -> None:
    version = put(LUNCH)
    assert words(session, world, version, question) == []


@pytest.mark.parametrize(
    "special",
    ["O'Brien", "C:\\Temp\\run", "a&b", "x|y", "!important", "f(x)", "<b>", "wild*", "it's 🙂"],
)
def test_special_characters_are_safe_and_still_match(session, world, put, special) -> None:
    passage = f"The note mentions {special} once."
    version = put(LUNCH, passage)
    assert words(session, world, version, f"Where is {special} mentioned?")[0] == passage


def test_long_questions_are_cut_to_the_term_limit(session, world, put) -> None:
    version = put(LUNCH)
    filler = " ".join(f"word{n}" for n in range(MAX_QUERY_TERMS * 3))
    # The cap keeps the first words in alphabetical order, which "lunch" is among.
    assert words(session, world, version, f"{filler} lunch") == [LUNCH]
    assert words(session, world, version, f"{filler} zebra") == []


def test_only_the_given_tenant_and_version(session, world, put) -> None:
    version_a = put(PAY)
    put("Error PAY-409 in tenant b.", tenant="b")
    assert words(session, world, version_a, "PAY-409") == [PAY]
    assert words(session, world, version_a, "PAY-409", tenant="b") == []

    other = create_index_version(
        session,
        world.a.id,
        chunker="sentences-v1",
        chunk_size=500,
        overlap=50,
        embed_model="m",
    )
    session.commit()
    put("Error PAY-409 in the other version.", version=other.id)
    assert words(session, world, version_a, "PAY-409") == [PAY]
    assert words(session, world, other.id, "PAY-409") == ["Error PAY-409 in the other version."]


def test_the_version_is_a_literal(session, world, put) -> None:
    """As for vector search: a bound parameter would keep Postgres from using the partial
    vector index in hybrid queries planned together, and keeps the two searches alike."""
    put(LUNCH)
    statements = []
    execute = session.execute
    session.execute = lambda statement, *a, **k: (
        statements.append(statement) or execute(statement, *a, **k)
    )
    PgVectorStore(session).keyword_search(
        tenant_id=world.a.id, index_version_id=7, question="lunch", limit=5
    )
    del session.execute
    assert "index_version_id = 7" in str(statements[-1])


# --- retrieve() ---


@pytest.fixture
def hybrid(monkeypatch):
    monkeypatch.setattr(get_settings(), "search_mode", "hybrid")


def search_index(session: Session, tenant_id: UUID) -> SearchIndex:
    index = ensure_active_index(session, tenant_id)
    return SearchIndex(index.id, index.embed_model)


def test_vector_mode_is_unchanged(session, world, put, llm) -> None:
    put(PAY, LUNCH, BACKUPS)
    index = search_index(session, world.a.id)
    question = "When is lunch?"
    hits = retrieve(session, llm, tenant_id=world.a.id, question=question, index=index)
    direct = PgVectorStore(session).search(
        tenant_id=world.a.id,
        index_version_id=index.version_id,
        embedding=llm.embed_query("m", question),
        limit=8,
    )
    assert hits == direct


def test_hybrid_finds_the_code_that_meaning_misses(session, world, put, llm, hybrid) -> None:
    put(LUNCH, PAY)
    index = search_index(session, world.a.id)
    # A model that thinks the question is about lunch: by meaning, lunch comes first.
    llm.embed_query = lambda model, text: FakeLLM().embed_query(model, LUNCH)
    question = "What does PAY-409 mean?"

    def best(mode: str) -> str:
        (top,) = retrieve(
            session, llm, tenant_id=world.a.id, question=question, index=index, top_k=1, mode=mode
        )
        return top.content

    assert best("vector") == LUNCH
    assert best("hybrid") == PAY  # found by both searches, so it wins
    assert (
        retrieve(session, llm, tenant_id=world.a.id, question=question, index=index, top_k=1)[
            0
        ].content
        == PAY
    )  # the app's setting


def test_hybrid_with_no_matching_words_is_the_vector_result(
    session, world, put, llm, hybrid
) -> None:
    put(PAY, LUNCH, BACKUPS)
    index = search_index(session, world.a.id)
    question = "What is the?"
    by_meaning = retrieve(
        session, llm, tenant_id=world.a.id, question=question, index=index, mode="vector"
    )
    merged = retrieve(session, llm, tenant_id=world.a.id, question=question, index=index)
    assert [h.chunk_id for h in merged] == [h.chunk_id for h in by_meaning]


def test_follow_ups_are_searched_by_their_rewritten_question(
    client, session, world, put, llm, hybrid, monkeypatch
) -> None:
    put(PAY, LUNCH)
    searched: list[str] = []
    original = PgVectorStore.keyword_search

    def spy(self, **kwargs):
        searched.append(kwargs["question"])
        return original(self, **kwargs)

    monkeypatch.setattr(PgVectorStore, "keyword_search", spy)
    llm.reply = {"answerable": True, "answer": "Declined twice [S1]."}
    first = client.post(
        "/tenants/a/query", json={"question": "What is PAY-409?"}, headers=as_user("member_a")
    ).json()
    llm.next_replies = [{"question": "When does error PAY-409 happen?"}]
    body = client.post(
        "/tenants/a/query",
        json={"question": "When?", "conversationId": first["conversationId"]},
        headers=as_user("member_a"),
    ).json()
    assert searched == ["What is PAY-409?", "When does error PAY-409 happen?"]
    assert body["citations"][0]["snippet"].startswith("Error PAY-409")
