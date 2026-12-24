"""
Document management: upload, replace, delete, list and statistics.

Uploaded files are saved under random names in UPLOAD_DIR and then
processed in the background by the shared ingestion pipeline
(src/ingestion/pipeline.py). The database is the source of truth for
which documents exist; Qdrant holds their searchable chunks.
"""

import hashlib
import logging
import shutil
import uuid
from collections import Counter
from pathlib import Path, PureWindowsPath
from typing import BinaryIO

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from api.database import get_db
from api.errors import InvalidInputError
from api.models import (
    Document,
    User,
    DOCUMENT_QUEUED,
    DOCUMENT_PROCESSING,
    DOCUMENT_READY,
    DOCUMENT_DUPLICATE,
    DOCUMENT_REJECTED,
    DOCUMENT_FAILED
)
from api.services import ingestion_worker
from api.services.access_control import (
    list_accessible_documents,
    get_accessible_document,
    get_manageable_document,
    can_manage_document,
    validate_upload_tags
)
from api.services.document_status import (
    apply_pipeline_result,
    make_status_recorder,
    user_facing_reason,
    DUPLICATE_MESSAGE
)
from config.settings import (
    UPLOAD_DIR,
    PROCESSED_IMAGES_DIR,
    SUPPORTED_EXTENSIONS,
    MAX_FILE_SIZE_BYTES,
    MAX_FILE_SIZE_MB,
    MAX_FILES_PER_UPLOAD
)
from src.cache.redis_cache import invalidate_cache
from src.ingestion import pipeline
from src.vector_store.vector_store import count_chunks_by_document, delete_document, get_stored_source_path

logger = logging.getLogger(__name__)

# Documents in these states hold their content hash; a new upload with
# the same content is reported as a duplicate.
ACTIVE_STATUSES = (DOCUMENT_QUEUED, DOCUMENT_PROCESSING, DOCUMENT_READY)


# --------------------------------
# HELPERS
# --------------------------------

def safe_display_name(filename: str | None) -> str:
    """
    The name shown to users: the file name only (no folders from the
    uploader's computer), without control characters, max 255 chars.
    """

    name = PureWindowsPath(filename or "").name  # handles / and \
    name = "".join(char for char in name if char.isprintable()).strip()

    return name[:255] or "document"


def save_upload(source: BinaryIO, destination: Path) -> tuple[int, str]:
    """
    Stream an uploaded file to disk in blocks, stopping as soon as it
    exceeds the size limit. Returns (size in bytes, SHA-256 hash).
    """

    sha256 = hashlib.sha256()
    size = 0

    destination.parent.mkdir(parents=True, exist_ok=True)

    try:
        with open(destination, "wb") as output:
            for block in iter(lambda: source.read(1024 * 1024), b""):
                size += len(block)

                if size > MAX_FILE_SIZE_BYTES:
                    raise InvalidInputError(
                        f"File exceeds the maximum allowed size of {MAX_FILE_SIZE_MB} MB."
                    )

                sha256.update(block)
                output.write(block)
    except Exception:
        destination.unlink(missing_ok=True)
        raise

    return size, sha256.hexdigest()


def find_active_document_with_content(
    db: Session, content_hash: str, exclude_id: str | None = None
) -> Document | None:
    """Return another active document with identical content, if any."""

    query = select(Document).where(
        Document.content_hash == content_hash,
        Document.status.in_(ACTIVE_STATUSES)
    )

    if exclude_id:
        query = query.where(Document.id != exclude_id)

    return db.scalars(query).first()


def remove_orphan_chunks(db: Session, content_hash: str, document: Document):
    """
    Delete Qdrant chunks with this content that no document in the
    database owns (e.g. left by the command-line tool), so the upload
    is indexed with its own access tags instead of being reported as
    a duplicate of something users cannot see.
    """

    stored_path = get_stored_source_path(content_hash)

    if stored_path is None or stored_path == str(Path(document.stored_path).resolve()):
        return

    if find_active_document_with_content(db, content_hash, exclude_id=document.id):
        return

    logger.info("Removing orphan chunks for content %s", content_hash[:12])
    delete_document(content_hash)


