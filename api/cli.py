"""
User administration from the command line.

    python -m api.cli create-user --email admin@company.com --name "Admin" \
        --role admin --tags internal external pii
    python -m api.cli list-users
    python -m api.cli deactivate-user --email someone@company.com
    python -m api.cli cleanup-sessions
    python -m api.cli cleanup-orphans            # list chunks without a document
    python -m api.cli cleanup-orphans --apply    # delete them

Passwords are typed at a hidden prompt, never passed as arguments
(arguments end up in shell history and process lists).
"""

import argparse
import getpass
import sys

from sqlalchemy import select

from api.database import get_db
from api.errors import InvalidInputError
from api.models import User
from api.services.document_service import delete_orphan_chunks, find_orphan_chunks
from api.services.auth_service import (
    create_user,
    deactivate_user,
    delete_expired_sessions,
    normalise_email
)
from config.settings import USER_ROLES, VALID_ACCESS_TAGS


def prompt_for_password() -> str:
    password = getpass.getpass("Password: ")

    if password != getpass.getpass("Repeat password: "):
        raise InvalidInputError("Passwords do not match.")

    return password


def command_create_user(args):
    password = prompt_for_password()

    with get_db() as db:
        user = create_user(db, args.email, password, args.name, args.role, args.tags)
        print(f"Created {user.role} {user.email} with access tags {user.access_tags}")


def command_list_users(args):
    with get_db() as db:
        users = db.scalars(select(User).order_by(User.email)).all()

        for user in users:
            state = "active" if user.is_active else "disabled"
            print(f"{user.email:<35} {user.role:<7} {state:<8} tags={user.access_tags}")

        if not users:
            print("No users yet. Create the first admin with: python -m api.cli create-user ...")


def command_deactivate_user(args):
    with get_db() as db:
        user = db.scalar(select(User).where(User.email == normalise_email(args.email)))

        if user is None:
            raise InvalidInputError("User not found.")

        deactivate_user(db, user)
        print(f"Deactivated {user.email} and ended all of their sessions.")


def command_cleanup_sessions(args):
    with get_db() as db:
        print(f"Deleted {delete_expired_sessions(db)} expired session(s).")


def command_cleanup_orphans(args):
    """List (or with --apply, delete) searchable chunks that belong to no document."""

    with get_db() as db:
        orphans = delete_orphan_chunks(db) if args.apply else find_orphan_chunks(db)

    if not orphans:
        print("No orphan chunks found.")
        return

    for content_hash, info in sorted(orphans.items(), key=lambda item: str(item[1]["source"])):
        print(f"{info['chunks']:>6} chunks  {content_hash[:12]}  {info['source']}")

    total = sum(info["chunks"] for info in orphans.values())

    if args.apply:
        print(f"Deleted {total} chunk(s) from {len(orphans)} document(s).")
    else:
        print(f"{total} chunk(s) from {len(orphans)} document(s) belong to no document. "
              "Run again with --apply to delete them.")


def build_parser() -> argparse.ArgumentParser:

    parser = argparse.ArgumentParser(description="Enterprise RAG administration")
    commands = parser.add_subparsers(dest="command", required=True)

    create = commands.add_parser("create-user", help="create a user account")
    create.add_argument("--email", required=True)
    create.add_argument("--name", required=True, help="full name")
    create.add_argument("--role", required=True, choices=USER_ROLES)
    create.add_argument(
        "--tags", required=True, nargs="+", choices=sorted(VALID_ACCESS_TAGS),
        help="document access tags the user holds"
    )
    create.set_defaults(handler=command_create_user)

    commands.add_parser("list-users", help="list all users").set_defaults(
        handler=command_list_users
    )

    deactivate = commands.add_parser("deactivate-user", help="disable an account")
    deactivate.add_argument("--email", required=True)
    deactivate.set_defaults(handler=command_deactivate_user)

    commands.add_parser("cleanup-sessions", help="delete expired sessions").set_defaults(
        handler=command_cleanup_sessions
    )

    orphans = commands.add_parser(
        "cleanup-orphans", help="list or delete chunks that belong to no document"
    )
    orphans.add_argument("--apply", action="store_true", help="delete them (default: only list)")
    orphans.set_defaults(handler=command_cleanup_orphans)

    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)

    try:
        args.handler(args)
    except InvalidInputError as error:
        print(f"Error: {error}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
