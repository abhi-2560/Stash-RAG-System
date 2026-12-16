"""An org admin manages the people of their own tenant: invitations, personas, disabling."""

from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest
from conftest import as_user
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import AuditLog, Invitation, User


def audit(session: Session) -> list[tuple[str, str | None, str | None]]:
    session.rollback()  # only what the routes committed counts
    rows = session.scalars(select(AuditLog).order_by(AuditLog.id))
    return [(r.action, r.target_id, r.details and str(r.details)) for r in rows]


def status(client: TestClient, actor: str, user: User, value: str, slug: str = "a"):
    url = f"/tenants/{slug}/members/{user.id}/status"
    return client.put(url, json={"status": value}, headers=as_user(actor))


def persona(client: TestClient, actor: str, user: User, value: str, slug: str = "a"):
    url = f"/tenants/{slug}/members/{user.id}"
    return client.put(url, json={"persona": value}, headers=as_user(actor))


def add_second_admin(session: Session, world) -> User:
    user = User(
        clerk_user_id="user_admin2_a",
        email="admin2_a@example.com",
        tenant_id=world.a.id,
        persona="org_admin",
    )
    session.add(user)
    session.commit()
    return user


# --- Who may ---


MANAGING = [
    ("GET", "/tenants/a/members", None),
    ("GET", "/tenants/a/invitations", None),
    ("POST", "/tenants/a/invitations", {"email": "x@example.com", "persona": "org_member"}),
]


@pytest.mark.parametrize(("method", "path", "body"), MANAGING)
def test_members_cant_manage_people(client, world, method, path, body) -> None:
    for name in ("member_a", "member_b"):
        response = client.request(method, path, json=body, headers=as_user(name))
        assert response.status_code == 403, name


def test_members_cant_change_personas_or_disable(client, world) -> None:
    assert persona(client, "member_a", world.member_a, "org_admin").status_code == 403
    assert status(client, "member_a", world.admin_a, "disabled").status_code == 403


def test_org_admin_sees_only_their_own_people(client, world) -> None:
    body = client.get("/tenants/a/members", headers=as_user("admin_a")).json()
    assert [(m["email"], m["persona"], m["status"]) for m in body] == [
        ("admin_a@example.com", "org_admin", "active"),
        ("member_a@example.com", "org_member", "active"),
    ]
    assert client.get("/tenants/b/members", headers=as_user("admin_a")).status_code == 403
    # Someone from another tenant, addressed through the admin's own tenant.
    assert persona(client, "admin_a", world.member_b, "org_admin").status_code == 404
    assert status(client, "admin_a", world.member_b, "disabled").status_code == 404
    assert status(client, "admin_a", world.owner, "disabled").status_code == 404


# --- Invitations ---


def test_org_admin_invites_and_the_person_joins(client, session, world) -> None:
    admin = as_user("admin_a")
    body = {"email": "user_new@example.com", "persona": "org_member"}
    created = client.post("/tenants/a/invitations", json=body, headers=admin)
    assert created.status_code == 201
    invitation_id = created.json()["id"]
    listed = client.get("/tenants/a/invitations", headers=admin).json()
    assert [i["id"] for i in listed] == [invitation_id]
    assert client.get("/tenants/b/invitations", headers=as_user("member_b")).status_code == 403

    me = client.get("/me", headers=as_user("new")).json()
    assert (me["persona"], me["tenant"]["slug"]) == ("org_member", "a")
    assert client.get("/tenants/a/invitations", headers=admin).json() == []
    session.rollback()
    inviter = session.scalars(select(AuditLog.actor_user_id).order_by(AuditLog.id)).first()
    assert inviter == world.admin_a.id


def test_org_admin_cancels_only_their_own_tenants_invitations(client, world) -> None:
    body = {"email": "x@example.com", "persona": "org_member"}
    created = client.post("/admin/tenants/b/invitations", json=body, headers=as_user("owner"))
    url = f"/tenants/a/invitations/{created.json()['id']}"
    assert client.delete(url, headers=as_user("admin_a")).status_code == 404

    created = client.post(
        "/tenants/a/invitations", json=body | {"email": "y@example.com"}, headers=as_user("admin_a")
    )
    url = f"/tenants/a/invitations/{created.json()['id']}"
    assert client.delete(url, headers=as_user("admin_a")).status_code == 204
    assert client.delete(url, headers=as_user("admin_a")).status_code == 404