def remove_document_files(stored_path: str | None, content_hash: str | None):
    """Delete an uploaded file and any images extracted from it."""

    if not stored_path:
        return

    path = Path(stored_path)
    path.unlink(missing_ok=True)

    if content_hash:
        images_dir = PROCESSED_IMAGES_DIR / f"{path.stem}_{content_hash[:12]}"
        shutil.rmtree(images_dir, ignore_errors=True)


def document_to_dict(document: Document, user: User, uploader_name: str | None = None) -> dict:
    """Document details safe to send to the browser (no server paths)."""

    return {
        "id": document.id,
        "filename": document.original_filename,
        "file_type": Path(document.original_filename).suffix.lower().lstrip("."),
        "file_size": document.file_size,
        "access_tags": document.access_tags,
        "status": document.status,
        "status_reason": document.status_reason,
        "chunk_count": document.chunk_count,
        "uploaded_by": uploader_name,
        "created_at": document.created_at,
        "updated_at": document.updated_at,
        "can_manage": can_manage_document(user, document),
    }


# --------------------------------
# UPLOAD
# --------------------------------

def upload_documents(
    db: Session,
    user: User,
    files: list[tuple[str, BinaryIO]],
    access_tags: list[str]
) -> list[dict]:
    """
    Save uploaded files and queue them for background processing.

    files: (original filename, file object) pairs.
    Returns one result per file: accepted files get a document ID and
    status "queued"; others are "rejected" or "duplicate" with a reason.
    """

    tags = validate_upload_tags(user, access_tags)

    if not files:
        raise InvalidInputError("No files were uploaded.")

    if len(files) > MAX_FILES_PER_UPLOAD:
        raise InvalidInputError(f"Upload at most {MAX_FILES_PER_UPLOAD} files at a time.")

    results = []
    queued_ids = []

    for filename, file_object in files:

        name = safe_display_name(filename)
        extension = Path(name).suffix.lower()

        def rejected(reason, status=DOCUMENT_REJECTED):
            return {"filename": name, "document_id": None, "status": status, "reason": reason}

        # Quick checks before saving; the pipeline validates the content again.
        if extension not in SUPPORTED_EXTENSIONS:
            results.append(rejected(f"Unsupported file format: {extension or 'none'}"))
            continue

        #  Once a document passes validation, it is saved to disk with a random name and queued for processing.
        stored_path = UPLOAD_DIR / f"{uuid.uuid4().hex}{extension}"

        try:
            size, content_hash = save_upload(file_object, stored_path)
        except InvalidInputError as error:
            results.append(rejected(str(error)))
            continue

        if size == 0:
            stored_path.unlink(missing_ok=True)
            results.append(rejected("The uploaded file is empty."))
            continue

        if find_active_document_with_content(db, content_hash):
            stored_path.unlink(missing_ok=True)
            results.append(rejected(DUPLICATE_MESSAGE, status=DOCUMENT_DUPLICATE))
            continue

        document = Document(
            original_filename=name,
            stored_path=str(stored_path),
            file_size=size,
            content_hash=content_hash,
            access_tags=tags,
            uploaded_by=user.id,
            status=DOCUMENT_QUEUED
        )

        db.add(document)
        db.flush()  # later files in this upload see it as a duplicate

        queued_ids.append(document.id)
        results.append({
            "filename": name, "document_id": document.id,
            "status": DOCUMENT_QUEUED, "reason": None
        })

    # Workers use their own database sessions, so the records
    # must be saved before processing starts.
    db.commit()

    for document_id in queued_ids:
        ingestion_worker.submit(process_uploaded_document, document_id)

    logger.info("User %s uploaded %d file(s), %d queued", user.email, len(files), len(queued_ids))

    return results


def process_uploaded_document(document_id: str):
    """Background task: run the ingestion pipeline for one document."""

    with get_db() as db:
        document = db.get(Document, document_id)

        if document is None:
            return

        stored_path = document.stored_path
        access_tags = list(document.access_tags)
        remove_orphan_chunks(db, document.content_hash, document)

    result = pipeline.ingest_file(
        stored_path,
        access_tags,
        on_status=make_status_recorder({stored_path: document_id})
    )

    if result["status"] in (pipeline.NEW, pipeline.UPDATED):
        invalidate_cache()

    elif result["status"] not in (pipeline.UNCHANGED,):
        # Rejected, duplicate or failed: the stored file is not needed.
        remove_document_files(stored_path, result.get("document_id"))


# --------------------------------
# REPLACE
# --------------------------------

