
from rank_bm25 import BM25Okapi

from qdrant_client.models import (
    Filter,
    FieldCondition,
    MatchAny,
    MatchValue,
    MatchText
)

from src.embeddings.embedding_generator import (
    encode_texts,
    QUERY_PREFIX
)

from src.vector_store.vector_store import (
    extract_identifiers,
    qdrant_connection,
    collection_exists
)

from src.cache.redis_cache import (
    generate_cache_key,
    get_cache,
    set_cache
)

from config.settings import (
    QDRANT_COLLECTION_NAME,
    DEFAULT_TOP_K,
    VALID_ACCESS_TAGS,
    KEYWORD_CANDIDATE_LIMIT,
    RRF_K,
    PHRASE_MATCH_BOOST
)


# --------------------------------
# SHARED RETRIEVAL HELPERS
# --------------------------------

def has_valid_query(query: str, top_k: int) -> bool:
    """
    Return False when the query is empty.
    Raise ValueError when top_k is below 1.
    """

    if not query or not query.strip():
        return False

    if top_k < 1:
        raise ValueError("top_k must be at least 1.")

    return True


def has_valid_permissions(user_permissions: list[str]) -> bool:
    """
    Return False when the user has no permissions (fail closed).
    Raise ValueError when a permission is not a recognised access tag.
    """

    if not user_permissions:
        return False

    if not set(user_permissions).issubset(VALID_ACCESS_TAGS):
        raise ValueError("Invalid user permissions.")

    return True


def build_access_filter(
    user_permissions: list[str],
    extra_conditions: list[FieldCondition] | None = None
) -> Filter:
    """
    Build a Qdrant filter that only returns chunks the user may access.

    A chunk must carry at least one of the user's tags and none of the
    tags the user is not allowed to see. Any `extra_conditions` are
    added as additional "must" conditions.
    """

    disallowed_tags = VALID_ACCESS_TAGS - set(user_permissions)

    return Filter(
        must=[
            FieldCondition(
                key="access_tags",
                match=MatchAny(any=user_permissions)
            ),
            *(extra_conditions or [])
        ],
        must_not=[
            FieldCondition(
                key="access_tags",
                match=MatchValue(value=tag)
            )
            for tag in disallowed_tags
        ]
    )


def searches_nothing(document_ids: list[str] | None) -> bool:
    """
    True for an empty document list: the search scope contains no
    documents, so nothing may be returned. (None means "no document
    filter", used by the command line and the evaluation.)
    """

    return document_ids is not None and len(document_ids) == 0


def document_conditions(document_ids: list[str] | None) -> list[FieldCondition]:
    """
    Return a condition limiting a search to specific documents,
    or no condition when `document_ids` is None.
    Callers must check searches_nothing() first.
    """

    if not document_ids:
        return []

    return [
        FieldCondition(
            key="document_id",
            match=MatchAny(any=list(document_ids))
        )
    ]


def search_collection_exists() -> bool:
    """Return False before any document has been stored."""

    with qdrant_connection() as client:
        return collection_exists(client)


def payload_to_chunk(payload: dict | None, score: float | None = None) -> dict:
    """Convert a stored Qdrant payload back into a chunk dictionary."""

    payload = payload or {}

    return {
        "score": score,
        "chunk_id": payload.get("chunk_id"),
        "document_id": payload.get("document_id"),
        "source": payload.get("source"),
        "source_path": payload.get("source_path"),
        "file_type": payload.get("file_type"),
        "content_type": payload.get("content_type"),
        "text": payload.get("text"),
        "access_tags": payload.get("access_tags", []),
        "metadata": payload.get("metadata", {})
    }


def add_rrf_scores(
    ranked_results: list[dict],
    hybrid_scores: dict,
    chunk_lookup: dict,
    rrf_k: int,
    keep_existing_chunk: bool
):
    """
    Add Reciprocal Rank Fusion scores for one ranked result list.

    keep_existing_chunk=True keeps the chunk already stored for an ID;
    False replaces it with the chunk from this result list.
    """

    for rank, chunk in enumerate(ranked_results, start=1):

        chunk_id = chunk.get("chunk_id")

        if not chunk_id:
            continue

        if keep_existing_chunk:
            chunk_lookup.setdefault(chunk_id, chunk)
        else:
            chunk_lookup[chunk_id] = chunk

        hybrid_scores[chunk_id] = (
            hybrid_scores.get(chunk_id, 0)
            + 1 / (rrf_k + rank)
        )


# --------------------------------
# SEARCH FUNCTIONS
# --------------------------------

