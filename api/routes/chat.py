"""Knowledge Assistant: ask questions and view conversation history."""

from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from api.dependencies import db_session, current_user
from api.models import User
from api.schemas import AskRequest, AskResponse, ChatSessionOut, ChatSessionDetailOut
from api.services import chat_service

router = APIRouter(prefix="/chat", tags=["chat"])


@router.post("/ask", response_model=AskResponse)
def ask(body: AskRequest, db: Session = Depends(db_session),
        user: User = Depends(current_user)):
    """
    Ask a question. Without document_ids, all documents the user may
    access are searched; with document_ids, only those documents.
    """

    return chat_service.ask_question(
        db, user, body.question, body.document_ids, body.chat_session_id
    )


@router.post("/ask/stream")
def ask_stream(body: AskRequest, db: Session = Depends(db_session),
               user: User = Depends(current_user)):
    """
    Ask a question and receive the answer as Server-Sent Events while
    it is written (see chat_service.stream_question for the events).
    Login, CSRF, permission and conversation checks happen first, so
    they fail with normal HTTP errors before streaming starts.
    """

    chat_service.check_question(db, user, body.document_ids, body.chat_session_id)

    return StreamingResponse(
        chat_service.stream_question(
            user.id, body.question, body.document_ids, body.chat_session_id
        ),
        media_type="text/event-stream",
        # no-transform and X-Accel-Buffering stop proxies from holding
        # the stream back and sending it all at once.
        headers={"Cache-Control": "no-store, no-transform", "X-Accel-Buffering": "no"}
    )


@router.get("/sessions", response_model=list[ChatSessionOut])
def list_sessions(db: Session = Depends(db_session), user: User = Depends(current_user)):
    return chat_service.list_chat_sessions(db, user)


@router.get("/sessions/{chat_session_id}", response_model=ChatSessionDetailOut)
def get_session(chat_session_id: str, db: Session = Depends(db_session),
                user: User = Depends(current_user)):
    return chat_service.get_chat_session(db, user, chat_session_id)


@router.delete("/sessions/{chat_session_id}", status_code=204)
def delete_session(chat_session_id: str, db: Session = Depends(db_session),
                   user: User = Depends(current_user)):
    chat_service.delete_chat_session(db, user, chat_session_id)