def replace_document(
    db: Session,
    user: User,
    document_id: str,
    filename: str,
    file_object: BinaryIO
) -> dict:
    """
    Upload a new version of a document. The previous version stays
    searchable until the new one has been processed successfully.
    """

    document = get_manageable_document(db, user, document_id)

    if document.status in (DOCUMENT_QUEUED, DOCUMENT_PROCESSING):
        raise InvalidInputError("This document is still being processed. Try again shortly.")

    name = safe_display_name(filename)
    extension = Path(name).suffix.lower()

    if extension not in SUPPORTED_EXTENSIONS:
        raise InvalidInputError(f"Unsupported file format: {extension or 'none'}")

    new_path = UPLOAD_DIR / f"{uuid.uuid4().hex}{extension}"
    size, new_hash = save_upload(file_object, new_path)

    if size == 0:
        new_path.unlink(missing_ok=True)
        raise InvalidInputError("The uploaded file is empty.")

    if new_hash == document.content_hash:
        new_path.unlink(missing_ok=True)
        return {"document_id": document.id, "status": document.status,
                "reason": "The new file is identical to the current version."}

    if find_active_document_with_content(db, new_hash, exclude_id=document.id):
        new_path.unlink(missing_ok=True)
        raise InvalidInputError(DUPLICATE_MESSAGE)

    replacement = {
        "new_path": str(new_path),
        "new_hash": new_hash,
        "new_name": name,
        "new_size": size,
        "old_hash": document.content_hash if document.status == DOCUMENT_READY else None,
    }

    document.status = DOCUMENT_QUEUED
    document.status_reason = None
    db.commit()

    ingestion_worker.submit(process_replacement, document.id, replacement)

    return {"document_id": document.id, "status": DOCUMENT_QUEUED, "reason": None}


def process_replacement(document_id: str, replacement: dict):
    """Background task: ingest a new version, then switch over or roll back."""

    with get_db() as db:
        document = db.get(Document, document_id)

        if document is None:
            Path(replacement["new_path"]).unlink(missing_ok=True)
            return

        access_tags = list(document.access_tags)
        document.status = DOCUMENT_PROCESSING

        stale = get_stored_source_path(replacement["new_hash"])
        if stale and not find_active_document_with_content(db, replacement["new_hash"], document.id):
            delete_document(replacement["new_hash"])

    result = pipeline.ingest_file(
        replacement["new_path"],
        access_tags,
        replaces_document_id=replacement["old_hash"]
    )

    with get_db() as db:
        document = db.get(Document, document_id)

        if result["status"] in (pipeline.NEW, pipeline.UPDATED):
            old_path, old_hash = document.stored_path, document.content_hash

            document.stored_path = replacement["new_path"]
            document.original_filename = replacement["new_name"]
            document.file_size = replacement["new_size"]
            apply_pipeline_result(db, document, result)

            remove_document_files(old_path, old_hash)
            invalidate_cache()

        else:
            # Keep the previous version.
            Path(replacement["new_path"]).unlink(missing_ok=True)
            document.status = DOCUMENT_READY if replacement["old_hash"] else DOCUMENT_FAILED
            document.status_reason = (
                f"Replacement failed: {user_facing_reason(result)} "
                "The previous version is still in use."
            )


# --------------------------------
# DELETE
# --------------------------------

def delete_document_for_user(db: Session, user: User, document_id: str):
    """Delete a document, its searchable chunks and its files."""

    document = get_manageable_document(db, user, document_id)

    if document.status in (DOCUMENT_QUEUED, DOCUMENT_PROCESSING):
        raise InvalidInputError("This document is still being processed. Try again shortly.")

    content_hash = document.content_hash
    stored_path = document.stored_path

    # Remove its chunks whatever its status (processing can fail after
    # the chunks were stored), unless another document uses the same content.
    if content_hash and not find_active_document_with_content(db, content_hash, exclude_id=document.id):
        delete_document(content_hash)

    db.delete(document)
    db.commit()

    remove_document_files(stored_path, content_hash)

    # Cached answers may contain the deleted document.
    invalidate_cache()

    logger.info("User %s deleted document %s", user.email, document_id)


# --------------------------------
# ORPHAN CHUNKS
# --------------------------------

