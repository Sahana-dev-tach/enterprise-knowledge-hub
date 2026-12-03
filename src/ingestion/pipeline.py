"""
Document ingestion pipeline, shared by the command line (main.py)
and the API.

For each file:
    Validation → Content hash (duplicate check) → Extraction →
    Normalisation → Image OCR → Structure-aware chunking →
    Nomic embeddings → Qdrant

Several files are processed at the same time by a small worker pool.
Each file is independent: a failure is recorded for that file only,
and successful files are always kept.
"""

import logging
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Callable

from config.settings import (
    DEFAULT_DOCUMENT_ACCESS_TAGS,
    INGESTION_MAX_WORKERS
)
from src.cache.redis_cache import invalidate_cache
from src.chunking.document_chunker import chunk_documents
from src.embeddings.embedding_generator import generate_embeddings
from src.image_processing.image_analyser import process_image_records
from src.ingestion.document_extractor import extract_document
from src.ingestion.document_normalizer import normalise_document
from src.ingestion.file_validator import validate_file, compute_file_hash
from src.vector_store.vector_store import (
    store_embeddings,
    get_document_id_by_source_path,
    get_stored_source_path,
    delete_document
)

logger = logging.getLogger(__name__)


# --------------------------------
# PROCESSING STATUSES
# --------------------------------

QUEUED = "queued"          # waiting for a worker
PROCESSING = "processing"  # being extracted, chunked and embedded

# Final statuses
NEW = "new"                # stored for the first time
UPDATED = "updated"        # stored and replaced an older version
UNCHANGED = "unchanged"    # same file with the same content is already stored
DUPLICATE = "duplicate"    # same content is already stored under another file
SKIPPED = "skipped"        # rejected by validation (unsupported, empty, ...)
FAILED = "failed"          # an error occurred while processing

FINAL_STATUSES = (NEW, UPDATED, UNCHANGED, DUPLICATE, SKIPPED, FAILED)

# Called with a result dictionary whenever a file's status changes.
StatusCallback = Callable[[dict], None]


def make_result(
    file_path: str,
    status: str,
    document_id: str | None = None,
    chunk_count: int = 0,
    reason: str | None = None
) -> dict:
    """Create the status/result record reported for one file."""

    return {
        "file_path": file_path,
        "status": status,
        "document_id": document_id,
        "chunk_count": chunk_count,
        "reason": reason
    }


# --------------------------------
# SINGLE DOCUMENT
# --------------------------------

def process_document(
    file_path: str,
    access_tags: list[str] = DEFAULT_DOCUMENT_ACCESS_TAGS
) -> list[dict]:
    """
    Validate, extract, normalise and OCR one document.
    Returns its normalised records.
    """

    validate_file(file_path)

    extracted_content = extract_document(file_path)

    normalised_records = normalise_document(
        file_path,
        extracted_content,
        access_tags=access_tags
    )

    normalised_records = process_image_records(normalised_records)

    warn_about_missing_images(normalised_records)

    return normalised_records


def warn_about_missing_images(normalised_records: list[dict]):
    """Log a warning for any extracted image whose file is missing."""

    for record in normalised_records:

        if record["content_type"] != "image":
            continue

        image_path = record["metadata"].get("image_path")

        if not image_path or not Path(image_path).exists():
            logger.warning("Image file not found: %s", image_path)


def check_already_stored(file_path: str, document_id: str) -> dict | None:
    """
    Return an UNCHANGED or DUPLICATE result if this exact content is
    already stored, otherwise None. This runs before any extraction,
    so unchanged files never repeat OCR or embedding work.
    """

    stored_source_path = get_stored_source_path(document_id)

    if stored_source_path is None:
        return None

    if stored_source_path == str(Path(file_path).resolve()):
        return make_result(file_path, UNCHANGED, document_id)

    return make_result(
        file_path, DUPLICATE, document_id,
        reason=f"Same content as {Path(stored_source_path).name}"
    )


