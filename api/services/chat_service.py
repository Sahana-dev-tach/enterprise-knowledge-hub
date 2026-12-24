"""
Knowledge Assistant: questions, answers, citations and chat history.

Permissions always come from the logged-in user's database record
(see access_control.resolve_search_scope), never from the request.
"""

import json
import logging
from typing import Callable, Iterator

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from api.database import get_db
from api.errors import AuthenticationError, InvalidInputError, NotFoundError, PermissionDeniedError
from api.models import ChatMessage, ChatSession, Document, User, DOCUMENT_READY
from api.services.access_control import can_access_document, resolve_search_scope
from src.answer_generation.answer_generator import stream_answer
from src.answer_generation.question_answering import answer_question, prepare_answer

logger = logging.getLogger(__name__)

NO_RESULTS_MESSAGE = (
    "I could not find relevant information in the documents you can access."
)

# Guardrail reasons that simply mean "nothing relevant was found".
NO_RESULT_REASONS = {
    "No relevant documents were found.",
    "No sufficiently relevant documents were found.",
}

EXCERPT_LENGTH = 300


# --------------------------------
# CITATIONS
# --------------------------------

def ready_documents_by_hash(db: Session, user: User, content_hashes: set[str]) -> dict[str, Document]:
    """Map content hashes to ready documents the user may access."""

    if not content_hashes:
        return {}

    documents = db.scalars(
        select(Document).where(
            Document.content_hash.in_(content_hashes),
            Document.status == DOCUMENT_READY
        )
    ).all()

    return {doc.content_hash: doc for doc in documents if can_access_document(user, doc)}


def build_citations(chunks: list[dict], documents: dict[str, Document]) -> list[dict]:
    """
    One citation per distinct document/page/section, in ranking order.
    Contains only display information - never server paths.
    """

    citations = []
    seen = set()

    for chunk in chunks:

        metadata = chunk.get("metadata") or {}
        document = documents.get(chunk.get("document_id"))

        citation = {
            "document_id": document.id if document else None,
            "document_name": document.original_filename if document else chunk.get("source"),
            "page_number": metadata.get("page_number"),
            "section": metadata.get("section_path"),
            "content_type": chunk.get("content_type"),
            "excerpt": (chunk.get("text") or "")[:EXCERPT_LENGTH],
        }

        key = (citation["document_name"], citation["page_number"], citation["section"])

        if key not in seen:
            seen.add(key)
            citations.append(citation)

    return citations


def visible_citations(db: Session, user: User, citations: list[dict]) -> list[dict]:
    """
    Remove citations of documents the user can no longer access
    (e.g. after their tags changed or a document was deleted).
    """

    ids = {c["document_id"] for c in citations if c.get("document_id")}
    documents = {doc.id: doc for doc in db.scalars(select(Document).where(Document.id.in_(ids)))}

    return [
        citation for citation in citations
        if citation.get("document_id") is None
        or (
            citation["document_id"] in documents
            and can_access_document(user, documents[citation["document_id"]])
        )
    ]


# --------------------------------
# ASK
# --------------------------------

def get_or_create_chat_session(
    db: Session, user: User, chat_session_id: str | None, question: str
) -> ChatSession:

    if chat_session_id:
        chat_session = db.get(ChatSession, chat_session_id)

        if chat_session is None or chat_session.user_id != user.id:
            raise NotFoundError("Conversation not found.")

        return chat_session

    chat_session = ChatSession(user_id=user.id, title=question.strip()[:60] or "New conversation")
    db.add(chat_session)
    db.flush()

    return chat_session


def display_name_lookup(db: Session, user: User) -> Callable[[dict], str | None]:
    """
    Return a function giving the original upload name of a chunk's
    document. Names for the language model and citations come from the
    database, looked up once per document.
    """

    name_cache: dict[str, Document] = {}

    def display_name_for(chunk: dict) -> str | None:
        content_hash = chunk.get("document_id")
        if content_hash not in name_cache:
            name_cache.update(ready_documents_by_hash(db, user, {content_hash}))
        document = name_cache.get(content_hash)
        return document.original_filename if document else None

    return display_name_for


def answer_outcome(db: Session, user: User, result: dict, answer: str | None) -> tuple[str, list[dict], bool]:
    """
    Turn a question-answering result into (answer, citations, blocked).
    "Nothing relevant found" is shown as a normal answer, not as blocked.
    """

    if result["blocked"]:
        no_results = result["reason"] in NO_RESULT_REASONS
        return (NO_RESULTS_MESSAGE if no_results else result["reason"]), [], not no_results

    hashes = {chunk.get("document_id") for chunk in result["chunks"]}
    citations = build_citations(result["chunks"], ready_documents_by_hash(db, user, hashes))

    return answer, citations, False


def save_exchange(
    db: Session,
    chat_session: ChatSession,
    question: str,
    document_ids: list[str] | None,
    answer: str,
    citations: list[dict]
):
    """Add the question and answer to the conversation."""

    db.add(ChatMessage(
        chat_session_id=chat_session.id, role="user",
        content=question, attached_document_ids=list(dict.fromkeys(document_ids or []))
    ))
    db.add(ChatMessage(
        chat_session_id=chat_session.id, role="assistant",
        content=answer, citations=citations
    ))

    # The conversation may have been deleted (e.g. in another browser tab)
    # while the answer was being generated.
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise NotFoundError("This conversation was deleted while the answer was being prepared.")


