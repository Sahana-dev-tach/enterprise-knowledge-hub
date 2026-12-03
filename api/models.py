"""
Database tables.

users          - accounts, role and document access tags
user_sessions  - login sessions (only a hash of each session token is stored)
documents      - uploaded documents, their access tags and processing status
chat_sessions  - conversations with the Knowledge Assistant
chat_messages  - questions, answers and their citations
"""

import uuid
from datetime import datetime

from sqlalchemy import JSON, DateTime, ForeignKey, Integer, String, Text, Boolean
from sqlalchemy.orm import Mapped, mapped_column, relationship

from api.database import Base, utc_now


def new_id() -> str:
    """Random, unguessable ID used as primary key."""

    return str(uuid.uuid4())


# Document processing statuses shown to users.
DOCUMENT_QUEUED = "queued"          # uploaded, waiting for a worker
DOCUMENT_PROCESSING = "processing"  # being extracted and embedded
DOCUMENT_READY = "ready"            # searchable
DOCUMENT_DUPLICATE = "duplicate"    # identical content was already uploaded
DOCUMENT_REJECTED = "rejected"      # failed validation (type, size, ...)
DOCUMENT_FAILED = "failed"          # error while processing

DOCUMENT_STATUSES = (
    DOCUMENT_QUEUED, DOCUMENT_PROCESSING, DOCUMENT_READY,
    DOCUMENT_DUPLICATE, DOCUMENT_REJECTED, DOCUMENT_FAILED
)


class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    full_name: Mapped[str] = mapped_column(String(200))
    password_hash: Mapped[str] = mapped_column(String(100))

    # "viewer", "editor" or "admin" (see USER_ROLES in settings).
    role: Mapped[str] = mapped_column(String(20))

    # Document access tags this user holds, e.g. ["internal", "pii"].
    # The only source of a user's search permissions.
    access_tags: Mapped[list] = mapped_column(JSON, default=list)

    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    failed_login_count: Mapped[int] = mapped_column(Integer, default=0)
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)

    sessions: Mapped[list["UserSession"]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )


class UserSession(Base):
    __tablename__ = "user_sessions"

    # SHA-256 hash of the session token. The token itself is only
    # ever held by the browser, so a database leak exposes no sessions.
    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    user: Mapped[User] = relationship(back_populates="sessions")


class Document(Base):
    __tablename__ = "documents"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)

    # Name shown to users.
    original_filename: Mapped[str] = mapped_column(String(255))

    # Where the uploaded file is stored on the server. Never sent to clients.
    stored_path: Mapped[str] = mapped_column(String(500))

    file_size: Mapped[int] = mapped_column(Integer, default=0)

    # SHA-256 of the content = document_id of its chunks in Qdrant.
    # Set once the document is ready.
    content_hash: Mapped[str | None] = mapped_column(String(64), index=True)

    # Users need every one of these tags to access the document.
    access_tags: Mapped[list] = mapped_column(JSON, default=list)

    uploaded_by: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True
    )

    status: Mapped[str] = mapped_column(String(20), default=DOCUMENT_QUEUED, index=True)

    # User-friendly explanation for rejected, duplicate or failed documents.
    status_reason: Mapped[str | None] = mapped_column(Text)

    chunk_count: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now
    )


class ChatSession(Base):
    __tablename__ = "chat_sessions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    title: Mapped[str] = mapped_column(String(200), default="New conversation")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)

    messages: Mapped[list["ChatMessage"]] = relationship(
        back_populates="chat_session",
        cascade="all, delete-orphan",
        order_by="ChatMessage.created_at"
    )


class ChatMessage(Base):
    __tablename__ = "chat_messages"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    chat_session_id: Mapped[str] = mapped_column(
        ForeignKey("chat_sessions.id", ondelete="CASCADE"), index=True
    )

    # "user" (question) or "assistant" (answer)
    role: Mapped[str] = mapped_column(String(20))
    content: Mapped[str] = mapped_column(Text)

    # Documents the user attached to the question (database IDs).
    attached_document_ids: Mapped[list] = mapped_column(JSON, default=list)

    # Sources cited in an answer: document name, page, section.
    citations: Mapped[list] = mapped_column(JSON, default=list)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)

    chat_session: Mapped[ChatSession] = relationship(back_populates="messages")
