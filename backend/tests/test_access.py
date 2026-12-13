"""Who can reach what through the API."""

from uuid import uuid4

import pytest
from conftest import as_user
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import AuditLog, User
from app.main import app
from app.tenants import service as tenants


def audit(session: Session) -> list[tuple[str, str | None]]:
    session.rollback()  # only what the routes committed counts
    return [(r.action, r.target) for r in session.scalars(select(AuditLog).order_by(AuditLog.id))]


def api_routes() -> list[tuple[str, str]]:
    """Every method and path, read from the OpenAPI spec."""
    return [
        (method.upper(), path) for path, ops in app.openapi()["paths"].items() for method in ops
    ]


def fill(path: str, slug: str = "a") -> str:
    values = {"tenant_slug": slug, "document_id": uuid4(), "user_id": uuid4()}
    return path.format(**values)


# --- Signing in ---


def test_every_route_except_health_requires_a_token(client: TestClient, world) -> None:
    routes = [(m, p) for m, p in api_routes() if p != "/health"]
    assert len(routes) >= 9
    for method, path in routes:
        for headers in ({}, {"Authorization": "Bearer bad"}, {"Authorization": "Basic user_owner"}):
            response = client.request(method, fill(path), headers=headers)
            assert response.status_code == 401, (method, path, headers)


def test_first_sign_in_creates_an_ordinary_user_once(client: TestClient, session: Session) -> None:
    for _ in range(2):
        body = client.get("/me", headers=as_user("new")).json()
        assert body["email"] == "user_new@example.com"
        assert body["isSuperAdmin"] is False
        assert body["memberships"] == []
    assert len(session.scalars(select(User)).all()) == 1


def test_simultaneous_first_sign_ins_share_one_user(session: Session) -> None:
    first = tenants.create_user(session, clerk_user_id="user_x", email="x@example.com")
    second = tenants.create_user(session, clerk_user_id="user_x", email="x@example.com")
    assert first.id == second.id


