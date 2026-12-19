"""Who can reach what through the API."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from conftest import as_user
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth.dependencies import NO_INVITATION, ONLY_ORG_ADMINS
from app.db.models import AuditLog, Invitation, User
from app.main import app
from app.tenants import service as tenants


def audit(session: Session) -> list[tuple[str, str | None]]:
    session.rollback()  # only what the routes committed counts
    return [
        (r.action, r.target_id) for r in session.scalars(select(AuditLog).order_by(AuditLog.id))
    ]


def api_routes() -> list[tuple[str, str]]:
    """Every method and path, read from the OpenAPI spec."""
    return [
        (method.upper(), path) for path, ops in app.openapi()["paths"].items() for method in ops
    ]


def fill(path: str, slug: str = "a") -> str:
    values = {
        "tenant_slug": slug,
        "document_id": uuid4(),
        "user_id": uuid4(),
        "invitation_id": uuid4(),
        "conversation_id": uuid4(),
        "query_id": uuid4(),
    }
    return path.format(**values)


def invite(session: Session, tenant, email: str, persona: str = "org_member", by=None):
    invitation = tenants.create_invitation(
        session, tenant_id=tenant.id, email=email, persona=persona, invited_by=by.id
    )
    session.commit()
    return invitation


# --- Signing in ---


def test_every_route_except_health_requires_a_token(client: TestClient, world) -> None:
    routes = [(m, p) for m, p in api_routes() if p != "/health"]
    assert len(routes) >= 9
    for method, path in routes:
        for headers in ({}, {"Authorization": "Bearer bad"}, {"Authorization": "Basic user_owner"}):
            response = client.request(method, fill(path), headers=headers)
            assert response.status_code == 401, (method, path, headers)


def test_sign_in_without_an_invitation_creates_no_user(client, session, world) -> None:
    response = client.get("/me", headers=as_user("stranger"))
    assert (response.status_code, response.json()["detail"]) == (403, NO_INVITATION)
    assert tenants.get_user_by_clerk_id(session, "user_stranger") is None


def test_first_sign_in_accepts_the_invitation_once(client, session, world) -> None:
    invitation = invite(session, world.a, "User_New@Example.com", by=world.owner)
    assert invitation.email == "user_new@example.com"
    for _ in range(2):
        body = client.get("/me", headers=as_user("new")).json()
        assert body == {
            "id": body["id"],
            "email": "user_new@example.com",
            "name": "New",
            "persona": "org_member",
            "tenant": {"id": str(world.a.id), "slug": "a", "name": "A", "status": "active"},
        }
    session.rollback()
    user = tenants.get_user_by_clerk_id(session, "user_new")
    session.refresh(invitation)
    assert (invitation.status, invitation.accepted_by) == ("accepted", user.id)
    assert user.last_seen_at is not None
    assert client.get("/tenants/a/documents", headers=as_user("new")).status_code == 200
    assert client.get("/tenants/b/documents", headers=as_user("new")).status_code == 403
    assert audit(session) == [("invitation.accept", str(invitation.id))]


@pytest.mark.parametrize("change", ["expired", "revoked"])
def test_closed_invitations_are_not_accepted(client, session, world, change) -> None:
    invitation = invite(session, world.a, "user_new@example.com", by=world.owner)
    if change == "expired":
        invitation.expires_at = datetime.now(UTC) - timedelta(seconds=1)
    else:
        tenants.revoke_invitation(invitation)
    session.commit()
    assert client.get("/me", headers=as_user("new")).status_code == 403
    assert tenants.get_user_by_clerk_id(session, "user_new") is None


@pytest.mark.parametrize(
    ("token", "status"),
    [("clerk-down", 503), ("user_deleted", 401), ("user_noemail", 403)],
)
def test_failed_sign_in_creates_no_user(client, session, token, status) -> None:
    response = client.get("/me", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == status
    assert session.scalars(select(User)).all() == []


def test_me(client: TestClient, world) -> None:
    admin = client.get("/me", headers=as_user("admin_a")).json()
    assert (admin["persona"], admin["tenant"]["slug"]) == ("org_admin", "a")
    owner = client.get("/me", headers=as_user("owner")).json()
    assert (owner["persona"], owner["tenant"]) == ("super_admin", None)


def test_my_profile(client: TestClient, world) -> None:
    member = client.get("/me/profile", headers=as_user("member_a")).json()
    assert member["email"] == "member_a@example.com"
    assert member["persona"] == "org_member"
    assert member["status"] == "active"
    assert member["clerkUserId"] == "user_member_a"
    assert member["tenant"]["slug"] == "a"
    assert member["permissions"] == ["documents:read", "query:run"]
    assert member["createdAt"] is not None

    owner = client.get("/me/profile", headers=as_user("owner")).json()
    assert owner["persona"] == "super_admin"
    assert owner["tenant"] is None
    assert "members:disable" not in owner["permissions"]
    assert "insights:read" in owner["permissions"]


def test_disabled_user_is_refused_everywhere(client, session, world) -> None:
    world.member_a.status = "disabled"
    world.member_a.disabled_at = datetime.now(UTC)
    world.member_a.disabled_by = world.admin_a.id
    session.commit()
    for path in ("/me", "/tenants/a/documents"):
        response = client.get(path, headers=as_user("member_a"))
        assert (response.status_code, response.json()["detail"]) == (
            403,
            "Your account has been disabled.",
        )


# --- Inside a tenant ---


@pytest.mark.parametrize("name", ["admin_a", "member_a"])
def test_members_see_only_their_tenants_documents(client, session, world, name) -> None:
    headers = as_user(name)
    listed = client.get("/tenants/a/documents", headers=headers).json()
    assert [d["id"] for d in listed] == [str(world.doc_a.id)]
    assert client.get(f"/tenants/a/documents/{world.doc_a.id}", headers=headers).status_code == 200

    assert client.get("/tenants/b/documents", headers=headers).status_code == 403
    assert client.get(f"/tenants/b/documents/{world.doc_b.id}", headers=headers).status_code == 403
    # Another tenant's document ID under their own tenant.
    assert client.get(f"/tenants/a/documents/{world.doc_b.id}", headers=headers).status_code == 404
    assert audit(session) == []


def test_another_tenants_user_gets_no_access(client: TestClient, world) -> None:
    existing = client.get("/tenants/a/documents", headers=as_user("member_b"))
    missing = client.get("/tenants/nope/documents", headers=as_user("member_b"))
    assert existing.status_code == missing.status_code == 403
    assert existing.json() == missing.json()


def test_members_read_and_ask_but_change_no_documents(client, session, world) -> None:
    member, doc = as_user("member_a"), f"/tenants/a/documents/{world.doc_a.id}"
    for method, path in [
        ("POST", "/tenants/a/documents"),
        ("POST", f"{doc}/retry"),
        ("DELETE", doc),
    ]:
        response = client.request(method, path, headers=member)
        assert (response.status_code, response.json()["detail"]) == (
            403,
            ONLY_ORG_ADMINS,
        ), (method, path)
    assert client.get("/tenants/a/documents", headers=member).status_code == 200
    assert client.get(doc, headers=member).status_code == 200
    assert client.get("/tenants/a/queries", headers=member).status_code == 200
    question = {"question": "Anything?"}
    assert client.post("/tenants/a/query", json=question, headers=member).status_code == 200

    # The org admin can.
    assert client.delete(doc, headers=as_user("admin_a")).status_code == 204


def test_platform_summary(client, session, world) -> None:
    world.b.status = "suspended"
    session.commit()
    assert client.get("/admin/summary", headers=as_user("owner")).json() == {
        "activeTenants": 1,
        "suspendedTenants": 1,
        "people": 4,
        "documents": 2,
    }
    assert audit(session) == []


def test_every_tenant_route_rejects_other_tenants_users(client: TestClient, world) -> None:
    """A new /tenants/... route that forgets require_tenant fails here."""
    routes = [(m, p) for m, p in api_routes() if p.startswith("/tenants/")]
    assert len(routes) >= 2
    for method, path in routes:
        response = client.request(method, fill(path), headers=as_user("member_b"))
        assert response.status_code == 403, (method, path)


def test_suspended_tenant_shuts_out_its_users_but_not_the_super_admin(
    client, session, world
) -> None:
    world.a.status = "suspended"
    session.commit()
    for name in ("admin_a", "member_a"):
        response = client.get("/tenants/a/documents", headers=as_user(name))
        assert (response.status_code, response.json()["detail"]) == (
            403,
            "This organization is suspended.",
        )
        assert client.get("/me", headers=as_user(name)).json()["tenant"]["status"] == "suspended"
    assert client.get("/tenants/a/documents", headers=as_user("owner")).status_code == 200
    assert client.get("/tenants/b/documents", headers=as_user("member_b")).status_code == 200


# --- Super admin ---


def test_super_admin_enters_a_named_tenant_and_is_audited(client, session, world) -> None:
    listed = client.get("/tenants/b/documents", headers=as_user("owner")).json()
    assert [d["id"] for d in listed] == [str(world.doc_b.id)]  # b only, not every tenant
    wrong = client.get(f"/tenants/b/documents/{world.doc_a.id}", headers=as_user("owner"))
    assert wrong.status_code == 404
    assert client.get("/tenants/nope/documents", headers=as_user("owner")).status_code == 404
    assert audit(session) == [
        ("tenant.enter", "GET /tenants/b/documents"),
        ("tenant.enter", f"GET /tenants/b/documents/{world.doc_a.id}"),
    ]


@pytest.mark.parametrize("name", ["admin_a", "member_a", "member_b"])
def test_admin_routes_reject_everyone_else(client, session, world, name) -> None:
    routes = [(m, p) for m, p in api_routes() if p.startswith("/admin")]
    assert len(routes) >= 8
    for method, path in routes:
        for slug in ("a", "nope"):
            response = client.request(method, fill(path, slug), headers=as_user(name))
            assert response.status_code == 403, (method, path)
    assert audit(session) == []


def test_only_documents_and_invitations_can_be_deleted() -> None:
    deletes = sorted(path for method, path in api_routes() if method == "DELETE")
    assert deletes == [
        "/admin/tenants/{tenant_slug}/invitations/{invitation_id}",
        "/tenants/{tenant_slug}/documents/{document_id}",
        "/tenants/{tenant_slug}/invitations/{invitation_id}",
    ]


def test_creating_a_tenant_and_inviting_its_first_admin(client, session, world) -> None:
    owner = as_user("owner")
    created = client.post("/admin/tenants", json={"slug": "new-co", "name": "New"}, headers=owner)
    assert (created.status_code, created.json()["status"]) == (201, "active")
    again = client.post("/admin/tenants", json={"slug": "new-co", "name": "New"}, headers=owner)
    assert again.status_code == 409

    url = "/admin/tenants/new-co/invitations"
    body = {"email": "User_Boss@Example.com", "persona": "org_admin"}
    response = client.post(url, json=body, headers=owner)
    assert response.status_code == 201
    invitation = response.json()
    assert (invitation["email"], invitation["expired"]) == ("user_boss@example.com", False)
    assert [i["id"] for i in client.get(url, headers=owner).json()] == [invitation["id"]]

    me = client.get("/me", headers=as_user("boss")).json()
    assert (me["persona"], me["tenant"]["slug"]) == ("org_admin", "new-co")
    assert client.get("/tenants/new-co/documents", headers=as_user("boss")).json() == []
    assert client.get(url, headers=owner).json() == []
    members = client.get("/admin/tenants/new-co/members", headers=owner).json()
    assert [(m["email"], m["persona"], m["status"]) for m in members] == [
        ("user_boss@example.com", "org_admin", "active")
    ]
    assert [action for action, _ in audit(session)] == [
        "tenant.create",
        "invitation.create",
        "invitation.accept",
    ]
    assert len(client.get("/admin/tenants", headers=owner).json()) == 3


def test_invitations_are_refused_for_people_who_have_an_account_or_an_invitation(
    client, session, world
) -> None:
    owner = as_user("owner")

    def post(slug: str, email: str) -> int:
        body = {"email": email, "persona": "org_member"}
        return client.post(f"/admin/tenants/{slug}/invitations", json=body, headers=owner)

    for email in ("member_a@example.com", "Owner@example.com"):
        response = post("b", email)
        assert (response.status_code, response.json()["detail"]) == (
            409,
            "This person already has an account.",
        )
    assert post("a", "x@example.com").status_code == 201
    for slug in ("a", "b"):  # one open invitation per person, across tenants
        response = post(slug, "x@example.com")
        assert (response.status_code, response.json()["detail"]) == (
            409,
            "This person already has an open invitation.",
        )


def test_an_expired_invitation_can_be_replaced(client, session, world) -> None:
    owner, url = as_user("owner"), "/admin/tenants/a/invitations"
    old = invite(session, world.a, "x@example.com", by=world.owner)
    old.expires_at = datetime.now(UTC) - timedelta(seconds=1)
    session.commit()
    assert [i["expired"] for i in client.get(url, headers=owner).json()] == [True]

    body = {"email": "x@example.com", "persona": "org_admin"}
    assert client.post(url, json=body, headers=owner).status_code == 201
    session.rollback()
    session.refresh(old)
    assert old.status == "expired"
    assert [i["expired"] for i in client.get(url, headers=owner).json()] == [False]


def test_revoking_an_invitation(client, session, world) -> None:
    owner = as_user("owner")
    invitation = invite(session, world.a, "user_new@example.com", by=world.owner)
    wrong_tenant = f"/admin/tenants/b/invitations/{invitation.id}"
    assert client.delete(wrong_tenant, headers=owner).status_code == 404

    url = f"/admin/tenants/a/invitations/{invitation.id}"
    assert client.delete(url, headers=owner).status_code == 204
    assert client.delete(url, headers=owner).status_code == 404
    assert client.get("/me", headers=as_user("new")).status_code == 403
    assert audit(session) == [("invitation.revoke", str(invitation.id))]


@pytest.mark.parametrize(
    "body",
    [
        {"email": "not-an-email", "persona": "org_member"},
        {"email": "x@example.com", "persona": "super_admin"},
        {"email": "x@example.com", "persona": "user"},
        {"email": "x@example.com"},
    ],
)
def test_bad_invitations_are_rejected(client: TestClient, world, body: dict) -> None:
    url = "/admin/tenants/a/invitations"
    assert client.post(url, json=body, headers=as_user("owner")).status_code == 422


@pytest.mark.parametrize("slug", ["", "Upper", "has space", "-x", "x-", "a/b", "x" * 64])
def test_bad_slugs_are_rejected(client: TestClient, world, slug: str) -> None:
    body = {"slug": slug, "name": "N"}
    assert client.post("/admin/tenants", json=body, headers=as_user("owner")).status_code == 422


def test_changing_personas(client, session, world) -> None:
    owner = as_user("owner")

    def put(user, persona: str, slug: str = "a"):
        url = f"/admin/tenants/{slug}/members/{user.id}"
        return client.put(url, json={"persona": persona}, headers=owner)

    assert put(world.member_a, "org_admin").json()["persona"] == "org_admin"
    assert put(world.admin_a, "org_member").json()["persona"] == "org_member"
    last = put(world.member_a, "org_member")
    assert (last.status_code, last.json()["detail"]) == (
        409,
        "The organization needs at least one active org admin.",
    )
    assert put(world.member_b, "org_admin", slug="a").status_code == 404  # not in a
    assert put(world.owner, "org_admin", slug="a").status_code == 404
    assert [action for action, _ in audit(session)] == ["user.persona_change"] * 2


def test_no_endpoint_can_grant_super_admin(client, session, world) -> None:
    owner = as_user("owner")
    url = f"/admin/tenants/a/members/{world.member_a.id}"
    for body in (
        {"persona": "super_admin"},
        {"persona": "org_member", "isSuperAdmin": True},
        {"persona": "org_member", "tenantId": str(world.b.id)},
    ):
        assert client.put(url, json=body, headers=owner).status_code == 422

    # No request body anywhere has such a field or value.
    spec = app.openapi()
    bodies = [
        content["schema"]["$ref"].rsplit("/", 1)[1]
        for ops in spec["paths"].values()
        for op in ops.values()
        for content in op.get("requestBody", {}).get("content", {}).values()
    ]
    assert len(bodies) >= 5
    for name in bodies:
        assert "super" not in str(spec["components"]["schemas"][name]).lower()

    admins = session.scalars(select(User.email).where(User.persona == "super_admin")).all()
    assert admins == ["owner@example.com"]


def test_renaming_and_suspending_a_tenant(client, session, world) -> None:
    url, owner = "/admin/tenants/a", as_user("owner")
    body = client.patch(url, json={"name": "Better"}, headers=owner).json()
    assert (body["name"], body["slug"], body["status"]) == ("Better", "a", "active")
    assert client.get("/me", headers=as_user("member_a")).json()["tenant"]["name"] == "Better"

    assert client.patch(url, json={"status": "suspended"}, headers=owner).json()["status"] == (
        "suspended"
    )
    assert client.get("/tenants/a/documents", headers=as_user("member_a")).status_code == 403
    assert client.patch(url, json={"status": "active"}, headers=owner).status_code == 200
    assert client.get("/tenants/a/documents", headers=as_user("member_a")).status_code == 200

    for bad in ({}, {"name": ""}, {"name": "x", "slug": "y"}, {"status": "deleted"}):
        assert client.patch(url, json=bad, headers=owner).status_code == 422
    assert client.patch("/admin/tenants/nope", json={"name": "x"}, headers=owner).status_code == 404

    session.rollback()
    entries = session.scalars(select(AuditLog).order_by(AuditLog.id)).all()
    assert [entry.details for entry in entries] == [
        {"name": {"from": "A", "to": "Better"}},
        {"status": {"from": "active", "to": "suspended"}},
        {"status": {"from": "suspended", "to": "active"}},
    ]


def test_invitation_service_lowercases_and_expires(session: Session, world) -> None:
    invitation = invite(session, world.b, "MiXed@Example.com", by=world.owner)
    assert invitation.email == "mixed@example.com"
    now = datetime.now(UTC)
    assert not tenants.is_expired(invitation, now)
    assert tenants.is_expired(invitation, invitation.expires_at)
    assert session.scalars(select(Invitation.status)).all() == ["pending"]
