import atexit
import logging
import re
import threading
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid5, NAMESPACE_URL

from qdrant_client import QdrantClient
from qdrant_client.models import (
    Distance,
    VectorParams,
    PointStruct,
    Filter,
    FieldCondition,
    MatchValue,
    PayloadSchemaType,
    TextIndexParams,
    TokenizerType
)

from config.settings import (
    QDRANT_COLLECTION_NAME,
    QDRANT_STORAGE_PATH,
    QDRANT_URL,
    QDRANT_API_KEY
)

logger = logging.getLogger(__name__)


# --------------------------------
# SHARED QDRANT CLIENT
# --------------------------------

# One client is reused for the whole process. Opening a client is
# expensive, especially in local mode where it loads the collection
# from disk. `_client_location` records where the client points.
_client = None
_client_location = None
_client_lock = threading.Lock()


def get_qdrant_client() -> QdrantClient:
    """
    Return the shared Qdrant client, creating it on first use.

    Connects to the Qdrant server when QDRANT_URL is set, otherwise
    uses the local file storage at QDRANT_STORAGE_PATH.
    """

    global _client, _client_location

    location = QDRANT_URL or QDRANT_STORAGE_PATH

    with _client_lock:

        # Re-create the client if the configured location has changed.
        if _client is not None and _client_location != location:
            close_qdrant_client()

        if _client is None:

            if QDRANT_URL:
                _client = QdrantClient(url=QDRANT_URL, api_key=QDRANT_API_KEY)
            else:
                _client = QdrantClient(path=QDRANT_STORAGE_PATH)

            _client_location = location

        return _client


def close_qdrant_client():
    """Close the shared Qdrant client (called automatically on exit)."""

    global _client, _client_location

    if _client is not None:
        _client.close()

    _client = None
    _client_location = None


atexit.register(close_qdrant_client)


def is_local_mode() -> bool:
    """True when Qdrant runs from local files instead of a server."""

    return not QDRANT_URL


# The local (file) Qdrant client is not safe to use from several
# threads at once, so local operations take turns. The server
# client handles concurrent requests itself.
_local_lock = threading.RLock()

# Prevents two workers creating the collection at the same time.
_collection_lock = threading.Lock()


@contextmanager
def qdrant_connection():
    """
    Provide the shared Qdrant client.

    Usage:
        with qdrant_connection() as client:
            client.scroll(...)
    """

    if is_local_mode():
        with _local_lock:
            yield get_qdrant_client()
    else:
        yield get_qdrant_client()


def collection_exists(client: QdrantClient) -> bool:
    """Check whether the project's Qdrant collection exists."""

    return client.collection_exists(QDRANT_COLLECTION_NAME)


def field_equals_filter(key: str, value) -> Filter:
    """Build a Qdrant filter that matches points where `key` equals `value`."""

    return Filter(
        must=[
            FieldCondition(
                key=key,
                match=MatchValue(value=value)
            )
        ]
    )


def find_first_point(key: str, value, payload_fields: list[str] | None = None):
    """
    Return the first stored point whose payload field `key`
    equals `value`, or None if there is no match.
    Only `payload_fields` (default: document_id) are loaded.
    """

    with qdrant_connection() as client:

        if not collection_exists(client):
            return None

        existing_points, _ = client.scroll(
            collection_name=QDRANT_COLLECTION_NAME,
            scroll_filter=field_equals_filter(key, value),
            limit=1,
            with_payload=payload_fields or ["document_id"],
            with_vectors=False
        )

        return existing_points[0] if existing_points else None


# Payload fields indexed on the Qdrant server for fast filtering.
# (Indexes have no effect in local mode, so they are skipped there.)
KEYWORD_INDEX_FIELDS = ["document_id", "source_path", "access_tags", "identifiers"]


def ensure_collection(client: QdrantClient, embedding_dimension: int):
    """
    Create the collection and its payload indexes if they do not exist.
    """

    with _collection_lock:

        if collection_exists(client):
            return

        client.create_collection(
            collection_name=QDRANT_COLLECTION_NAME,
            vectors_config=VectorParams(
                size=embedding_dimension,
                distance=Distance.COSINE
            )
        )

        if is_local_mode():
            return

        # Full-text index used by keyword search.
        client.create_payload_index(
            collection_name=QDRANT_COLLECTION_NAME,
            field_name="text",
            field_schema=TextIndexParams(
                type="text",
                tokenizer=TokenizerType.WORD,
                lowercase=True
            ),
            wait=True
        )

        # Keyword indexes for access control, document lookups
        # and exact identifier matching.
        for field_name in KEYWORD_INDEX_FIELDS:
            client.create_payload_index(
                collection_name=QDRANT_COLLECTION_NAME,
                field_name=field_name,
                field_schema=PayloadSchemaType.KEYWORD,
                wait=True
            )


