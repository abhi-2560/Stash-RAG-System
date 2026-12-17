"""Rating answers, and what org admins see of it."""

from uuid import uuid4

import pytest
from conftest import as_user
from sqlalchemy import select
from test_followups import ask, searchable  # noqa: F401

from app.db.models import QueryFeedback


@pytest.fixture
def answer(client, world, searchable):  # noqa: F811
    return ask(client, "How much leave?").json()


def rate(client, answer_id, rating, comment=None, user="member_a", slug="a"):
    return client.put(
        f"/tenants/{slug}/queries/{answer_id}/feedback",
        json={"rating": rating, "comment": comment},
        headers=as_user(user),
    )


def insights(client, path="", **params):
    url = f"/tenants/a/insights{path}"
    return client.get(url, params=params, headers=as_user("admin_a")).json()


def mine(client):
    return client.get("/tenants/a/queries", headers=as_user("member_a")).json()


def test_rating_changing_and_taking_back(client, session, answer):
    assert answer["rating"] is None
    assert rate(client, answer["id"], 1).status_code == 204
    assert mine(client)[0]["rating"] == 1
    assert rate(client, answer["id"], -1, "  It's 25 days  ").status_code == 204
    assert mine(client)[0]["rating"] == -1
    session.rollback()
    assert session.scalars(select(QueryFeedback.comment)).all() == ["It's 25 days"]
    assert rate(client, answer["id"], None).status_code == 204
    assert mine(client)[0]["rating"] is None
    assert session.scalars(select(QueryFeedback)).all() == []


@pytest.mark.parametrize("user", ["admin_a", "owner"])
def test_only_the_person_who_asked_can_rate(client, answer, user):
    assert rate(client, answer["id"], 1, user=user).status_code == 404
    assert mine(client)[0]["rating"] is None


def test_another_tenants_answer_is_out_of_reach(client, answer):
    assert rate(client, answer["id"], 1, user="member_b").status_code == 403
    assert rate(client, answer["id"], 1, user="member_b", slug="b").status_code == 404
    assert rate(client, uuid4(), 1).status_code == 404


def test_only_answers_can_be_rated(client, world, searchable):  # noqa: F811
    searchable.reply = {"answerable": False, "answer": ""}
    refused = ask(client, "What is the CEO's shoe size?").json()
    assert rate(client, refused["id"], -1).status_code == 404


@pytest.mark.parametrize(
    "body", [{"rating": 0}, {"rating": 2}, {}, {"rating": 1, "comment": "x" * 1001}]
)
def test_bad_ratings_are_rejected(client, answer, body):
    url = f"/tenants/a/queries/{answer['id']}/feedback"
    assert client.put(url, json=body, headers=as_user("member_a")).status_code == 422


def test_admins_see_what_did_not_help_with_the_answer(client, answer, searchable):  # noqa: F811
    good = ask(client, "How much for contractors?").json()
    ask(client, "Not rated")
    rate(client, good["id"], 1)
    rate(client, answer["id"], -1, "It's 25 days")

    assert insights(client)["notHelpful"] == 1
    assert insights(client)["answered"] == 3
    (row,) = insights(client, "/questions", notHelpful=True)
    assert (row["question"], row["rating"], row["comment"], row["answer"]) == (
        "How much leave?",
        -1,
        "It's 25 days",
        "24 days [S1]",
    )
    others = [r for r in insights(client, "/questions") if r["rating"] != -1]
    assert [(r["rating"], r["answer"]) for r in others] == [(None, None), (1, None)]
