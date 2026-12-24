"""
Tests for authentication, sessions, role-based access control,
document permissions and pipeline status tracking.

Most tests use a temporary SQLite database. The last test runs the
login flow against the real PostgreSQL database (skipped if it is
not running) and removes everything it creates.
"""

import uuid
from datetime import timedelta

import bcrypt
import pytest
from sqlalchemy import select, text

import api.database as database
import api.security as security
from api.database import Base, get_db, utc_now
from api.errors import (
    AuthenticationError, PermissionDeniedError, NotFoundError, InvalidInputError
)
from api.models import (
    Document, User, UserSession,
    DOCUMENT_QUEUED, DOCUMENT_READY, DOCUMENT_DUPLICATE, DOCUMENT_REJECTED, DOCUMENT_FAILED
)
from api.services import access_control as ac
from api.services.auth_service import (
    create_user, login, get_user_for_session, logout, deactivate_user,
    delete_expired_sessions, LOGIN_FAILED_MESSAGE
)
from api.services.document_status import (
    apply_pipeline_result, make_status_recorder,
    DUPLICATE_MESSAGE, FAILED_MESSAGE, MISSING_FILE_MESSAGE
)
from config.settings import DATABASE_URL, MAX_FAILED_LOGINS
from src.ingestion import pipeline
from src.retrieval.retriever import retrieve_chunks

PASSWORD = "Correct-Horse-42"


@pytest.fixture
def db_session(tmp_path, monkeypatch):
    """A fresh SQLite database for each test."""

    # Fast bcrypt in tests (production uses the secure default cost).
    real_gensalt = bcrypt.gensalt
    monkeypatch.setattr(security.bcrypt, "gensalt", lambda: real_gensalt(rounds=4))

    engine = database.configure_database(f"sqlite:///{tmp_path / 'test.db'}")
    Base.metadata.create_all(engine)

    yield

    engine.dispose()
    database.configure_database(DATABASE_URL)


def make_user(role="viewer", tags=("internal",), email=None):
    with get_db() as db:
        return create_user(
            db, email or f"{uuid.uuid4().hex[:8]}@example.com",
            PASSWORD, "Test User", role, list(tags)
        )


def make_document(uploader=None, tags=("internal",), status=DOCUMENT_READY, content_hash=None):
    with get_db() as db:
        document = Document(
            original_filename="policy.txt",
            stored_path="/server/uploads/x.txt",
            access_tags=list(tags),
            uploaded_by=uploader.id if uploader else None,
            status=status,
            content_hash=content_hash or uuid.uuid4().hex
        )
        db.add(document)
        db.flush()
        return document


# ----------------------------------
# USER ACCOUNTS
# ----------------------------------

@pytest.mark.parametrize("email,password,role,tags,message", [
    ("not-an-email", PASSWORD, "viewer", ["internal"], "valid email"),
    ("a@example.com", PASSWORD, "superuser", ["internal"], "Role must be"),
    ("a@example.com", "short1!", "viewer", ["internal"], "at least"),
    ("a@example.com", "onlylettershere", "viewer", ["internal"], "mix letters"),
    ("a@example.com", "x1" * 40, "viewer", ["internal"], "at most"),
    ("a@example.com", PASSWORD, "viewer", ["secret"], "Invalid access tags"),
    ("a@example.com", PASSWORD, "viewer", [], "At least one access tag"),
])
def test_create_user_validation(db_session, email, password, role, tags, message):
    with pytest.raises(InvalidInputError, match=message):
        with get_db() as db:
            create_user(db, email, password, "Name", role, tags)


def test_passwords_are_hashed_and_emails_unique(db_session):

    user = make_user(email="Alice@Example.com")

    assert user.email == "alice@example.com"
    assert user.password_hash.startswith("$2") and PASSWORD not in user.password_hash

    with pytest.raises(InvalidInputError, match="already exists"):
        make_user(email="ALICE@example.com")


# ----------------------------------
# LOGIN, SESSIONS AND LOGOUT
# ----------------------------------

