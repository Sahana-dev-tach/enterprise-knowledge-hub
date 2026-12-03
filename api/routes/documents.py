"""Document upload, listing, details, status, download, replace and delete."""

from fastapi import APIRouter, Depends, File, Form, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from api.dependencies import db_session, current_user, requires
from api.models import User
from api.schemas import (
    DocumentOut,
    DocumentStatusOut,
    DocumentStatsOut,
    ReplaceResultOut,
    UploadResultOut
)
from api.services import document_service
from api.services.access_control import UPLOAD_DOCUMENTS

router = APIRouter(prefix="/documents", tags=["documents"])


@router.get("", response_model=list[DocumentOut])
def list_documents(db: Session = Depends(db_session), user: User = Depends(current_user)):
    return document_service.list_documents(db, user)


@router.get("/stats", response_model=DocumentStatsOut)
def document_stats(db: Session = Depends(db_session), user: User = Depends(current_user)):
    return document_service.document_statistics(db, user)


@router.post("", response_model=list[UploadResultOut], status_code=202)
def upload_documents(
    files: list[UploadFile] = File(...),
    access_tags: list[str] = Form(...),
    db: Session = Depends(db_session),
    user: User = Depends(requires(UPLOAD_DOCUMENTS))
):
    """Upload one or more files. Processing continues in the background."""

    return document_service.upload_documents(
        db, user, [(f.filename, f.file) for f in files], access_tags
    )


@router.get("/{document_id}", response_model=DocumentOut)
def get_document(document_id: str, db: Session = Depends(db_session),
                 user: User = Depends(current_user)):
    return document_service.get_document(db, user, document_id)


@router.get("/{document_id}/status", response_model=DocumentStatusOut)
def get_document_status(document_id: str, db: Session = Depends(db_session),
                        user: User = Depends(current_user)):
    return document_service.get_document(db, user, document_id)


@router.get("/{document_id}/download")
def download_document(document_id: str, db: Session = Depends(db_session),
                      user: User = Depends(current_user)):
    path, filename = document_service.get_document_file(db, user, document_id)

    return FileResponse(path, filename=filename, content_disposition_type="attachment")


@router.put("/{document_id}/file", response_model=ReplaceResultOut, status_code=202)
def replace_document(
    document_id: str,
    file: UploadFile = File(...),
    db: Session = Depends(db_session),
    user: User = Depends(current_user)
):
    """Upload a new version. The current version stays in use until it is processed."""

    return document_service.replace_document(db, user, document_id, file.filename, file.file)


@router.delete("/{document_id}", status_code=204)
def delete_document(document_id: str, db: Session = Depends(db_session),
                    user: User = Depends(current_user)):
    document_service.delete_document_for_user(db, user, document_id)