def keyword_search(
    query: str,
    user_permissions: list[str],
    top_k: int = DEFAULT_TOP_K,
    document_ids: list[str] | None = None
) -> list[dict]:
    """
    Retrieve document chunks using exact identifier matching
    or BM25 keyword ranking.

    If `document_ids` is given, only those documents are searched
    (still limited by the user's permissions).
    """

    if not has_valid_query(query, top_k) or not has_valid_permissions(user_permissions):
        return []

    if searches_nothing(document_ids) or not search_collection_exists():
        return []

    # Extract identifiers from the query.
    query_identifiers = extract_identifiers(query)

    # Exact identifier matching.
    if query_identifiers:
        search_condition = FieldCondition(
            key="identifiers",
            match=MatchAny(any=query_identifiers)
        )

    else:
        # Retrieve candidate chunks using full-text search.
        search_condition = FieldCondition(
            key="text",
            match=MatchText(text=query.strip())
        )

    access_filter = build_access_filter(
        user_permissions,
        extra_conditions=[search_condition, *document_conditions(document_ids)]
    )

    with qdrant_connection() as client:
        # Retrieve candidate chunks from Qdrant.
        search_results = client.scroll(
            collection_name=QDRANT_COLLECTION_NAME,
            scroll_filter=access_filter,
            limit=KEYWORD_CANDIDATE_LIMIT,
            with_payload=True,
            with_vectors=False
        )

    retrieved_chunks = [
        payload_to_chunk(point.payload)
        for point in search_results[0]
    ]

    # Return exact identifier matches directly.
    if query_identifiers:
        return retrieved_chunks[:top_k]

    # Tokenise the query.
    query_tokens = query.lower().split()

    # Tokenise each candidate chunk.
    tokenised_documents = [
        (chunk.get("text") or "").lower().split()
        for chunk in retrieved_chunks
    ]

    if not tokenised_documents:
        return []

    # Create BM25 ranking model.
    bm25 = BM25Okapi(tokenised_documents)

    # Calculate BM25 relevance scores.
    bm25_scores = bm25.get_scores(query_tokens)

    # Attach BM25 scores to the chunks.
    for chunk, score in zip(retrieved_chunks, bm25_scores):
        chunk["bm25_score"] = float(score)

    # Sort chunks by BM25 relevance.
    retrieved_chunks.sort(
        key=lambda chunk: chunk["bm25_score"],
        reverse=True
    )

    return retrieved_chunks[:top_k]


def rank_hybrid_results(
    query: str,
    semantic_results: list[dict],
    keyword_results: list[dict],
    top_k: int = DEFAULT_TOP_K,
    rrf_k: int = RRF_K
) -> list[dict]:
    """
    Combine semantic and keyword rankings using
    Reciprocal Rank Fusion (RRF).
    """

    if not has_valid_query(query, top_k):
        return []

    # 1. Prepare query terms.
    query_lower = query.strip().lower()
    query_terms = set(query_lower.split())

    # 2. Rank keyword results by query-term relevance.
    def keyword_relevance(chunk):

        text = (chunk.get("text") or "").lower()

        matching_terms = sum(
            1 for term in query_terms
            if term in text
        )

        # Give an additional boost when the complete
        # query phrase appears in the chunk.
        phrase_match = query_lower in text

        return matching_terms + (PHRASE_MATCH_BOOST if phrase_match else 0)

    ranked_keyword_results = sorted(
        keyword_results,
        key=keyword_relevance,
        reverse=True
    )

    # 3. Store the RRF scores for each unique chunk.
    hybrid_scores = {}
    chunk_lookup = {}

    # 4. Add semantic ranking scores.
    add_rrf_scores(
        semantic_results, hybrid_scores, chunk_lookup, rrf_k,
        keep_existing_chunk=True
    )

    # 5. Add keyword ranking scores.
    add_rrf_scores(
        ranked_keyword_results, hybrid_scores, chunk_lookup, rrf_k,
        keep_existing_chunk=False
    )

    # 6. Identify exact identifier matches.
    query_identifiers = set(extract_identifiers(query))

    ranked_chunks = []

    for chunk_id, score in hybrid_scores.items():

        chunk = chunk_lookup[chunk_id].copy()

        # Extract identifiers from the retrieved chunk.
        chunk_identifiers = set(
            extract_identifiers(chunk.get("text", ""))
        )

        # Check whether the chunk contains the queried identifier.
        exact_identifier_match = bool(
            query_identifiers.intersection(chunk_identifiers)
        )

        chunk["hybrid_score"] = score
        chunk["exact_identifier_match"] = exact_identifier_match

        ranked_chunks.append(chunk)

    # 7. Prioritise exact identifier matches.
    # Within each group, use the RRF score.
    ranked_chunks.sort(
        key=lambda chunk: (
            chunk["exact_identifier_match"],
            chunk["hybrid_score"]
        ),
        reverse=True
    )

    return ranked_chunks[:top_k]


def retrieve_chunks(
    query: str,
    user_permissions: list[str],
    top_k: int = DEFAULT_TOP_K,
    document_ids: list[str] | None = None
) -> list[dict]:
    """
    Retrieve the most relevant document chunks
    based on the user's query.

    If `document_ids` is given, only those documents are searched
    (still limited by the user's permissions).
    """

    if not has_valid_query(query, top_k) or not has_valid_permissions(user_permissions):
        return []

    if searches_nothing(document_ids) or not search_collection_exists():
        return []

    # Step 1: Generate a cache key (includes the document filter).
    cache_key = generate_cache_key(
        query,
        user_permissions,
        top_k,
        document_ids=document_ids
    )

    # Step 2: Check Redis before performing retrieval.
    cached_chunks = get_cache(cache_key)

    if cached_chunks is not None:
        return cached_chunks

    # Step 3: Convert the user's question into an embedding.
    query_embedding = encode_texts([query.strip()], QUERY_PREFIX)[0]

    # Step 4: Build the Qdrant access filter.
    access_filter = build_access_filter(
        user_permissions,
        extra_conditions=document_conditions(document_ids)
    )

    # Step 5: Search for the most similar document vectors.
    with qdrant_connection() as client:
        search_results = client.query_points(
            collection_name=QDRANT_COLLECTION_NAME,
            query=query_embedding.tolist(),
            query_filter=access_filter,
            limit=top_k,
            with_payload=True
        )

    # Step 6: Extract the matching chunks and metadata.
    retrieved_chunks = [
        payload_to_chunk(result.payload, score=result.score)
        for result in search_results.points
    ]

    # Step 7: Store retrieved chunks in Redis.
    set_cache(cache_key, retrieved_chunks)

    return retrieved_chunks
