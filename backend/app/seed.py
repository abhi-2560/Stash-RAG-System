"""Create the default tenant and, optionally, the super admin. Safe to run repeatedly.

python -m app.seed
python -m app.seed --clerk-user-id user_123 --email you@example.com

This is the only place allowed to create the super admin. There is exactly one.
"""

import argparse
from collections.abc import Sequence

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.db.models import Tenant, User
from app.db.session import get_owner_engine


def seed_tenant(session: Session, *, slug: str, name: str) -> None:
    """An existing tenant with this slug is left unchanged."""
    session.execute(
        insert(Tenant).values(slug=slug, name=name).on_conflict_do_nothing(index_elements=["slug"])
    )


class SeedError(Exception):
    pass


def seed_super_admin(session: Session, *, clerk_user_id: str, email: str) -> None:
    """Create the one super admin, or update their email. Refuses a second super admin, and
    refuses to turn an organization's user into one: their tenant never changes."""
    email = email.lower()
    existing = session.scalar(select(User).where(User.persona == "super_admin"))
    if existing is not None and existing.clerk_user_id != clerk_user_id:
        raise SeedError(f"there is already a super admin: {existing.email}")
    same_id = session.scalar(select(User).where(User.clerk_user_id == clerk_user_id))
    if same_id is not None and same_id.persona != "super_admin":
        raise SeedError(f"{same_id.email} belongs to an organization")
    if existing is None:
        session.add(User(clerk_user_id=clerk_user_id, email=email, persona="super_admin"))
    else:
        existing.email = email
    session.flush()


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Create the default tenant and super admin.")
    parser.add_argument("--tenant-slug", default="default")
    parser.add_argument("--tenant-name", default="Default")
    parser.add_argument("--clerk-user-id", help="Clerk user ID of the super admin (user_...)")
    parser.add_argument("--email", help="email of the super admin")
    args = parser.parse_args(argv)

    if bool(args.clerk_user_id) != bool(args.email):
        parser.error("--clerk-user-id and --email must be given together")
    if args.clerk_user_id and not args.clerk_user_id.startswith("user_"):
        parser.error("--clerk-user-id must start with user_")

    try:
        with Session(get_owner_engine()) as session, session.begin():
            seed_tenant(session, slug=args.tenant_slug, name=args.tenant_name)
            if args.clerk_user_id:
                seed_super_admin(session, clerk_user_id=args.clerk_user_id, email=args.email)
    except SeedError as exc:
        parser.error(str(exc))

    print(f"tenant ready: {args.tenant_slug}")
    print(f"super admin ready: {args.email}" if args.email else "super admin: skipped")


if __name__ == "__main__":
    main()
