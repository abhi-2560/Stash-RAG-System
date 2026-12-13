import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Tenant, User
from app.seed import main, seed_super_admin, seed_tenant


def test_seed_is_repeatable(session: Session) -> None:
    for _ in range(2):
        seed_tenant(session, slug="default", name="Default")
        seed_super_admin(session, clerk_user_id="user_1", email="owner@example.com")

    assert [t.slug for t in session.scalars(select(Tenant))] == ["default"]
    (user,) = session.scalars(select(User))
    assert user.is_super_admin is True


def test_seed_keeps_a_renamed_tenant(session: Session) -> None:
    seed_tenant(session, slug="default", name="Renamed")
    seed_tenant(session, slug="default", name="Default")
    assert session.scalar(select(Tenant.name)) == "Renamed"


def test_seed_promotes_a_user_who_already_signed_in(session: Session) -> None:
    session.add(User(clerk_user_id="user_1", email="old@example.com"))
    session.flush()
    seed_super_admin(session, clerk_user_id="user_1", email="new@example.com")
    user = session.scalars(select(User)).one()
    session.refresh(user)
    assert (user.is_super_admin, user.email) == (True, "new@example.com")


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
