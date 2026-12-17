"""Questions that follow on from earlier ones, and the chats that hold them."""

from uuid import uuid4

import pytest
from conftest import as_user
from sqlalchemy import select

from app.db.models import Chunk, Conversation, Query
from app.documents.indexes import ensure_active_index
from app.providers.llm import LLMError, LLMUnavailable
from app.rag import followup

ANSWER = {"answerable": True, "answer": "24 days [S1]"}


@pytest.fixture
def searchable(session, world, llm):
    """Tenant a has one indexed passage, so questions reach the model."""
    index = ensure_active_index(session, world.a.id)
    content = "Employees get 24 days of leave. Contractors get 12 days of leave."
    session.add(
        Chunk(
            tenant_id=world.a.id,
            document_id=world.doc_a.id,
            index_version_id=index.id,
            content=content,
            char_start=0,
            char_end=len(content),
            embedding=llm.embed_query("m", content),
            doc_title="Leave",
            doc_type="md",
        )
    )
    session.commit()
    llm.reply = ANSWER
    return llm


def ask(client, question, chat=None, user="member_a"):
    body = {"question": question} | ({"conversationId": str(chat)} if chat else {})
    return client.post("/tenants/a/query", json=body, headers=as_user(user))


def chats(client, user="member_a"):
    return client.get("/tenants/a/conversations", headers=as_user(user)).json()


def test_the_first_question_is_not_rewritten(client, world, searchable):
    body = ask(client, "How much leave do employees get?").json()
    assert body["searchQuery"] is None
    assert len(searchable.prompts) == 1  # the answer only


def test_a_follow_up_is_completed_searched_for_and_saved(client, session, world, searchable):
    chat = ask(client, "How much leave do employees get?").json()["conversationId"]
    searchable.next_replies = [{"question": "How much leave do contractors get?"}]
    body = ask(client, "And for contractors?", chat).json()

    assert body["searchQuery"] == "How much leave do contractors get?"
    assert body["conversationId"] == chat
    rewrite_prompt, answer_prompt = searchable.prompts[-2:]
    assert "User: How much leave do employees get?" in rewrite_prompt
    assert rewrite_prompt.endswith("Latest message: And for contractors?")
    assert answer_prompt.endswith("Question: How much leave do contractors get?")
    saved = session.scalars(select(Query).where(Query.search_query.is_not(None))).one()
    assert saved.question == "And for contractors?"
    assert saved.tokens_in == 200  # the rewrite is paid for too


def test_earlier_answers_never_reach_the_answer_prompt(client, world, searchable):
    searchable.reply = {"answerable": True, "answer": "ZEBRA policy applies [S1]"}
    chat = ask(client, "What applies?").json()["conversationId"]
    searchable.next_replies = [{"question": "Why does it apply?"}]
    ask(client, "why?", chat)
    assert "ZEBRA" in searchable.prompts[-2]
    assert "ZEBRA" not in searchable.prompts[-1]


@pytest.mark.parametrize("reply", ["thanks", "  Thanks ", "", "x" * 2001])
def test_an_unchanged_or_unusable_rewrite_is_ignored(client, world, searchable, reply):
    chat = ask(client, "How much leave?").json()["conversationId"]
    searchable.next_replies = [{"question": reply}]
    assert ask(client, "thanks", chat).json()["searchQuery"] is None


def test_if_the_rewrite_fails_the_question_is_asked_as_typed(client, world, searchable):
    chat = ask(client, "How much leave?").json()["conversationId"]
    real = searchable.generate_json

    def flaky(model, *, system, prompt, schema):
        if schema is followup.SCHEMA:
            raise LLMError("no rewrite today")
        return real(model, system=system, prompt=prompt, schema=schema)

    searchable.generate_json = flaky
    response = ask(client, "And for contractors?", chat)
    assert response.status_code == 200
    assert response.json()["searchQuery"] is None
    assert searchable.prompts[-1].endswith("Question: And for contractors?")


def test_only_the_last_five_turns_are_sent():
    turns = [followup.Turn(f"question {n}", f"answer {n}") for n in range(8)]
    prompt = followup.build_prompt(turns, "why?")
    assert "question 2" not in prompt
    assert "question 3" in prompt and "question 7" in prompt


