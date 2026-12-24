"""
Question answering pipeline, shared by the command line (main.py)
and the API.

    Input guardrails → Hybrid retrieval (keyword + semantic, RRF) →
    Access & relevance guardrails → Answer generation
"""

from typing import Callable

from config.settings import DEFAULT_TOP_K
from src.answer_generation.answer_generator import generate_answer
from src.guardrails.guardrail import run_guardrails
from src.retrieval.retriever import (
    retrieve_chunks,
    keyword_search,
    rank_hybrid_results
)


def retrieve_relevant_chunks(
    query: str,
    user_permissions: list[str],
    document_ids: list[str] | None = None,
    top_k: int = DEFAULT_TOP_K
) -> list[dict]:
    """
    Combine keyword search and semantic search
    using Reciprocal Rank Fusion (hybrid search).

    If `document_ids` is given, only those documents are searched.
    """

    keyword_results = keyword_search(
        query=query,
        user_permissions=user_permissions,
        top_k=top_k,
        document_ids=document_ids
    )

    semantic_results = retrieve_chunks(
        query=query,
        user_permissions=user_permissions,
        top_k=top_k,
        document_ids=document_ids
    )

    return rank_hybrid_results(
        query=query,
        semantic_results=semantic_results,
        keyword_results=keyword_results,
        top_k=top_k
    )


def prepare_answer(
    query: str,
    user_permissions: list[str],
    document_ids: list[str] | None = None,
    display_name_for: Callable[[dict], str | None] | None = None
) -> dict:
    """
    Everything before the language model: guardrails and hybrid search.
    Shared by answer_question and the streaming chat endpoint.

    display_name_for: optional function returning the document name to
        show the language model for a chunk (e.g. the original upload
        name instead of the stored file name). None keeps the chunk's name.

    Returns:
        {"blocked": bool, "reason": str | None, "chunks": [...]}
    """

    # Check the question before searching.
    pre_check = run_guardrails(
        query=query,
        user_permissions=user_permissions,
        stage="pre_retrieval"
    )

    if not pre_check["passed"]:
        return {"blocked": True, "reason": pre_check["reason"], "chunks": []}

    chunks = retrieve_relevant_chunks(query, user_permissions, document_ids)

    # Check access and relevance of the retrieved chunks.
    post_check = run_guardrails(
        query=query,
        user_permissions=user_permissions,
        stage="post_retrieval",
        retrieved_chunks=chunks
    )

    if not post_check["passed"]:
        return {"blocked": True, "reason": post_check["reason"], "chunks": []}

    if display_name_for is not None:
        chunks = [
            {**chunk, "source": display_name_for(chunk) or chunk.get("source")}
            for chunk in chunks
        ]

    return {"blocked": False, "reason": None, "chunks": chunks}


def answer_question(
    query: str,
    user_permissions: list[str],
    document_ids: list[str] | None = None,
    display_name_for: Callable[[dict], str | None] | None = None
) -> dict:
    """
    Answer a question from the documents the user may access.
    (See prepare_answer for display_name_for.)

    Returns:
        {"blocked": bool, "reason": str | None,
         "answer": str | None, "chunks": [...]}
    """

    prepared = prepare_answer(query, user_permissions, document_ids, display_name_for)

    if prepared["blocked"]:
        return {**prepared, "answer": None}

    result = generate_answer(query=query, retrieved_chunks=prepared["chunks"])

    return {**prepared, "answer": result["answer"]}