def test_login_creates_session_storing_only_token_hash(db_session):

    user = make_user()

    with get_db() as db:
        _, token = login(db, user.email, PASSWORD)

    with get_db() as db:
        assert get_user_for_session(db, token).id == user.id
        stored = db.scalars(select(UserSession)).all()
        assert len(stored) == 1 and stored[0].token_hash != token


def test_wrong_password_and_unknown_email_give_same_error(db_session):

    user = make_user()

    for email, password in [(user.email, "Wrong-Password-1"), ("nobody@example.com", PASSWORD)]:
        with pytest.raises(AuthenticationError) as error:
            with get_db() as db:
                login(db, email, password)
        assert str(error.value) == LOGIN_FAILED_MESSAGE


def test_account_locks_after_repeated_failures(db_session):

    user = make_user()

    for _ in range(MAX_FAILED_LOGINS):
        with pytest.raises(AuthenticationError):
            with get_db() as db:
                login(db, user.email, "Wrong-Password-1")

    # Locked: even the correct password is refused.
    with pytest.raises(AuthenticationError):
        with get_db() as db:
            login(db, user.email, PASSWORD)

    # After the lockout period the correct password works again.
    with get_db() as db:
        db.get(User, user.id).locked_until = utc_now() - timedelta(minutes=1)

    with get_db() as db:
        logged_in, _ = login(db, user.email, PASSWORD)
        assert logged_in.failed_login_count == 0


def test_logout_and_expiry_end_sessions(db_session):

    user = make_user()

    with get_db() as db:
        _, token = login(db, user.email, PASSWORD)
        _, expiring_token = login(db, user.email, PASSWORD)

    with get_db() as db:
        logout(db, token)

    with pytest.raises(AuthenticationError):
        with get_db() as db:
            get_user_for_session(db, token)

    with get_db() as db:
        for session in db.scalars(select(UserSession)).all():
            session.expires_at = utc_now() - timedelta(seconds=1)

    with pytest.raises(AuthenticationError, match="expired"):
        with get_db() as db:
            get_user_for_session(db, expiring_token)

    with get_db() as db:
        assert db.scalars(select(UserSession)).all() == []


def test_deactivated_user_cannot_log_in_or_use_sessions(db_session):

    user = make_user()

    with get_db() as db:
        _, token = login(db, user.email, PASSWORD)

    with get_db() as db:
        deactivate_user(db, db.get(User, user.id))

    with pytest.raises(AuthenticationError):
        with get_db() as db:
            get_user_for_session(db, token)

    with pytest.raises(AuthenticationError):
        with get_db() as db:
            login(db, user.email, PASSWORD)


def test_cleanup_removes_only_expired_sessions(db_session):

    user = make_user()

    with get_db() as db:
        login(db, user.email, PASSWORD)
        login(db, user.email, PASSWORD)

    with get_db() as db:
        db.scalars(select(UserSession)).first().expires_at = utc_now() - timedelta(hours=1)

    with get_db() as db:
        assert delete_expired_sessions(db) == 1


# ----------------------------------
# ROLES
# ----------------------------------

@pytest.mark.parametrize("role,allowed", [
    ("viewer", {ac.ASK_QUESTIONS, ac.VIEW_DOCUMENTS}),
    ("editor", {ac.ASK_QUESTIONS, ac.VIEW_DOCUMENTS, ac.UPLOAD_DOCUMENTS, ac.MANAGE_OWN_DOCUMENTS}),
    ("admin", {ac.ASK_QUESTIONS, ac.VIEW_DOCUMENTS, ac.UPLOAD_DOCUMENTS,
               ac.MANAGE_OWN_DOCUMENTS, ac.MANAGE_ALL_DOCUMENTS, ac.MANAGE_USERS}),
])
def test_role_permissions(db_session, role, allowed):

    user = make_user(role=role)
    every_action = set().union(*ac.ROLE_PERMISSIONS.values())

    for action in every_action:
        assert ac.has_permission(user, action) == (action in allowed)


# ----------------------------------
# DOCUMENT ACCESS
# ----------------------------------