def ingest_file(
    file_path: str,
    access_tags: list[str] = DEFAULT_DOCUMENT_ACCESS_TAGS,
    replaces_document_id: str | None = None,
    on_status: StatusCallback | None = None
) -> dict:
    """
    Ingest one file and return its result. Never raises: problems are
    reported through the result's status and reason.

    replaces_document_id: the document this file is a new version of.
        When not given, an earlier version stored from the same file
        path is replaced (command-line behaviour).
    """

    notify = on_status or (lambda result: None)

    # Step 1: Reject missing, empty, oversized or unsupported files.
    try:
        validate_file(file_path)
    except (FileNotFoundError, ValueError) as error:
        result = make_result(file_path, SKIPPED, reason=str(error))
        notify(result)
        return result

    notify(make_result(file_path, PROCESSING))

    document_id = None

    try:
        # Step 2: Skip content that is already stored (cheap hash check).
        document_id = compute_file_hash(file_path)

        stored_result = check_already_stored(file_path, document_id)

        if stored_result is not None:
            notify(stored_result)
            return stored_result

        old_document_id = (
            replaces_document_id
            or get_document_id_by_source_path(str(Path(file_path).resolve()))
        )

        # Step 3: Extract, normalise, OCR and chunk.
        normalised_records = process_document(file_path, access_tags)

        chunks = chunk_documents(normalised_records)

        if not chunks:
            raise ValueError("No content could be chunked.")

        # Step 4: Embed and store.
        store_embeddings(generate_embeddings(chunks))

        # Step 5: Remove the previous version only after the new one
        # has been stored, so a failure never loses the old data.
        status = NEW

        if old_document_id and old_document_id != document_id:
            delete_document(old_document_id)
            status = UPDATED

        result = make_result(file_path, status, document_id, len(chunks))

    except Exception as error:
        logger.debug("Ingestion failed for %s", file_path, exc_info=True)
        result = make_result(
            file_path, FAILED, document_id,
            reason=f"{type(error).__name__}: {error}"
        )

    notify(result)
    return result


# --------------------------------
# MULTIPLE DOCUMENTS
# --------------------------------

def ingest_files(
    file_paths: list[str],
    access_tags: list[str] = DEFAULT_DOCUMENT_ACCESS_TAGS,
    max_workers: int = INGESTION_MAX_WORKERS,
    on_status: StatusCallback | None = None
) -> list[dict]:
    """
    Ingest several files concurrently with a bounded worker pool.

    Returns one result per input file, in the same order. Files with
    identical content in the same batch are processed only once.
    The search cache is cleared once at the end if anything changed.
    """

    notify = on_status or (lambda result: None)

    results: dict[int, dict] = {}
    to_process: list[int] = []
    first_file_for_hash: dict[str, str] = {}

    for index, file_path in enumerate(file_paths):

        notify(make_result(file_path, QUEUED))

        # Detect identical files within this batch before any work.
        try:
            validate_file(file_path)
            content_hash = compute_file_hash(file_path)
        except (OSError, ValueError):
            # ingest_file reports the validation problem.
            to_process.append(index)
            continue

        if content_hash in first_file_for_hash:
            original = Path(first_file_for_hash[content_hash]).name
            results[index] = make_result(
                file_path, DUPLICATE, content_hash,
                reason=f"Same content as {original} in this upload"
            )
            notify(results[index])
            continue

        first_file_for_hash[content_hash] = file_path
        to_process.append(index)

    with ThreadPoolExecutor(max_workers=max(1, max_workers)) as executor:

        futures = {
            index: executor.submit(
                ingest_file,
                file_paths[index],
                access_tags,
                on_status=notify
            )
            for index in to_process
        }

        for index, future in futures.items():
            results[index] = future.result()

    ordered_results = [results[index] for index in range(len(file_paths))]

    # Old cached search results are out of date when anything changed.
    if any(result["status"] in (NEW, UPDATED) for result in ordered_results):
        invalidate_cache()

    return ordered_results


def summarise_results(results: list[dict]) -> dict[str, list[dict]]:
    """Group results by final status."""

    summary = {status: [] for status in FINAL_STATUSES}

    for result in results:
        summary[result["status"]].append(result)

    return summary
