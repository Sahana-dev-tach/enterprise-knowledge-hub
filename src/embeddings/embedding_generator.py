import logging
import threading

from sentence_transformers import SentenceTransformer
from config.settings import (
    EMBEDDING_MODEL_NAME,
    EMBEDDING_MODEL_REVISION,
    EMBEDDING_BATCH_SIZE,
    EMBEDDING_DOCUMENT_PREFIX,
    EMBEDDING_QUERY_PREFIX
)
from src.model_loading import MODEL_LOAD_LOCK

logger = logging.getLogger(__name__)

# Load the model only once.
_model = None

# One model instance is shared by all ingestion workers and searches.
# Encoding is CPU/GPU bound, so running calls one at a time is as fast
# as running them in parallel and keeps memory use predictable.
_model_lock = threading.RLock()

# Task prefixes required by the nomic embedding model
# (configured in config/settings.py).
DOCUMENT_PREFIX = EMBEDDING_DOCUMENT_PREFIX
QUERY_PREFIX = EMBEDDING_QUERY_PREFIX


def load_embedding_model():
    """Load the embedding model on first use and reuse it afterwards."""

    global _model

    # MODEL_LOAD_LOCK: never load at the same time as another model.
    with _model_lock, MODEL_LOAD_LOCK:

        if _model is None:

            # Loading can take a while, so tell the user what is happening.
            logger.info("Loading embedding model %s...", EMBEDDING_MODEL_NAME)

            _model = SentenceTransformer(
                EMBEDDING_MODEL_NAME,
                revision=EMBEDDING_MODEL_REVISION,
                trust_remote_code=True
            )

        return _model


def encode_texts(texts: list[str], prefix: str, **encode_options):
    """
    Convert texts into normalised embeddings.

    Used for both documents (DOCUMENT_PREFIX) and queries
    (QUERY_PREFIX) so they are always encoded the same way.
    Extra options (e.g. batch_size) are passed to model.encode.
    """

    model = load_embedding_model()

    prefixed_texts = [f"{prefix}: {text}" for text in texts]

    with _model_lock:
        return model.encode(
            prefixed_texts,
            convert_to_numpy=True,
            normalize_embeddings=True,
            **encode_options
        )


def generate_embeddings(chunks: list[dict]) -> list[dict]:
    """
    Generate embeddings for document chunks
    and attach them to the corresponding chunk records.
    """

    if not chunks:
        return []

    texts = [chunk["text"] for chunk in chunks]

    embeddings = encode_texts(
        texts,
        DOCUMENT_PREFIX,
        batch_size=EMBEDDING_BATCH_SIZE,
        show_progress_bar=True
    )

    # Attach each embedding to its original chunk.
    embedded_chunks = []

    for chunk, embedding in zip(chunks, embeddings):

        embedded_chunk = chunk.copy()

        embedded_chunk["embedding"] = embedding.tolist()

        embedded_chunks.append(embedded_chunk)

    return embedded_chunks
