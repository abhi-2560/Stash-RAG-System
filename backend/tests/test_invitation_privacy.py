"""An org admin who invites an email must not learn whether that person is known to the
platform: as someone's user, as someone's invitee, or to Clerk."""

from datetime import UTC, datetime, timedelta

import pytest
from conftest import as_user
from sqlalchemy import select

from app.db.models import Invitation, User
from app.tenants import service as tenants

EMAIL = "raj@example.com"


def invite(client, email=EMAIL, actor="admin_a", slug="a"):
    body = {"email": email, "persona": "org_member"}
    return client.post(f"/tenants/{slug}/invitations", json=body, headers=as_user(actor))


def what_the_admin_sees(client, response) -> tuple:
    """Everything observable, without the values that differ between any two invitations."""
    volatile = {"id", "expiresAt", "createdAt"}
    listed = client.get("/tenants/a/invitations", headers=as_user("admin_a")).json()
    return (
        response.status_code,
        {k: v for k, v in response.json().items() if k not in volatile},
        [{k: v for k, v in row.items() if k not in volatile} for row in listed],
    )


def nobody(session, world, clerk) -> None:
    pass


def user_elsewhere(session, world, clerk) -> None:
    session.add(
        User(clerk_user_id="user_raj", email=EMAIL, tenant_id=world.b.id, persona="org_member")
    )
    clerk.refuses.add(EMAIL)


def disabled_elsewhere(session, world, clerk) -> None:
    session.add(
        User(
            clerk_user_id="user_raj",
            email=EMAIL,
            tenant_id=world.b.id,
            persona="org_admin",
            status="disabled",
            disabled_at=datetime.now(UTC),
        )
    )


def the_super_admin(session, world, clerk) -> None:
    world.owner.email = EMAIL


def invited_elsewhere(session, world, clerk) -> None:
    tenants.create_invitation(
        session, tenant_id=world.b.id, email=EMAIL, persona="org_member", invited_by=world.owner.id
    )
    clerk.refuses.add(EMAIL)


def known_only_to_clerk(session, world, clerk) -> None:
    clerk.refuses.add(EMAIL)


SITUATIONS = [
    nobody,
    user_elsewhere,
    disabled_elsewhere,
    the_super_admin,
    invited_elsewhere,
    known_only_to_clerk,
]


@pytest.mark.parametrize("situation", SITUATIONS, ids=lambda f: f.__name__)
def test_every_situation_looks_the_same(client, session, world, clerk, situation) -> None:
    situation(session, world, clerk)
    session.commit()
    seen = what_the_admin_sees(client, invite(client))
    row = {"email": EMAIL, "persona": "org_member", "expired": False}
    assert seen == (201, row, [row])


@pytest.mark.parametrize("situation", SITUATIONS, ids=lambda f: f.__name__)
def test_clerk_is_asked_every_time(client, session, world, clerk, situation, monkeypatch) -> None:
    """Skipping the call for known people would give them away by how fast we answer, and
    by whether an outage affects them."""
    situation(session, world, clerk)
    session.commit()
    clerk.down = True
    assert invite(client).status_code == 503


def test_their_own_people_are_named_plainly(client, world) -> None:
    response = invite(client, "member_a@example.com")
    assert (response.status_code, response.json()["detail"]) == (
        409,
        "This person is already a member.",
    )
    assert invite(client).status_code == 201
    response = invite(client)
    assert (response.status_code, response.json()["detail"]) == (
        409,
        "This person already has an open invitation.",
    )


def test_another_tenants_expired_invitation_is_left_alone(client, session, world) -> None:
    theirs = tenants.create_invitation(
        session, tenant_id=world.b.id, email=EMAIL, persona="org_member", invited_by=world.owner.id
    )
    theirs.expires_at = datetime.now(UTC) - timedelta(days=1)
    session.commit()
    assert invite(client).status_code == 201
    session.refresh(theirs)
    assert theirs.status == "pending"


def test_the_super_admin_is_still_told(client, session, world, clerk) -> None:
    user_elsewhere(session, world, clerk)
    session.commit()
    body = {"email": EMAIL, "persona": "org_member"}
    response = client.post("/admin/tenants/a/invitations", json=body, headers=as_user("owner"))
    assert (response.status_code, response.json()["detail"]) == (
        409,
        "This person already has an account.",
    )


# --- Accepting, now that two organizations can invite one person ---


def pending(session, tenant, by, clerk_id=None) -> Invitation:
    invitation = tenants.create_invitation(
        session, tenant_id=tenant.id, email=EMAIL, persona="org_member", invited_by=by.id
    )
    invitation.clerk_invitation_id = clerk_id
    session.flush()
    return invitation


def accept(session, clerk_user_id="user_raj") -> User | None:
    return tenants.accept_invitation(session, clerk_user_id=clerk_user_id, email=EMAIL)


def test_the_invitation_that_was_emailed_wins(session, world) -> None:
    silent = pending(session, world.a, world.admin_a)
    emailed = pending(session, world.b, world.owner, clerk_id="inv_1")
    assert accept(session).tenant_id == world.b.id
    session.flush()
    assert (emailed.status, silent.status) == ("accepted", "pending")


def test_accepting_twice_stays_in_the_first_organization(session, world) -> None:
    pending(session, world.a, world.admin_a, clerk_id="inv_1")
    pending(session, world.b, world.owner)
    first = accept(session)
    assert accept(session).id == first.id
    assert session.scalars(select(Invitation.status).order_by(Invitation.status)).all() == [
        "accepted",
        "pending",
    ]


def test_an_email_that_already_has_a_user_cant_get_a_second(session, world) -> None:
    pending(session, world.a, world.admin_a)
    session.add(
        User(clerk_user_id="user_old", email=EMAIL, tenant_id=world.b.id, persona="org_member")
    )
    session.flush()
    assert accept(session, "user_someone_else") is None