def test_failed_questions_are_not_context(client, session, world, searchable):
    chat = ask(client, "How much leave?").json()["conversationId"]
    searchable.error = LLMUnavailable("busy")
    assert ask(client, "broken one", chat).status_code == 503
    searchable.error = None
    searchable.next_replies = [{"question": "How much leave for contractors?"}]
    ask(client, "And contractors?", chat)
    assert "broken one" not in searchable.prompts[-2]


def test_other_chats_are_not_context(client, world, searchable):
    ask(client, "How do I reset the VPN?")
    chat = ask(client, "How much leave?").json()["conversationId"]
    searchable.next_replies = [{"question": "How much leave for contractors?"}]
    ask(client, "And contractors?", chat)
    assert "VPN" not in searchable.prompts[-2]


# --- Whose chat ---


def test_a_new_chat_can_bring_its_own_id_and_retrying_reuses_it(client, session, world, searchable):
    chat = uuid4()
    searchable.error = LLMUnavailable("busy")
    assert ask(client, "How much leave?", chat).status_code == 503
    searchable.error = None
    assert ask(client, "How much leave?", chat).json()["conversationId"] == str(chat)
    assert session.scalars(select(Conversation.id)).all() == [chat]


@pytest.mark.parametrize("intruder", ["admin_a", "owner"])
def test_nobody_else_can_ask_in_it_read_it_or_rename_it(client, world, searchable, intruder):
    chat = ask(client, "How much leave?").json()["conversationId"]
    assert ask(client, "And contractors?", chat, user=intruder).status_code == 404
    headers = as_user(intruder)
    read = client.get("/tenants/a/queries", params={"conversationId": chat}, headers=headers)
    assert read.json() == []
    url = f"/tenants/a/conversations/{chat}"
    assert client.patch(url, json={"title": "mine now"}, headers=headers).status_code == 404
    assert chats(client, user=intruder) == []


def test_an_id_from_another_tenant_is_refused(client, session, world, searchable):
    theirs = Conversation(tenant_id=world.b.id, user_id=world.member_b.id, title="b's chat")
    session.add(theirs)
    session.commit()
    assert ask(client, "How much leave?", theirs.id).status_code == 404


# --- The list ---


def test_chats_are_listed_by_last_use_with_a_title(client, world, searchable):
    first = ask(client, "How   much leave?").json()["conversationId"]
    second = ask(client, "x" * 200).json()["conversationId"]
    listed = chats(client)
    assert {c["id"]: c["title"] for c in listed} == {
        first: "How much leave?",
        second: "x" * 79 + "…",
    }


def test_a_chat_with_only_failures_is_not_listed(client, world, searchable):
    searchable.error = LLMUnavailable("busy")
    ask(client, "How much leave?")
    assert chats(client) == []


def test_reading_one_chat(client, world, searchable):
    chat = ask(client, "How much leave?").json()["conversationId"]
    ask(client, "How do I reset the VPN?")
    rows = client.get(
        "/tenants/a/queries", params={"conversationId": chat}, headers=as_user("member_a")
    ).json()
    assert [(r["question"], r["conversationId"]) for r in rows] == [("How much leave?", chat)]


def test_renaming(client, world, searchable):
    chat = ask(client, "How much leave?").json()["conversationId"]
    url, headers = f"/tenants/a/conversations/{chat}", as_user("member_a")
    assert (
        client.patch(url, json={"title": "  Leave  "}, headers=headers).json()["title"] == "Leave"
    )
    assert [c["title"] for c in chats(client)] == ["Leave"]
    for bad in ("", "   ", "x" * 201):
        assert client.patch(url, json={"title": bad}, headers=headers).status_code == 422


def test_insights_show_what_a_follow_up_stood_for(client, world, searchable):
    chat = ask(client, "How much leave?").json()["conversationId"]
    searchable.next_replies = [{"question": "How much leave for contractors?"}]
    ask(client, "And contractors?", chat)
    rows = client.get("/tenants/a/insights/questions", headers=as_user("admin_a")).json()
    assert {r["question"]: r["searchQuery"] for r in rows} == {
        "How much leave?": None,
        "And contractors?": "How much leave for contractors?",
    }