def chunk_to_payload(chunk: dict) -> dict:
    """Convert a chunk into the payload stored alongside its vector."""

    return {
        "chunk_id": chunk["chunk_id"],
        "document_id": chunk["document_id"],
        "source": chunk["source"],
        "source_path": chunk["source_path"],
        "file_type": chunk["file_type"],
        "content_type": chunk["content_type"],
        "text": chunk["text"],
        "identifiers": extract_identifiers(chunk["text"]),
        "access_tags": chunk["access_tags"],
        "metadata": chunk.get("metadata", {})
    }


# --------------------------------
# COLLECTION AND DOCUMENT OPERATIONS
# --------------------------------

def reset_qdrant_collection():
    """
    Delete the existing Qdrant collection.
    """

    with qdrant_connection() as client:

        if collection_exists(client):

            client.delete_collection(
                collection_name=QDRANT_COLLECTION_NAME
            )

            logger.info("Existing Qdrant collection deleted.")

        else:
            logger.info("Qdrant collection does not exist.")


def extract_identifiers(text: str) -> list[str]:
    """
    Extract generic alphanumeric identifiers from document text.

    Examples:
        EMP1478
        ERR-1045
        POL_001
        HTTP500
        CASE-1001
    """

    if not text:
        return []

    pattern = (
        r"\b"
        r"(?=[A-Za-z0-9_-]*\d)"
        r"[A-Za-z][A-Za-z0-9]*(?:[-_][A-Za-z0-9]+)*"
        r"\b"
    )

    identifiers = re.findall(pattern, text)

    return list({
        identifier.upper()
        for identifier in identifiers
    })


def document_exists(document_id: str) -> bool:
    """
    Check whether a document with the given ID
    already exists in Qdrant.
    """

    if not document_id:
        raise ValueError("document_id cannot be empty.")

    # Search for at least one chunk belonging to this document.
    return find_first_point("document_id", document_id) is not None


def get_document_id_by_source_path(source_path: str) -> str | None:
    """
    Find the existing document_id associated with a file path.

    Returns:
        Existing document_id if found, otherwise None.
    """

    if not source_path:
        raise ValueError("source_path cannot be empty.")

    point = find_first_point("source_path", source_path)

    if point is None:
        return None

    return point.payload.get("document_id")


def get_stored_source_path(document_id: str) -> str | None:
    """
    Return the source_path stored for a document, or None if the
    document is not stored. Used to tell an unchanged re-upload of
    the same file apart from a duplicate under a different name.
    """

    point = find_first_point(
        "document_id", document_id, payload_fields=["source_path"]
    )

    if point is None:
        return None

    return point.payload.get("source_path")


def count_chunks_by_document() -> dict[str, dict]:
    """
    Return {document_id: {"chunks": count, "source": file name}} for
    every document stored in the collection (reads payloads only).
    """

    documents: dict[str, dict] = {}

    with qdrant_connection() as client:

        if not collection_exists(client):
            return documents

        offset = None

        while True:
            points, offset = client.scroll(
                collection_name=QDRANT_COLLECTION_NAME,
                limit=500,
                offset=offset,
                with_payload=["document_id", "source"],
                with_vectors=False
            )

            for point in points:
                payload = point.payload or {}
                entry = documents.setdefault(
                    payload.get("document_id"), {"chunks": 0, "source": payload.get("source")}
                )
                entry["chunks"] += 1

            if offset is None:
                return documents


def delete_document(document_id: str):
    """
    Delete all chunks belonging to a document from Qdrant.
    """

    if not document_id:
        raise ValueError("document_id cannot be empty.")

    with qdrant_connection() as client:

        if not collection_exists(client):
            return None

        return client.delete(
            collection_name=QDRANT_COLLECTION_NAME,
            points_selector=field_equals_filter("document_id", document_id),
            wait=True
        )


def store_embeddings(embedded_chunks: list[dict]) -> int:
    """
    Store document embeddings and their metadata in Qdrant.
    """

    if not embedded_chunks:
        return 0

    # Create the local storage directory if it does not exist.
    if is_local_mode():
        Path(QDRANT_STORAGE_PATH).mkdir(parents=True, exist_ok=True)

    with qdrant_connection() as client:

        # Get embedding dimension from the first chunk.
        embedding_dimension = len(
            embedded_chunks[0]["embedding"]
        )

        # Create the collection and indexes if they do not exist yet.
        ensure_collection(client, embedding_dimension)

        # Convert chunks into Qdrant points.
        points = []

        for chunk in embedded_chunks:

            if len(chunk["embedding"]) != embedding_dimension:
                raise ValueError(
                    f"Embedding dimension mismatch for chunk "
                    f"{chunk['chunk_id']}"
                )

            points.append(
                PointStruct(
                    # Generate a stable UUID for each chunk.
                    id=str(uuid5(NAMESPACE_URL, chunk["chunk_id"])),
                    vector=chunk["embedding"],
                    # Store document information as searchable payload.
                    payload=chunk_to_payload(chunk)
                )
            )

        # Insert or update the points in Qdrant.
        client.upsert(
            collection_name=QDRANT_COLLECTION_NAME,
            points=points
        )

        # Return the total number of stored points.
        return client.count(
            collection_name=QDRANT_COLLECTION_NAME,
            exact=True
        ).count