def find_orphan_chunks(db: Session) -> dict[str, dict]:
    """
    Chunks in Qdrant that belong to no active document in the database:
    {content hash: {"chunks": count, "source": stored file name}}.

    They come from the command-line tool (main.py), which stores chunks
    without a database record, or from documents whose processing failed.
    Questions never search them (see access_control.searchable_content_hashes),
    but they take up space and can be removed with delete_orphan_chunks.
    """

    registered = set(db.scalars(
        select(Document.content_hash).where(
            Document.status.in_(ACTIVE_STATUSES),
            Document.content_hash.is_not(None)
        )
    ))

    return {
        content_hash: info
        for content_hash, info in count_chunks_by_document().items()
        if content_hash not in registered
    }


def delete_orphan_chunks(db: Session) -> dict[str, dict]:
    """
    Delete orphan chunks and return what was deleted. Refused while
    documents are being processed: a replacement stores its new chunks
    before the database is updated, so they would look like orphans.
    """

    busy = db.scalar(
        select(func.count()).select_from(Document).where(
            Document.status.in_((DOCUMENT_QUEUED, DOCUMENT_PROCESSING))
        )
    )

    if busy:
        raise InvalidInputError(
            f"{busy} document(s) are still being processed. Try again when processing has finished."
        )

    orphans = find_orphan_chunks(db)

    for content_hash in orphans:
        delete_document(content_hash)

    if orphans:
        invalidate_cache()
        logger.info("Deleted orphan chunks of %d document(s)", len(orphans))

    return orphans


# --------------------------------
# LIST, VIEW, STATISTICS, DOWNLOAD
# --------------------------------

def uploader_names(db: Session, documents: list[Document]) -> dict[str, str]:
    """Map uploader user IDs to names."""

    ids = {doc.uploaded_by for doc in documents if doc.uploaded_by}

    if not ids:
        return {}

    users = db.scalars(select(User).where(User.id.in_(ids))).all()

    return {u.id: u.full_name for u in users}


def list_documents(db: Session, user: User) -> list[dict]:
    """All documents the user may see."""

    documents = list_accessible_documents(db, user)
    names = uploader_names(db, documents)

    return [document_to_dict(doc, user, names.get(doc.uploaded_by)) for doc in documents]


def get_document(db: Session, user: User, document_id: str) -> dict:
    document = get_accessible_document(db, user, document_id)
    names = uploader_names(db, [document])

    return document_to_dict(document, user, names.get(document.uploaded_by))


def document_statistics(db: Session, user: User) -> dict:
    """Dashboard numbers, counting only documents the user may see."""

    documents = list_accessible_documents(db, user)
    ready = [doc for doc in documents if doc.status == DOCUMENT_READY]

    return {
        "total_documents": len(documents),
        "ready_documents": len(ready),
        "total_chunks": sum(doc.chunk_count for doc in ready),
        "by_status": dict(Counter(doc.status for doc in documents)),
        "by_file_type": dict(Counter(
            Path(doc.original_filename).suffix.lower().lstrip(".") for doc in ready
        )),
    }


def get_document_file(db: Session, user: User, document_id: str) -> tuple[Path, str]:
    """Return (server path, download name) for a ready document."""

    document = get_accessible_document(db, user, document_id)
    path = Path(document.stored_path)

    if document.status != DOCUMENT_READY or not path.is_file():
        raise InvalidInputError("This document is not available for download.")

    return path, document.original_filename


# --------------------------------
# STARTUP RECOVERY
# --------------------------------

def resume_unfinished_documents() -> int:
    """
    Re-queue documents left "queued" or "processing" by a previous run
    (e.g. after a restart). Already-indexed content is recognised by its
    hash, so it is not processed twice. Returns how many were re-queued.
    """

    with get_db() as db:
        documents = db.scalars(
            select(Document).where(Document.status.in_((DOCUMENT_QUEUED, DOCUMENT_PROCESSING)))
        ).all()

        resumed = []

        for document in documents:
            if Path(document.stored_path).is_file():
                document.status = DOCUMENT_QUEUED
                resumed.append(document.id)
            else:
                document.status = DOCUMENT_FAILED
                document.status_reason = "The uploaded file was lost. Please upload it again."

    for document_id in resumed:
        ingestion_worker.submit(process_uploaded_document, document_id)

    if resumed:
        logger.info("Resumed processing of %d document(s)", len(resumed))

    return len(resumed)
