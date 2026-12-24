"""
Role-based access control and document permissions.

Two independent checks decide what a user can do:

1. Role (what actions are allowed)
     viewer - ask questions, view accessible documents
     editor - viewer + upload documents, delete/replace their own uploads
     admin  - editor + manage users, delete/replace any accessible document

2. Access tags (which documents are visible)
     A user can see a document only if they hold EVERY tag on it.
     This is the same rule Qdrant applies during search, and it
     applies to admins too: give an admin the "pii" tag if they
     need to see PII documents.

Permissions always come from the database user record, never
from data sent by the browser.
"""

from sqlalchemy import select
from sqlalchemy.orm import Session

from api.errors import PermissionDeniedError, NotFoundError, InvalidInputError
from api.models import Document, User, DOCUMENT_PROCESSING, DOCUMENT_QUEUED, DOCUMENT_READY
from api.services.auth_service import clean_access_tags

# Actions
ASK_QUESTIONS = "ask_questions"
VIEW_DOCUMENTS = "view_documents"
UPLOAD_DOCUMENTS = "upload_documents"
MANAGE_OWN_DOCUMENTS = "manage_own_documents"
MANAGE_ALL_DOCUMENTS = "manage_all_documents"
MANAGE_USERS = "manage_users"

_VIEWER = {ASK_QUESTIONS, VIEW_DOCUMENTS}
_EDITOR = _VIEWER | {UPLOAD_DOCUMENTS, MANAGE_OWN_DOCUMENTS}
_ADMIN = _EDITOR | {MANAGE_ALL_DOCUMENTS, MANAGE_USERS}

ROLE_PERMISSIONS = {
    "viewer": _VIEWER,
    "editor": _EDITOR,
    "admin": _ADMIN,
}


# --------------------------------
# ROLES
# --------------------------------

def has_permission(user: User, action: str) -> bool:
    """True if the user's role allows the action."""

    return user.is_active and action in ROLE_PERMISSIONS.get(user.role, set())


def require_permission(user: User, action: str):
    """Raise PermissionDeniedError unless the user's role allows the action."""

    if not has_permission(user, action):
        raise PermissionDeniedError("You do not have permission to do this.")


# --------------------------------
# DOCUMENT ACCESS (TAGS)
# --------------------------------

def user_access_tags(user: User) -> list[str]:
    """The user's search permissions, taken from the database only."""

    return sorted(set(user.access_tags or []))


def can_access_tags(user: User, document_tags: list[str]) -> bool:
    """
    True if the user holds every tag on the document.
    Documents without tags are never accessible (fail closed).
    """

    return bool(document_tags) and set(document_tags) <= set(user.access_tags or [])


def can_access_document(user: User, document: Document) -> bool:
    return can_access_tags(user, document.access_tags)


def list_accessible_documents(db: Session, user: User) -> list[Document]:
    """All documents the user may see, newest first."""

    require_permission(user, VIEW_DOCUMENTS)

    documents = db.scalars(
        select(Document).order_by(Document.created_at.desc())
    ).all()

    # Filtered in Python so the rule is identical on every database
    # and matches can_access_document exactly.
    return [doc for doc in documents if can_access_document(user, doc)]


def get_accessible_document(db: Session, user: User, document_id: str) -> Document:
    """
    Return a document the user may see. Raises NotFoundError both when
    it does not exist and when the user may not access it, so users
    cannot discover documents they are not allowed to see.
    """

    require_permission(user, VIEW_DOCUMENTS)

    document = db.get(Document, document_id)

    if document is None or not can_access_document(user, document):
        raise NotFoundError("Document not found.")

    return document


def can_manage_document(user: User, document: Document) -> bool:
    """True if the user may delete or replace the document."""

    if not can_access_document(user, document):
        return False

    if has_permission(user, MANAGE_ALL_DOCUMENTS):
        return True

    return (
        has_permission(user, MANAGE_OWN_DOCUMENTS)
        and document.uploaded_by == user.id
    )


def get_manageable_document(db: Session, user: User, document_id: str) -> Document:
    """Return a document the user may delete or replace, or raise."""

    document = get_accessible_document(db, user, document_id)

    if not can_manage_document(user, document):
        raise PermissionDeniedError("You can only manage documents you uploaded.")

    return document


def validate_upload_tags(user: User, requested_tags: list[str]) -> list[str]:
    """
    Check the tags an uploader wants to give a document.
    Uploaders can only use tags they hold themselves, so nobody can
    create a document they (or others) should not be able to see.
    """

    require_permission(user, UPLOAD_DOCUMENTS)

    tags = clean_access_tags(requested_tags)

    if not set(tags) <= set(user.access_tags or []):
        raise PermissionDeniedError(
            "You can only assign access tags that you hold yourself."
        )

    return tags


# --------------------------------
# SEARCH SCOPE
# --------------------------------

# Documents whose chunks may be searched. Queued and processing are
# included because a document being replaced keeps its previous
# version (its current content hash) searchable until the new one is
# ready; a brand-new upload has no chunks yet, so it adds nothing.
SEARCHABLE_STATUSES = (DOCUMENT_QUEUED, DOCUMENT_PROCESSING, DOCUMENT_READY)


def searchable_content_hashes(db: Session, user: User) -> list[str]:
    """
    Content hashes (Qdrant document IDs) of every registered document
    the user may search. Chunks in Qdrant that belong to no document
    here - e.g. left by the command-line tool, or by a document whose
    processing failed - are therefore never searched.
    """

    documents = db.scalars(
        select(Document).where(
            Document.status.in_(SEARCHABLE_STATUSES),
            Document.content_hash.is_not(None)
        )
    ).all()

    return sorted({doc.content_hash for doc in documents if can_access_document(user, doc)})


def resolve_search_scope(
    db: Session,
    user: User,
    document_ids: list[str] | None = None
) -> dict:
    """
    Work out what a question may search, from the user's database record.

    Returns:
        {"permissions": [...access tags...],
         "qdrant_document_ids": [...content hashes to search...]}

    Without attachments, every registered document the user may access
    is searched; an empty list means there is nothing to search.
    Attached documents must exist, be accessible and be ready.
    """

    require_permission(user, ASK_QUESTIONS)

    permissions = user_access_tags(user)

    if not permissions:
        raise PermissionDeniedError("Your account has no document access.")

    if not document_ids:
        return {"permissions": permissions, "qdrant_document_ids": searchable_content_hashes(db, user)}

    qdrant_document_ids = []

    for document_id in dict.fromkeys(document_ids):  # unique, keeps order

        document = get_accessible_document(db, user, document_id)

        if document.status != DOCUMENT_READY or not document.content_hash:
            raise InvalidInputError(
                f"'{document.original_filename}' is not ready for questions yet."
            )

        qdrant_document_ids.append(document.content_hash)

    return {"permissions": permissions, "qdrant_document_ids": qdrant_document_ids}
