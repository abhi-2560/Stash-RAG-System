"""Org admins see what their people ask, including questions that failed. The super admin
reads the audit log."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from conftest import as_user
from sqlalchemy import select

from app.db.models import AuditLog, Conversation, Query
from app.documents.indexes import ensure_active_index
from app.providers.llm import LLMError, LLMQuotaExhausted, LLMUnavailable


def add(session, tenant, user, question, outcome, days_ago=0):
    conversation = Conversation(tenant_id=tenant.id, user_id=user.id, title=question)
    session.add(conversation)
    session.flush()
    query = Query(
        tenant_id=tenant.id,
        user_id=user.id,
        conversation_id=conversation.id,
        question=question,
        outcome=outcome,
        model="m",
        error="provider said something private" if outcome == "error" else None,
        created_at=datetime.now(UTC) - timedelta(days=days_ago),
    )
    session.add(query)
    session.commit()
    return query


@pytest.fixture
def asked(session, world):
    add(session, world.a, world.member_a, "old one", "answered", days_ago=60)
    add(session, world.a, world.member_a, "backups?", "answered", days_ago=3)
    add(session, world.a, world.member_a, "parking?", "no_answer", days_ago=2)
    add(session, world.a, world.admin_a, "leave?", "error", days_ago=1)
    add(session, world.b, world.member_b, "b's secret question", "no_answer", days_ago=1)


def get(client, path="", user="admin_a", slug="a", **params):
    return client.get(f"/tenants/{slug}/insights{path}", params=params, headers=as_user(user))


# --- Saving failed questions ---


@pytest.mark.parametrize(
    ("error", "status"), [(LLMUnavailable, 503), (LLMQuotaExhausted, 503), (LLMError, 502)]
)
def test_a_question_the_model_fails_on_is_saved(client, session, llm, world, error, status):
    ensure_active_index(session, world.a.id)
    session.commit()
    llm.error = error("upstream detail")
    response = client.post(
        "/tenants/a/query", json={"question": "Are we open?"}, headers=as_user("member_a")
    )
    assert response.status_code == status
    assert "upstream" not in response.text
    session.rollback()
    saved = session.scalars(select(Query)).one()
    assert (saved.question, saved.outcome, saved.answer) == ("Are we open?", "error", None)
    assert saved.user_id == world.member_a.id
    assert saved.error == f"{error.__name__}: upstream detail"


def test_failed_questions_stay_out_of_the_askers_own_history(client, world, asked):
    mine = client.get("/tenants/a/queries", headers=as_user("admin_a"))
    assert mine.json() == []


# --- Insights ---


def test_summary_counts_the_period(client, world, asked):
    assert get(client).json() == {"answered": 1, "noAnswer": 1, "error": 1, "notHelpful": 0}
    assert get(client, days=90).json() == {
        "answered": 2,
        "noAnswer": 1,
        "error": 1,
        "notHelpful": 0,
    }


def test_empty_summary(client, world):
    assert get(client).json() == {"answered": 0, "noAnswer": 0, "error": 0, "notHelpful": 0}


def test_questions_come_with_who_asked_and_nothing_private(client, world, asked):
    rows = get(client, "/questions").json()
    assert [(r["question"], r["outcome"], r["askerEmail"]) for r in rows] == [
        ("leave?", "error", "admin_a@example.com"),
        ("parking?", "no_answer", "member_a@example.com"),
        ("backups?", "answered", "member_a@example.com"),
    ]
    assert set(rows[0]) == {
        "id",
        "question",
        "searchQuery",
        "outcome",
        "createdAt",
        "bySuperAdmin",
        "askerName",
        "askerEmail",
        "rating",
        "comment",
        "answer",
    }
    assert [r["answer"] for r in rows] == [None, None, None]


def test_filtering_and_paging(client, world, asked):
    only = get(client, "/questions", outcome="no_answer").json()
    assert [r["question"] for r in only] == ["parking?"]
    first = get(client, "/questions", limit=2).json()
    rest = get(client, "/questions", before=first[-1]["id"]).json()
    assert [r["question"] for r in rest] == ["backups?"]
    assert get(client, "/questions", before=str(uuid4())).json() == []


@pytest.mark.parametrize("path", ["", "/questions"])
def test_only_the_tenants_own_admins_may_look(client, world, asked, path):
    assert get(client, path, user="member_a").status_code == 403
    assert get(client, path, user="admin_b").status_code == 403


def test_the_super_admin_may_look_which_is_audited(client, session, world, asked):
    assert get(client, user="owner").status_code == 200
    session.rollback()
    assert session.scalars(select(AuditLog.action)).all() == ["tenant.enter"]


def test_the_super_admins_own_questions_dont_reveal_their_email(client, session, world):
    add(session, world.a, world.owner, "testing", "answered")
    (row,) = get(client, "/questions").json()
    assert (row["bySuperAdmin"], row["askerName"], row["askerEmail"]) == (True, None, None)


# --- Audit log ---


@pytest.fixture
def history(client, world):
    owner, admin = as_user("owner"), as_user("admin_a")
    body = {"email": "new@example.com", "persona": "org_member"}
    assert client.post("/tenants/a/invitations", json=body, headers=admin).status_code == 201
    url = f"/tenants/a/members/{world.member_a.id}/status"
    assert client.put(url, json={"status": "disabled"}, headers=admin).status_code == 200
    url = f"/tenants/a/documents/{world.doc_a.id}"
    assert client.delete(url, headers=admin).status_code == 204
    rename = {"name": "Bee"}
    assert client.patch("/admin/tenants/b", json=rename, headers=owner).status_code == 200
    assert client.get("/tenants/b/documents", headers=owner).status_code == 200


def log(client, **params):
    response = client.get("/admin/audit-log", params=params, headers=as_user("owner"))
    assert response.status_code == 200, response.text
    return response.json()


def test_changes_newest_first_with_names_resolved(client, world, history):
    assert [(e["action"], e["actorEmail"], e["tenantName"], e["target"]) for e in log(client)] == [
        ("tenant.update", "owner@example.com", "Bee", None),
        ("document.delete", "admin_a@example.com", "A", "Doc a"),
        ("user.disable", "admin_a@example.com", "A", "member_a@example.com"),
        ("invitation.create", "admin_a@example.com", "A", "new@example.com"),
    ]


def test_visits_are_shown_only_when_asked_for(client, world, history):
    (visit,) = log(client, category="visits")
    assert (visit["action"], visit["target"]) == ("tenant.enter", "GET /tenants/b/documents")


def test_filtering_by_category_and_organization(client, world, history):
    assert [e["action"] for e in log(client, category="people")] == ["user.disable"]
    assert [e["action"] for e in log(client, tenant="b")] == ["tenant.update"]


def test_paging(client, world, history):
    first = log(client, limit=3)
    assert [e["action"] for e in log(client, before=first[-1]["id"])] == ["invitation.create"]


@pytest.mark.parametrize("user", ["admin_a", "member_a"])
def test_only_the_super_admin_reads_it(client, world, user):
    assert client.get("/admin/audit-log", headers=as_user(user)).status_code == 403


def test_deleting_a_document_that_isnt_there_records_nothing(client, session, world):
    url = f"/tenants/a/documents/{uuid4()}"
    assert client.delete(url, headers=as_user("admin_a")).status_code == 404
    session.rollback()
    assert session.scalars(select(AuditLog)).all() == []
