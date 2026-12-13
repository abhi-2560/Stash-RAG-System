"""Create the default tenant and, optionally, the super admin. Safe to run repeatedly.

python -m app.seed
python -m app.seed --clerk-user-id user_123 --email you@example.com

This is the only place allowed to set users.is_super_admin.
"""

import argparse
from collections.abc import Sequence

from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.db.models import Tenant, User
from app.db.session import get_engine


def seed_tenant(session: Session, *, slug: str, name: str) -> None:
    """An existing tenant with this slug is left unchanged."""
    session.execute(
        insert(Tenant).values(slug=slug, name=name).on_conflict_do_nothing(index_elements=["slug"])
    )


def seed_super_admin(session: Session, *, clerk_user_id: str, email: str) -> None:
    session.execute(
        insert(User)
        .values(clerk_user_id=clerk_user_id, email=email, is_super_admin=True)
        .on_conflict_do_update(
            index_elements=["clerk_user_id"], set_={"email": email, "is_super_admin": True}
        )
    )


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

    with Session(get_engine()) as session, session.begin():
        seed_tenant(session, slug=args.tenant_slug, name=args.tenant_name)
        if args.clerk_user_id:
            seed_super_admin(session, clerk_user_id=args.clerk_user_id, email=args.email)

    print(f"tenant ready: {args.tenant_slug}")
    print(f"super admin ready: {args.email}" if args.email else "super admin: skipped")


if __name__ == "__main__":
    main()
