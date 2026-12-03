"""Knowledge Assistant: ask questions and view conversation history."""

from fastapi import APIRouter, Depends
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