@pytest.mark.parametrize(
    ("token", "status"),
    [("clerk-down", 503), ("user_deleted", 401), ("user_noemail", 403)],
)
def test_failed_sign_in_creates_no_user(client, session, token, status) -> None:
    response = client.get("/me", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == status
    assert session.scalars(select(User)).all() == []


def test_me_lists_own_memberships(client: TestClient, world) -> None:
    body = client.get("/me", headers=as_user("admin_a")).json()
    assert body["memberships"] == [
        {"tenantId": str(world.a.id), "tenantSlug": "a", "tenantName": "A", "role": "org_admin"}
    ]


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


def test_no_membership_means_no_access(client: TestClient, world) -> None:
    existing = client.get("/tenants/a/documents", headers=as_user("outsider"))
    missing = client.get("/tenants/nope/documents", headers=as_user("outsider"))
    assert existing.status_code == missing.status_code == 403
    assert existing.json() == missing.json()


def test_removed_member_loses_access_immediately(client: TestClient, world) -> None:
    url = f"/admin/tenants/a/members/{world.member_a.id}"
    assert client.get("/tenants/a/documents", headers=as_user("member_a")).status_code == 200
    assert client.delete(url, headers=as_user("owner")).status_code == 204
    assert client.get("/tenants/a/documents", headers=as_user("member_a")).status_code == 403
    assert client.delete(url, headers=as_user("owner")).status_code == 404


def test_every_tenant_route_rejects_outsiders(client: TestClient, world) -> None:
    """A new /tenants/... route that forgets require_tenant fails here."""
    routes = [(m, p) for m, p in api_routes() if p.startswith("/tenants/")]
    assert len(routes) >= 2
    for method, path in routes:
        response = client.request(method, fill(path), headers=as_user("outsider"))
        assert response.status_code == 403, (method, path)


# --- Super admin ---


def test_super_admin_enters_a_named_tenant_and_is_audited(client, session, world) -> None:
    listed = client.get("/tenants/b/documents", headers=as_user("owner")).json()
    assert [d["id"] for d in listed] == [str(world.doc_b.id)]  # b only, not every tenant
    wrong = client.get(f"/tenants/b/documents/{world.doc_a.id}", headers=as_user("owner"))
    assert wrong.status_code == 404
    assert client.get("/tenants/nope/documents", headers=as_user("owner")).status_code == 404
    assert audit(session) == [
        ("documents:read", "GET /tenants/b/documents"),
        ("documents:read", f"GET /tenants/b/documents/{world.doc_a.id}"),
    ]


@pytest.mark.parametrize("name", ["admin_a", "member_a", "outsider"])
def test_admin_routes_reject_everyone_else(client, session, world, name) -> None:
    routes = [(m, p) for m, p in api_routes() if p.startswith("/admin")]
    assert len(routes) >= 6
    for method, path in routes:
        for slug in ("a", "nope"):
            response = client.request(method, fill(path, slug), headers=as_user(name))
            assert response.status_code == 403, (method, path)
    assert audit(session) == []


def test_super_admin_manages_tenants_and_members(client, session, world) -> None:
    owner = as_user("owner")
    created = client.post("/admin/tenants", json={"slug": "new-co", "name": "New"}, headers=owner)
    assert created.status_code == 201
    again = client.post("/admin/tenants", json={"slug": "new-co", "name": "New"}, headers=owner)
    assert again.status_code == 409

    url = f"/admin/tenants/new-co/members/{world.outsider.id}"
    for role in ("user", "org_admin"):
        assert client.put(url, json={"role": role}, headers=owner).json()["role"] == role
    members = client.get("/admin/tenants/new-co/members", headers=owner).json()
    assert [(m["email"], m["role"]) for m in members] == [("outsider@example.com", "org_admin")]
    assert client.get("/tenants/new-co/documents", headers=as_user("outsider")).json() == []

    missing_user = f"/admin/tenants/new-co/members/{uuid4()}"
    assert client.put(missing_user, json={"role": "user"}, headers=owner).status_code == 404
    assert [action for action, _ in audit(session)] == ["tenant:create", "member:set", "member:set"]
    users = {u["email"]: u["tenantCount"] for u in client.get("/admin/users", headers=owner).json()}
    assert users == {
        "admin_a@example.com": 1,
        "member_a@example.com": 1,
        "member_b@example.com": 1,
        "outsider@example.com": 1,  # added above
        "owner@example.com": 0,
    }
    assert len(client.get("/admin/tenants", headers=owner).json()) == 3


@pytest.mark.parametrize("slug", ["", "Upper", "has space", "-x", "x-", "a/b", "x" * 64])
def test_bad_slugs_are_rejected(client: TestClient, world, slug: str) -> None:
    body = {"slug": slug, "name": "N"}
    assert client.post("/admin/tenants", json=body, headers=as_user("owner")).status_code == 422


def test_no_endpoint_can_grant_super_admin(client, session, world) -> None:
    owner = as_user("owner")
    url = f"/admin/tenants/a/members/{world.member_a.id}"
    for body in (
        {"role": "super_admin"},
        {"role": "user", "isSuperAdmin": True},
        {"role": "user", "is_super_admin": True},
    ):
        assert client.put(url, json=body, headers=owner).status_code == 422

    # No request body anywhere has such a field.
    spec = app.openapi()
    bodies = [
        content["schema"]["$ref"].rsplit("/", 1)[1]
        for ops in spec["paths"].values()
        for op in ops.values()
        for content in op.get("requestBody", {}).get("content", {}).values()
    ]
    assert len(bodies) >= 4
    for name in bodies:
        assert "super" not in str(spec["components"]["schemas"][name]).lower()

    admins = session.scalars(select(User.email).where(User.is_super_admin)).all()
    assert admins == ["owner@example.com"]
