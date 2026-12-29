"""
Cross-encoder re-ranking.

Hybrid search (keyword + semantic, combined with RRF) finds candidate
chunks using their positions in two ranked lists. A cross-encoder then
reads the question and each candidate together and scores how well the
chunk answers the question, so the best chunks reach the language model
first and weaker ones are dropped.

If the model cannot be loaded or fails, the candidates are returned in
their original (RRF) order, so a question never fails because of it.
"""

import logging
import threading

from config.settings import (
    RERANKER_MODEL_NAME,
    RERANKER_MODEL_REVISION,
    RERANKER_MAX_LENGTH,
    RERANKER_BATCH_SIZE,
    RERANK_TOP_K
)
from src.model_loading import MODEL_LOAD_LOCK

logger = logging.getLogger(__name__)

# Load the model only once.
_model = None

# One model instance is shared by all requests; scoring runs one call at
# a time, like the embedding model, to keep memory use predictable.
_model_lock = threading.RLock()


def load_reranker():
    """Load the cross-encoder on first use and reuse it afterwards."""

    global _model

    # MODEL_LOAD_LOCK: never load at the same time as another model.
    with _model_lock, MODEL_LOAD_LOCK:

        if _model is None:

            # Imported here so modules that never re-rank do not pay for it.
            from sentence_transformers import CrossEncoder

            logger.info("Loading re-ranking model %s...", RERANKER_MODEL_NAME)

            _model = CrossEncoder(
                RERANKER_MODEL_NAME,
                revision=RERANKER_MODEL_REVISION,
                max_length=RERANKER_MAX_LENGTH
            )

        return _model


def rerank_text(chunk: dict) -> str:
    """Text the cross-encoder reads for a chunk: its section heading and content."""

    section = (chunk.get("metadata") or {}).get("section_path")
    text = chunk.get("text") or ""

    return f"{section}\n{text}" if section else text


def rerank_chunks(
    query: str,
    chunks: list[dict],
    top_k: int = RERANK_TOP_K
) -> list[dict]:
    """
    Order chunks by cross-encoder relevance and keep the best top_k.

    Each returned chunk gets a "rerank_score". Its other fields,
    including the semantic "score" used by the guardrails, are unchanged.
    """

    if not chunks:
        return []

    try:
        model = load_reranker()

        with _model_lock:
            scores = model.predict(
                [(query, rerank_text(chunk)) for chunk in chunks],
                batch_size=RERANKER_BATCH_SIZE,
                show_progress_bar=False
            )

    except Exception:
        # Fall back to the hybrid (RRF) order rather than failing the question.
        logger.warning("Re-ranking failed; using the hybrid search order.", exc_info=True)
        return chunks[:top_k]

    scored = [
        {**chunk, "rerank_score": float(score)}
        for chunk, score in zip(chunks, scores)
    ]

    # sorted() is stable: equal scores keep their hybrid (RRF) order.
    scored = sorted(scored, key=lambda chunk: chunk["rerank_score"], reverse=True)

    return scored[:top_k]
