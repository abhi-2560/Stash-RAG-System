"""Answers sent while they are written. What is shown early must never be taken back."""

import json

import anyio
import pytest
from conftest import as_user
from sqlalchemy import select
from test_followups import searchable  # noqa: F401

from app.api.query import closing
from app.db.models import Query
from app.providers.llm import LLMError, LLMUnavailable
from app.rag.prompt import cited_so_far
from app.rag.service import NO_ANSWER

LONG = (
    'Employees get **24 days** [S1].\n\nContractors get 12 [ S1 ; S9 ]. Ask "HR" \u2013 caf\u00e9.'
)


def stream(client, question="How much leave?", user="member_a", **body):
    response = client.post(
        "/tenants/a/query/stream", json={"question": question, **body}, headers=as_user(user)
    )
    assert response.status_code == 200, response.text
    return [json.loads(line) for line in response.text.splitlines()]


def shown(events) -> str:
    return "".join(e["text"] for e in events if e["type"] == "text")


# --- What may be shown early ---


def raw(answer: str, answerable: bool = True) -> str:
    return json.dumps({"answerable": answerable, "answer": answer})


def test_every_prefix_is_a_prefix_of_the_end_and_ends_in_a_citation() -> None:
    reply = raw(LONG)
    final, _ = cited_so_far(reply, 1)
    seen = {cited_so_far(reply[:end], 1)[0] for end in range(len(reply) + 1)}
    assert all(final.startswith(text) for text in seen)
    assert seen == {
        "",
        "Employees get **24 days** [S1]",
        "Employees get **24 days** [S1].\n\nContractors get 12 [S1]",
    }


@pytest.mark.parametrize(
    "reply",
    [
        raw("An answer without any source."),
        raw("Cites something that isn't there [S7]."),
        raw("Refused, whatever it says [S1].", answerable=False),
        '{"answer": "Wrong order [S1].", "answerable": true}',
        '{"answerable": true',
        "",
    ],
)
def test_nothing_is_shown_of_what_may_be_discarded(reply) -> None:
    assert cited_so_far(reply, 3) == ("", [])


@pytest.mark.parametrize("cut", ["\\", "\\u", "\\u00e"])
def test_a_cut_escape_is_left_out(cut) -> None:
    text, cited = cited_so_far('{"answerable": true, "answer": "Caf\\u00e9 [S1] and ' + cut, 1)
    assert (text, cited) == ("Café [S1]", [1])


# --- The endpoint ---


def test_the_pieces_add_up_to_the_answer(client, session, world, searchable):  # noqa: F811
    searchable.reply = {"answerable": True, "answer": LONG}
    events = stream(client)
    assert events[0] == {"type": "search", "searchQuery": None}
    assert len([e for e in events if e["type"] == "text"]) == 2
    done = events[-1]
    assert done["type"] == "done"
    assert done["answer"]["answer"].startswith(shown(events))
    assert [c["marker"] for e in events if e["type"] == "text" for c in e["citations"]] == ["S1"]
    assert [c["marker"] for c in done["answer"]["citations"]] == ["S1"]
    saved = session.scalars(select(Query)).one()
    assert (str(saved.id), saved.answer) == (done["answer"]["id"], done["answer"]["answer"])


def test_streamed_and_plain_answers_are_the_same(client, world, searchable):  # noqa: F811
    searchable.reply = {"answerable": True, "answer": LONG}
    plain = client.post(
        "/tenants/a/query", json={"question": "How much leave?"}, headers=as_user("member_a")
    ).json()
    streamed = stream(client)[-1]["answer"]
    different = {"id", "conversationId", "latencyMs"}
    assert {k: v for k, v in plain.items() if k not in different} == {
        k: v for k, v in streamed.items() if k not in different
    }


def test_an_uncited_answer_is_asked_for_again_and_never_shown(
    client,
    world,
    searchable,  # noqa: F811
):
    searchable.next_replies = [{"answerable": True, "answer": "Forgot the source."}]
    events = stream(client)
    assert shown(events) == "24 days [S1]"
    searchable.next_replies = [{"answerable": True, "answer": "Forgot."}] * 2
    events = stream(client)
    assert shown(events) == ""
    assert events[-1]["answer"]["answer"] == NO_ANSWER


def test_a_follow_up_says_what_is_searched_for_first(client, world, searchable):  # noqa: F811
    chat = stream(client)[-1]["answer"]["conversationId"]
    searchable.next_replies = [{"question": "How much leave do contractors get?"}]
    events = stream(client, "And contractors?", conversationId=chat)
    assert events[0] == {"type": "search", "searchQuery": "How much leave do contractors get?"}


@pytest.mark.parametrize(("error", "status"), [(LLMUnavailable, 503), (LLMError, 502)])
def test_failures_are_told_in_the_stream_and_saved(
    client,
    session,
    world,
    searchable,  # noqa: F811
    error,
    status,
):
    searchable.error = error("upstream detail")
    events = stream(client)
    assert (events[-1]["type"], events[-1]["status"]) == ("error", status)
    assert "upstream" not in json.dumps(events)
    assert session.scalars(select(Query.outcome)).all() == ["error"]


def test_errors_before_the_start_have_their_own_status(client, world, searchable):  # noqa: F811
    chat = stream(client)[-1]["answer"]["conversationId"]
    url, body = "/tenants/a/query/stream", {"question": "x", "conversationId": chat}
    assert client.post(url, json=body, headers=as_user("admin_a")).status_code == 404
    assert client.post(url, json={"question": ""}, headers=as_user("admin_a")).status_code == 422
    assert client.post(url, json={"question": "x"}, headers=as_user("member_b")).status_code == 403


def test_leaving_stops_the_work() -> None:
    log = []

    def work():
        try:
            for n in range(100):
                log.append(n)
                yield str(n)
        finally:
            log.append("stopped")

    async def leave_after_two():
        chunks = closing(work())
        assert [await anext(chunks), await anext(chunks)] == ["0", "1"]
        await chunks.aclose()

    anyio.run(leave_after_two)
    assert log == [0, 1, "stopped"]


def test_an_answer_that_breaks_off_is_fetched_again(client, session, world, searchable):  # noqa: F811
    whole = searchable.stream_json

    def breaks(*args, **kwargs):
        for raw in whole(*args, **kwargs):
            yield raw
            if "[S1]" in raw:
                raise LLMUnavailable("busy halfway")

    searchable.stream_json = breaks
    searchable.reply = {"answerable": True, "answer": LONG}
    events = stream(client)
    assert shown(events) == "Employees get **24 days** [S1]"
    assert events[-1]["type"] == "done"
    assert events[-1]["answer"]["answer"].endswith("caf\u00e9.")
    assert session.scalars(select(Query.outcome)).all() == ["answered"]
