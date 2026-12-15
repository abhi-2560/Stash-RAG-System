import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Tenant, User
from app.seed import SeedError, main, seed_super_admin, seed_tenant


def test_seed_is_repeatable(session: Session) -> None:
    for _ in range(2):
        seed_tenant(session, slug="default", name="Default")
        seed_super_admin(session, clerk_user_id="user_1", email="Owner@example.com")

    assert [t.slug for t in session.scalars(select(Tenant))] == ["default"]
    (user,) = session.scalars(select(User))
    assert (user.persona, user.tenant_id, user.email) == ("super_admin", None, "owner@example.com")


def test_seed_keeps_a_renamed_tenant(session: Session) -> None:
    seed_tenant(session, slug="default", name="Renamed")
    seed_tenant(session, slug="default", name="Default")
    assert session.scalar(select(Tenant.name)) == "Renamed"


def test_seed_updates_the_super_admins_email(session: Session) -> None:
    seed_super_admin(session, clerk_user_id="user_1", email="old@example.com")
    seed_super_admin(session, clerk_user_id="user_1", email="new@example.com")
    assert session.scalars(select(User.email)).all() == ["new@example.com"]


def test_seed_refuses_a_second_super_admin(session: Session) -> None:
    seed_super_admin(session, clerk_user_id="user_1", email="one@example.com")
    with pytest.raises(SeedError, match="already a super admin"):
        seed_super_admin(session, clerk_user_id="user_2", email="two@example.com")


def test_seed_refuses_to_promote_an_organizations_user(session: Session) -> None:
    seed_tenant(session, slug="default", name="Default")
    tenant = session.scalars(select(Tenant)).one()
    session.add(
        User(
            clerk_user_id="user_1", email="a@example.com", tenant_id=tenant.id, persona="org_admin"
        )
    )
    session.flush()
    with pytest.raises(SeedError, match="belongs to an organization"):
        seed_super_admin(session, clerk_user_id="user_1", email="a@example.com")


@pytest.mark.parametrize(
    "argv",
    [
        ["--clerk-user-id", "user_1"],
        ["--email", "a@example.com"],
        ["--clerk-user-id", "a@example.com", "--email", "a@example.com"],
    ],
)
def test_seed_rejects_bad_arguments(argv: list[str]) -> None:
    with pytest.raises(SystemExit):
        main(argv)