# --- Personas ---


def test_org_admin_changes_personas_but_keeps_one_admin(client, session, world) -> None:
    assert persona(client, "admin_a", world.member_a, "org_admin").json()["persona"] == "org_admin"
    # Two admins now, so one may step down, even themselves.
    assert persona(client, "admin_a", world.admin_a, "org_member").status_code == 200
    last = persona(client, "member_a", world.member_a, "org_member")
    assert (last.status_code, last.json()["detail"]) == (
        409,
        "The organization needs at least one active org admin.",
    )
    # admin_a is a member now, and can't manage people any more.
    assert client.get("/tenants/a/members", headers=as_user("admin_a")).status_code == 403
    assert [action for action, _, _ in audit(session)] == ["user.persona_change"] * 2


# --- Disabling ---


def test_disabling_shuts_someone_out_at_once_and_can_be_undone(client, session, world) -> None:
    member = as_user("member_a")
    assert client.get("/tenants/a/documents", headers=member).status_code == 200

    body = status(client, "admin_a", world.member_a, "disabled").json()
    assert body["status"] == "disabled"
    assert client.get("/tenants/a/documents", headers=member).status_code == 403
    assert client.get("/me", headers=member).status_code == 403
    session.rollback()
    session.refresh(world.member_a)
    assert world.member_a.disabled_by == world.admin_a.id
    assert world.member_a.disabled_at is not None

    # Disabled people stay in the list, and their persona can still change.
    listed = client.get("/tenants/a/members", headers=as_user("admin_a")).json()
    assert [m["status"] for m in listed] == ["active", "disabled"]

    assert status(client, "admin_a", world.member_a, "disabled").status_code == 200  # no-op
    assert status(client, "admin_a", world.member_a, "active").json()["status"] == "active"
    assert client.get("/tenants/a/documents", headers=member).status_code == 200
    session.rollback()
    session.refresh(world.member_a)
    assert (world.member_a.disabled_by, world.member_a.disabled_at) == (None, None)

    member_id = str(world.member_a.id)
    assert [(a, t) for a, t, _ in audit(session)] == [
        ("user.disable", member_id),
        ("user.enable", member_id),
    ]


def test_nobody_disables_themselves(client, session, world) -> None:
    add_second_admin(session, world)
    response = status(client, "admin_a", world.admin_a, "disabled")
    assert (response.status_code, response.json()["detail"]) == (
        409,
        "You can't disable your own account.",
    )


def test_the_last_active_org_admin_cant_be_disabled(client, session, world) -> None:
    second = add_second_admin(session, world)
    assert status(client, "admin_a", second, "disabled").status_code == 200
    # Now admin_a is the only active admin; the disabled one can't take that away.
    assert persona(client, "admin_a", world.admin_a, "org_member").status_code == 409
    assert status(client, "admin_a", second, "active").status_code == 200
    assert status(client, "admin2_a", world.admin_a, "disabled").status_code == 200
    response = status(client, "admin2_a", world.admin_a, "disabled")
    assert response.status_code == 200  # already disabled: nothing to check


def test_a_disabled_org_admin_cant_manage_anyone(client, session, world) -> None:
    add_second_admin(session, world)
    status(client, "admin2_a", world.admin_a, "disabled")
    assert client.get("/tenants/a/members", headers=as_user("admin_a")).status_code == 403
    assert status(client, "admin_a", world.member_a, "disabled").status_code == 403


def test_the_super_admin_cant_disable_anyone(client, session, world) -> None:
    response = status(client, "owner", world.member_a, "disabled")
    assert response.status_code == 403
    # But may manage people, which counts as entering the tenant.
    assert client.get("/tenants/a/members", headers=as_user("owner")).status_code == 200
    assert [action for action, _, _ in audit(session)] == ["tenant.enter"]


