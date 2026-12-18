"""The usage ledger: every paid call is counted, and the super admin sees it per tenant."""

from datetime import UTC, datetime
from decimal import Decimal

import pytest
from conftest import as_user
from sqlalchemy import select
from test_followups import ask, searchable  # noqa: F401

from app.db.models import Query, UsageEvent
from app.providers.llm import LLMError, LLMUnavailable
from app.rag import service as rag
from app.usage.metering import MeteredLLM, estimate_tokens
from app.usage.service import cost_of

ANSWER_MODEL = "fake-model"


def events(session, kind="question"):
    session.rollback()
    rows = session.scalars(
        select(UsageEvent).where(UsageEvent.kind == kind).order_by(UsageEvent.id)
    )
    return list(rows)


def of(session, model=ANSWER_MODEL):
    return [(e.tokens_in, e.tokens_out, e.estimated) for e in events(session) if e.model == model]


def test_prices() -> None:
    assert cost_of("gemini-3.5-flash-lite", 1_000_000, 100_000) == Decimal("0.55")
    assert cost_of("gemini-embedding-001", 2_000_000, 0) == Decimal("0.3")
    assert cost_of("a-model-nobody-priced", 1, 1) is None


def test_a_question_records_the_search_and_the_answer(client, session, world, searchable):  # noqa: F811
    ask(client, "How much leave?")
    search, answer = events(session)
    assert (search.tokens_in, search.tokens_out, search.estimated) == (
        estimate_tokens("How much leave?"),
        0,
        True,
    )
    assert (answer.model, answer.tokens_in, answer.tokens_out, answer.estimated) == (
        ANSWER_MODEL,
        100,
        10,
        False,
    )
    assert answer.cost_usd is None  # the test's model has no price
    assert answer.tenant_id == world.a.id


def test_every_attempt_and_the_rewrite_count(client, session, world, searchable):  # noqa: F811
    chat = ask(client, "How much leave?").json()["conversationId"]
    searchable.next_replies = [
        {"question": "How much leave for contractors?"},
        {"answerable": True, "answer": "no source, so asked again"},
    ]
    ask(client, "And contractors?", chat)
    assert of(session)[-1] == (300, 30, False)  # rewrite + two answer attempts


@pytest.mark.parametrize("error", [LLMUnavailable, LLMError])
def test_a_failed_question_still_counts_what_was_used(client, session, searchable, error):  # noqa: F811
    real = searchable.generate_json

    def fails(*args, **kwargs):
        raise error("no")

    searchable.generate_json = fails
    assert ask(client, "How much leave?").status_code in (502, 503)
    searchable.generate_json = real
    (search,) = events(session)
    assert search.model != ANSWER_MODEL


def test_a_stopped_answer_is_counted_though_no_question_is_saved(session, world, searchable):  # noqa: F811
    searchable.reply = {"answerable": True, "answer": "One [S1]. Two [S1]. Three [S1]."}
    steps = rag.ask_steps(
        session,
        searchable,
        tenant_id=world.a.id,
        user_id=world.member_a.id,
        question="How much leave?",
        model=ANSWER_MODEL,
        stream=True,
    )
    for step in steps:
        if isinstance(step, rag.Text):
            break
    steps.close()
    assert session.scalars(select(Query)).all() == []
    ((tokens_in, tokens_out, estimated),) = of(session)
    assert tokens_in > 0 and tokens_out > 0 and estimated


def test_a_finished_stream_has_the_real_counts(client, session, searchable):  # noqa: F811
    client.post(
        "/tenants/a/query/stream",
        json={"question": "How much leave?"},
        headers=as_user("member_a"),
    )
    assert of(session) == [(100, 10, False)]


def test_the_meter_counts_each_embedding_request(llm) -> None:
    meter = MeteredLLM(llm)
    meter.embed_documents("e", ["x" * 20_000, "y" * 20_000], title="t")
    calls = meter.drain()
    assert [(c.model, c.tokens_in, c.estimated) for c in calls] == [("e", 4762, True)] * 2
    assert meter.drain() == []


# --- The report ---


def usage(client, user="owner", **params):
    return client.get("/admin/usage", params=params, headers=as_user(user))


def add(session, tenant, cost, when=None, model="m", kind="question"):
    event = UsageEvent(
        tenant_id=tenant.id,
        kind=kind,
        model=model,
        tokens_in=10,
        tokens_out=5,
        cost_usd=cost,
        **({"created_at": when} if when else {}),
    )
    session.add(event)
    session.commit()


def test_report_by_tenant_and_month(client, session, world):
    add(session, world.b, Decimal("0.5"))
    add(session, world.a, Decimal("0.25"))
    add(session, world.a, Decimal("0.25"))
    add(session, world.a, Decimal("2"), when=datetime(2026, 3, 31, 23, 59, tzinfo=UTC))
    add(session, world.a, Decimal("4"), when=datetime(2026, 4, 1, tzinfo=UTC))

    now = usage(client).json()
    assert now["month"] == datetime.now(UTC).strftime("%Y-%m")
    rows = {t["slug"]: t for t in now["tenants"]}
    assert (rows["a"]["costUsd"], rows["a"]["tokensIn"], rows["a"]["tokensOut"]) == (0.5, 20, 10)
    assert (rows["a"]["documents"], rows["a"]["people"], rows["a"]["storageBytes"]) == (1, 2, 1)
    assert rows["b"]["costUsd"] == 0.5

    march = usage(client, month="2026-03").json()["tenants"]
    assert [(t["slug"], t["costUsd"]) for t in march] == [("a", 2.0), ("b", 0)]


def test_use_without_a_price_is_marked(client, session, world):
    add(session, world.a, None)
    rows = {t["slug"]: t["unpriced"] for t in usage(client).json()["tenants"]}
    assert rows == {"a": True, "b": False}


def test_deleting_a_document_keeps_what_it_cost(client, session, world):
    add(session, world.a, Decimal("1"), kind="document")
    url = f"/tenants/a/documents/{world.doc_a.id}"
    assert client.delete(url, headers=as_user("admin_a")).status_code == 204
    rows = {t["slug"]: t for t in usage(client).json()["tenants"]}
    assert (rows["a"]["documents"], rows["a"]["costUsd"]) == (0, 1.0)


@pytest.mark.parametrize("user", ["admin_a", "member_a"])
def test_only_the_super_admin(client, world, user):
    assert usage(client, user=user).status_code == 403


@pytest.mark.parametrize("month", ["2026", "2026-13", "1999-01", "x"])
def test_bad_months_are_rejected(client, world, month):
    assert usage(client, month=month).status_code == 422