@pytest.mark.parametrize("user_tags,document_tags,expected", [
    (["internal"], ["internal"], True),
    (["internal", "pii"], ["internal", "pii"], True),
    (["internal"], ["internal", "pii"], False),   # must hold EVERY tag
    (["internal"], ["external"], False),
    (["internal", "external", "pii"], [], False),  # untagged: fail closed
])
def test_tag_rule(db_session, user_tags, document_tags, expected):
    user = make_user(tags=user_tags)
    assert ac.can_access_tags(user, document_tags) is expected


def test_users_only_see_accessible_documents(db_session):

    viewer = make_user(tags=["internal"])
    internal_doc = make_document(tags=["internal"])
    pii_doc = make_document(tags=["internal", "pii"])

    with get_db() as db:
        visible = ac.list_accessible_documents(db, viewer)
        assert [doc.id for doc in visible] == [internal_doc.id]

        # A forbidden document looks exactly like a missing one.
        for document_id in (pii_doc.id, "does-not-exist"):
            with pytest.raises(NotFoundError, match="Document not found"):
                ac.get_accessible_document(db, viewer, document_id)


def test_admins_are_limited_by_their_tags_too(db_session):

    admin = make_user(role="admin", tags=["internal"])
    pii_doc = make_document(tags=["pii"])

    with get_db() as db:
        with pytest.raises(NotFoundError):
            ac.get_accessible_document(db, admin, pii_doc.id)


def test_who_can_manage_a_document(db_session):

    owner = make_user(role="editor")
    other_editor = make_user(role="editor")
    viewer = make_user(role="viewer")
    admin = make_user(role="admin")
    document = make_document(uploader=owner)

    assert ac.can_manage_document(owner, document)
    assert ac.can_manage_document(admin, document)
    assert not ac.can_manage_document(other_editor, document)
    assert not ac.can_manage_document(viewer, document)

    with get_db() as db:
        with pytest.raises(PermissionDeniedError):
            ac.get_manageable_document(db, other_editor, document.id)


def test_upload_tags_must_be_held_by_uploader(db_session):

    editor = make_user(role="editor", tags=["internal"])
    viewer = make_user(role="viewer", tags=["internal"])

    assert ac.validate_upload_tags(editor, ["Internal "]) == ["internal"]

    with pytest.raises(PermissionDeniedError, match="tags that you hold"):
        ac.validate_upload_tags(editor, ["internal", "pii"])

    with pytest.raises(PermissionDeniedError):
        ac.validate_upload_tags(viewer, ["internal"])


# ----------------------------------
# SEARCH SCOPE
# ----------------------------------

def test_search_scope_comes_from_database(db_session):

    user = make_user(tags=["pii", "internal"])

    with get_db() as db:
        scope = ac.resolve_search_scope(db, user)

    # No documents registered yet: nothing to search (never "no filter").
    assert scope == {"permissions": ["internal", "pii"], "qdrant_document_ids": []}


def test_search_scope_lists_only_registered_accessible_documents(db_session):

    user = make_user(tags=["internal"])
    ready = make_document(tags=["internal"], content_hash="a" * 64)
    being_replaced = make_document(tags=["internal"], status=DOCUMENT_QUEUED, content_hash="b" * 64)
    make_document(tags=["internal"], status=DOCUMENT_FAILED, content_hash="c" * 64)
    make_document(tags=["internal", "pii"], content_hash="d" * 64)

    with get_db() as db:
        scope = ac.resolve_search_scope(db, user)

    # Failed documents and documents the user may not access are left out.
    assert scope["qdrant_document_ids"] == sorted([ready.content_hash, being_replaced.content_hash])


def test_attached_documents_are_checked(db_session):

    user = make_user(tags=["internal"])
    ready = make_document(tags=["internal"], content_hash="a" * 64)
    queued = make_document(tags=["internal"], status=DOCUMENT_QUEUED)
    forbidden = make_document(tags=["pii"])

    with get_db() as db:
        scope = ac.resolve_search_scope(db, user, [ready.id, ready.id])
        assert scope["qdrant_document_ids"] == ["a" * 64]

        with pytest.raises(InvalidInputError, match="not ready"):
            ac.resolve_search_scope(db, user, [queued.id])

        with pytest.raises(NotFoundError):
            ac.resolve_search_scope(db, user, [ready.id, forbidden.id])