@pytest.mark.parametrize("body", [{"status": "deleted"}, {"status": "suspended"}, {}])
def test_bad_statuses_are_rejected(client, world, body) -> None:
    url = f"/tenants/a/members/{world.member_a.id}/status"
    assert client.put(url, json=body, headers=as_user("admin_a")).status_code == 422


# --- Invitation emails, through Clerk ---


def post_invitation(client: TestClient, email: str = "new@example.com", actor: str = "admin_a"):
    body = {"email": email, "persona": "org_member"}
    return client.post("/tenants/a/invitations", json=body, headers=as_user(actor))


def test_inviting_has_clerk_email_a_sign_up_link(client, session, world, clerk) -> None:
    response = post_invitation(client)
    assert response.status_code == 201
    body = response.json()
    assert (body["emailed"], body["emailProblem"]) == (True, None)
    (sent,) = clerk.invited
    assert (sent["email"], sent["days"]) == ("new@example.com", 7)
    assert sent["redirect_url"].endswith("/sign-up")
    session.rollback()
    invitation = session.get(Invitation, UUID(body["id"]))
    assert invitation.clerk_invitation_id == "inv_1"
    listed = client.get("/tenants/a/invitations", headers=as_user("admin_a")).json()
    assert [i["emailed"] for i in listed] == [True]


def test_when_clerk_refuses_the_invitation_is_kept_without_email(
    client, session, world, clerk
) -> None:
    clerk.refuses.add("known@example.com")
    response = post_invitation(client, "known@example.com")
    assert response.status_code == 201
    body = response.json()
    assert (body["emailed"], body["emailProblem"]) == (False, "That email address is taken.")
    session.rollback()
    (details,) = session.scalars(
        select(AuditLog.details).where(AuditLog.action == "invitation.create")
    )
    assert details["emailed"] is False


def test_when_clerk_is_down_nothing_is_saved(client, session, world, clerk) -> None:
    clerk.down = True
    response = post_invitation(client)
    assert (response.status_code, response.json()["detail"]) == (
        503,
        "The invitation email couldn't be sent. Try again.",
    )
    session.rollback()
    assert session.scalars(select(Invitation)).all() == []
    assert audit(session) == []


def test_cancelling_also_cancels_the_emailed_link(client, session, world, clerk) -> None:
    emailed = post_invitation(client).json()["id"]
    clerk.refuses.add("known@example.com")
    not_emailed = post_invitation(client, "known@example.com").json()["id"]

    clerk.down = True
    url = f"/tenants/a/invitations/{emailed}"
    assert client.delete(url, headers=as_user("admin_a")).status_code == 503
    assert len(client.get("/tenants/a/invitations", headers=as_user("admin_a")).json()) == 2

    clerk.down = False
    assert client.delete(url, headers=as_user("admin_a")).status_code == 204
    url = f"/tenants/a/invitations/{not_emailed}"
    assert client.delete(url, headers=as_user("admin_a")).status_code == 204
    assert clerk.revoked == ["inv_1"]  # the other had no link


def test_inviting_again_after_expiry_cancels_the_old_link(client, session, world, clerk) -> None:
    first = post_invitation(client).json()["id"]
    session.rollback()
    session.get(Invitation, UUID(first)).expires_at = datetime.now(UTC) - timedelta(seconds=1)
    session.commit()

    assert post_invitation(client).json()["emailed"] is True
    assert clerk.revoked == ["inv_1"]
    assert [i["email"] for i in clerk.invited] == ["new@example.com"] * 2


def test_the_super_admin_invites_through_clerk_too(client, world, clerk) -> None:
    body = {"email": "boss@example.com", "persona": "org_admin"}
    response = client.post("/admin/tenants/b/invitations", json=body, headers=as_user("owner"))
    assert response.json()["emailed"] is True
    url = f"/admin/tenants/b/invitations/{response.json()['id']}"
    assert client.delete(url, headers=as_user("owner")).status_code == 204
    assert clerk.revoked == ["inv_1"]
