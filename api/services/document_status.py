"""
Records ingestion pipeline progress in the documents table.

The pipeline (src/ingestion/pipeline.py) reports results such as
"new" or "failed" for each file. This module turns them into the
document statuses users see, with messages that never reveal server
paths, error internals or the names of other users' documents.
"""

import logging

from sqlalchemy.orm import Session

from api.database import get_db
from api.models import (
    Document,
    DOCUMENT_QUEUED,
    DOCUMENT_PROCESSING,
    DOCUMENT_READY,
    DOCUMENT_DUPLICATE,
    DOCUMENT_REJECTED,
    DOCUMENT_FAILED
)
from src.ingestion import pipeline

logger = logging.getLogger(__name__)

# Pipeline status -> document status shown to users.
STATUS_MAP = {
    pipeline.QUEUED: DOCUMENT_QUEUED,
    pipeline.PROCESSING: DOCUMENT_PROCESSING,
    pipeline.NEW: DOCUMENT_READY,
    pipeline.UPDATED: DOCUMENT_READY,
    pipeline.UNCHANGED: DOCUMENT_READY,
    pipeline.DUPLICATE: DOCUMENT_DUPLICATE,
    pipeline.SKIPPED: DOCUMENT_REJECTED,
    pipeline.FAILED: DOCUMENT_FAILED,
}

DUPLICATE_MESSAGE = "This content has already been uploaded."
FAILED_MESSAGE = "The document could not be processed. Check that the file is not damaged."
MISSING_FILE_MESSAGE = "The uploaded file could not be found."


def user_facing_reason(result: dict) -> str | None:
    """Turn a pipeline reason into a safe message for users."""

    status = result["status"]
    reason = result.get("reason") or ""

    if status == pipeline.DUPLICATE:
        # The pipeline names the original file, which may belong to
        # someone with different permissions, so it is not shown.
        return DUPLICATE_MESSAGE

    if status == pipeline.FAILED:
        return FAILED_MESSAGE

    if status == pipeline.SKIPPED:
        # Validation messages are user-friendly, except those that
        # contain a server path.
        if reason.startswith(("File not found", "Path is not a file")):
            return MISSING_FILE_MESSAGE
        return reason

    return None


def apply_pipeline_result(db: Session, document: Document, result: dict):
    """Update a document record from a pipeline status update."""

    document.status = STATUS_MAP[result["status"]]
    document.status_reason = user_facing_reason(result)

    if result["status"] in (pipeline.NEW, pipeline.UPDATED):
        document.content_hash = result["document_id"]
        document.chunk_count = result["chunk_count"]

    elif result["status"] == pipeline.UNCHANGED and result.get("document_id"):
        document.content_hash = result["document_id"]

    # Full technical details stay in the server log.
    if result["status"] in (pipeline.FAILED, pipeline.SKIPPED):
        logger.warning(
            "Document %s %s: %s", document.id, result["status"], result.get("reason")
        )


def make_status_recorder(document_ids_by_path: dict[str, str]):
    """
    Create a pipeline on_status callback that saves each update to the
    documents table. Each update uses its own database session, so it is
    safe to call from the pipeline's worker threads.

    document_ids_by_path: file path given to the pipeline -> Document.id
    """

    def record(result: dict):

        document_id = document_ids_by_path.get(result["file_path"])

        if document_id is None:
            return

        try:
            with get_db() as db:
                document = db.get(Document, document_id)
                if document is not None:
                    apply_pipeline_result(db, document, result)
        except Exception:
            # A status-tracking problem must never stop ingestion.
            logger.exception("Could not record status for document %s", document_id)

    return record