def ask_question(
    db: Session,
    user: User,
    question: str,
    document_ids: list[str] | None = None,
    chat_session_id: str | None = None
) -> dict:
    """
    Answer a question using all documents the user may access, or only
    the attached `document_ids`. Saves the exchange to chat history.
    """

    scope = resolve_search_scope(db, user, document_ids)
    chat_session = get_or_create_chat_session(db, user, chat_session_id, question)

    result = answer_question(
        question,
        scope["permissions"],
        document_ids=scope["qdrant_document_ids"],
        display_name_for=display_name_lookup(db, user)
    )

    answer, citations, blocked = answer_outcome(db, user, result, result["answer"])
    save_exchange(db, chat_session, question, document_ids, answer, citations)

    return {
        "chat_session_id": chat_session.id,
        "answer": answer,
        "blocked": blocked,
        "citations": citations,
    }


# --------------------------------
# ASK WITH STREAMING (Server-Sent Events)
# --------------------------------

STREAM_ERROR_MESSAGE = "The answer could not be completed. Please try again."


def sse_event(event: str, data: dict) -> str:
    """Format one Server-Sent Event."""

    return f"event: {event}\ndata: {json.dumps(data)}\n\n"


def check_question(db: Session, user: User, document_ids: list[str] | None, chat_session_id: str | None):
    """
    Checks that must fail with a normal HTTP error (403, 404, 400)
    before streaming starts: permissions, attached documents and
    ownership of the conversation.
    """

    resolve_search_scope(db, user, document_ids)

    if chat_session_id:
        get_owned_chat_session(db, user, chat_session_id)


def stream_question(
    user_id: str,
    question: str,
    document_ids: list[str] | None = None,
    chat_session_id: str | None = None
) -> Iterator[str]:
    """
    Answer a question as a stream of Server-Sent Events:

        status - searching has started
        delta  - the next piece of the answer text
        done   - {chat_session_id, answer, blocked, citations}
        error  - {message}; nothing is saved

    Uses its own database session, because streaming continues after
    the request handler has returned. The exchange is saved only when
    the answer is complete: if the user leaves part-way, nothing is saved.
    """

    try:
        with get_db() as db:

            # Permissions are read again from the database, never from the request.
            user = db.get(User, user_id)

            if user is None or not user.is_active:
                raise AuthenticationError("Your session has ended. Please sign in again.")

            scope = resolve_search_scope(db, user, document_ids)
            chat_session = get_or_create_chat_session(db, user, chat_session_id, question)

            yield sse_event("status", {"message": "Searching your documents…"})

            result = prepare_answer(
                question,
                scope["permissions"],
                document_ids=scope["qdrant_document_ids"],
                display_name_for=display_name_lookup(db, user)
            )

            answer = None

            if not result["blocked"]:
                parts = []

                for piece in stream_answer(question, result["chunks"]):
                    parts.append(piece)
                    yield sse_event("delta", {"text": piece})

                answer = "".join(parts).strip()

            answer, citations, blocked = answer_outcome(db, user, result, answer)
            save_exchange(db, chat_session, question, document_ids, answer, citations)
            saved_session_id = chat_session.id

        # Sent only after the exchange has been committed.
        yield sse_event("done", {
            "chat_session_id": saved_session_id,
            "answer": answer,
            "blocked": blocked,
            "citations": citations,
        })

    except (AuthenticationError, PermissionDeniedError, NotFoundError, InvalidInputError) as error:
        yield sse_event("error", {"message": str(error)})

    except Exception:
        logger.exception("Streaming answer failed for user %s", user_id)
        yield sse_event("error", {"message": STREAM_ERROR_MESSAGE})


# --------------------------------
# HISTORY
# --------------------------------

def list_chat_sessions(db: Session, user: User) -> list[dict]:
    sessions = db.scalars(
        select(ChatSession)
        .where(ChatSession.user_id == user.id)
        .order_by(ChatSession.created_at.desc())
    ).all()

    return [{"id": s.id, "title": s.title, "created_at": s.created_at} for s in sessions]


def get_owned_chat_session(db: Session, user: User, chat_session_id: str) -> ChatSession:
    chat_session = db.get(ChatSession, chat_session_id)

    if chat_session is None or chat_session.user_id != user.id:
        raise NotFoundError("Conversation not found.")

    return chat_session


def get_chat_session(db: Session, user: User, chat_session_id: str) -> dict:
    chat_session = get_owned_chat_session(db, user, chat_session_id)

    return {
        "id": chat_session.id,
        "title": chat_session.title,
        "created_at": chat_session.created_at,
        "messages": [
            {
                "id": message.id,
                "role": message.role,
                "content": message.content,
                "attached_document_ids": message.attached_document_ids,
                "citations": visible_citations(db, user, message.citations or []),
                "created_at": message.created_at,
            }
            for message in chat_session.messages
        ],
    }


def delete_chat_session(db: Session, user: User, chat_session_id: str):
    db.delete(get_owned_chat_session(db, user, chat_session_id))