# ----------------------------------
# PIPELINE STATUS TRACKING
# ----------------------------------

@pytest.mark.parametrize("result,status,reason", [
    ({"status": "new", "document_id": "h", "chunk_count": 3}, DOCUMENT_READY, None),
    ({"status": "duplicate", "reason": "Same content as secret_pii_file.pdf"},
     DOCUMENT_DUPLICATE, DUPLICATE_MESSAGE),
    ({"status": "failed", "reason": "ConversionError: C:\\server\\path"}, DOCUMENT_FAILED, FAILED_MESSAGE),
    ({"status": "skipped", "reason": "File not found: C:\\server\\uploads\\x.pdf"},
     DOCUMENT_REJECTED, MISSING_FILE_MESSAGE),
    ({"status": "skipped", "reason": "Unsupported file format: .exe"},
     DOCUMENT_REJECTED, "Unsupported file format: .exe"),
])
def test_status_messages_hide_internal_details(db_session, result, status, reason):

    result = {"document_id": None, "chunk_count": 0, "reason": None, **result}
    document = Document(original_filename="x", stored_path="x", access_tags=["internal"])

    with get_db() as db:
        apply_pipeline_result(db, document, result)

    assert document.status == status
    assert document.status_reason == reason


def test_pipeline_progress_is_saved_and_documents_become_searchable(db_session, tmp_path):

    editor = make_user(role="editor", tags=["internal"])
    viewer = make_user(role="viewer", tags=["internal"])

    good = tmp_path / "leave.txt"
    good.write_text("Annual leave is 25 days per year.", encoding="utf-8")
    copy = tmp_path / "leave_copy.txt"
    copy.write_text("Annual leave is 25 days per year.", encoding="utf-8")
    bad = tmp_path / "virus.exe"
    bad.write_bytes(b"MZ binary")

    paths = [str(good), str(copy), str(bad)]
    documents = {path: make_document(uploader=editor, status=DOCUMENT_QUEUED) for path in paths}

    pipeline.ingest_files(
        paths,
        access_tags=["internal"],
        on_status=make_status_recorder({path: doc.id for path, doc in documents.items()})
    )

    with get_db() as db:
        stored = {path: db.get(Document, doc.id) for path, doc in documents.items()}

    assert stored[str(good)].status == DOCUMENT_READY
    assert stored[str(good)].chunk_count == 1
    assert stored[str(copy)].status == DOCUMENT_DUPLICATE
    assert stored[str(bad)].status == DOCUMENT_REJECTED

    # The ready document can now be attached to a question.
    with get_db() as db:
        scope = ac.resolve_search_scope(db, viewer, [stored[str(good)].id])

    found = retrieve_chunks(
        "annual leave", scope["permissions"], document_ids=scope["qdrant_document_ids"]
    )

    assert found and found[0]["document_id"] == stored[str(good)].content_hash


# ----------------------------------
# REAL POSTGRESQL (integration)
# ----------------------------------

def postgres_available() -> bool:
    try:
        engine = database.create_db_engine(DATABASE_URL)
        with engine.connect() as connection:
            connection.execute(text("select 1 from users limit 1"))
        engine.dispose()
        return True
    except Exception:
        return False


@pytest.mark.skipif(not postgres_available(), reason="PostgreSQL not running or not migrated")
def test_login_flow_on_postgres():

    email = f"pytest-{uuid.uuid4().hex[:10]}@example.com"

    try:
        with get_db() as db:
            create_user(db, email, PASSWORD, "Integration Test", "viewer", ["internal"])

        with get_db() as db:
            user, token = login(db, email, PASSWORD)

        with get_db() as db:
            assert get_user_for_session(db, token).email == email
            logout(db, token)

        with pytest.raises(AuthenticationError):
            with get_db() as db:
                get_user_for_session(db, token)

    finally:
        with get_db() as db:
            user = db.scalar(select(User).where(User.email == email))
            if user is not None:
                db.delete(user)
