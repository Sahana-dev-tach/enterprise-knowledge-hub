import re

from config.settings import (
    VALID_ACCESS_TAGS,
    MAX_QUERY_LENGTH,
    MIN_RELEVANCE_SCORE,
    PROMPT_INJECTION_PATTERNS
)


def validate_input(query: str) -> tuple[bool, str | None]:
    """
    Validate the user's query.
    """

    if not isinstance(query, str):
        return False, "Invalid query format."

    if not query.strip():
        return False, "Please enter a question."

    if len(query) > MAX_QUERY_LENGTH:
        return False, "Your question is too long."

    return True, None


def detect_prompt_injection(query: str) -> tuple[bool, str | None]:
    """
    Detect common prompt injection attempts.

    This is a basic heuristic check, not a complete
    prompt injection security solution.
    """

    for pattern in PROMPT_INJECTION_PATTERNS:

        if re.search(pattern, query, re.IGNORECASE):
            return False, "Potential prompt injection detected."

    return True, None


def validate_permissions(
    user_permissions: list[str]
) -> tuple[bool, str | None]:
    """
    Validate the user's permission categories.
    """

    if not isinstance(user_permissions, list):
        return False, "Invalid user permissions."

    if not user_permissions:
        return False, "No document permissions available."

    if not all(
        isinstance(tag, str) for tag in user_permissions
    ):
        return False, "Invalid permission format."

    if not set(user_permissions).issubset(VALID_ACCESS_TAGS):
        return False, "Unrecognised permission category."

    return True, None


def validate_retrieved_documents(
    retrieved_chunks: list[dict],
    user_permissions: list[str]
) -> tuple[bool, str | None]:
    """
    Verify that retrieved documents are accessible
    to the current user.
    """

    if not isinstance(retrieved_chunks, list):
        return False, "Invalid retrieved document format."

    allowed_tags = set(user_permissions)

    for chunk in retrieved_chunks:

        if not isinstance(chunk, dict):
            return False, "Invalid document record."

        document_tags = chunk.get("access_tags", [])

        if not isinstance(document_tags, list):
            return False, "Invalid document access metadata."

        # Fail closed if a document has no access tags.
        if not document_tags:
            return False, "Document access information is missing."

        # Reject documents containing unrecognised access tags.
        if not set(document_tags).issubset(VALID_ACCESS_TAGS):
            return False, "Document contains invalid access tags."

        # Reject documents the user is not authorised to access.
        if not set(document_tags).issubset(allowed_tags):
            return False, "Unauthorised document access detected."

    return True, None

def validate_relevance(
    retrieved_chunks: list[dict]
) -> tuple[bool, str | None]:

    if not isinstance(retrieved_chunks, list):
        return False, "Invalid retrieved document format."

    # No retrieved chunks means there is no evidence to answer.
    if not retrieved_chunks:
        return False, "No relevant documents were found."

    # Check whether at least one chunk is relevant.
    for chunk in retrieved_chunks:

        if not isinstance(chunk, dict):
            continue

        # Exact identifier matches are relevant even when they have
        # a low semantic score, or no score at all (keyword-only results).
        if chunk.get("exact_identifier_match") is True:
            return True, None

        # Get the semantic similarity score.
        semantic_score = chunk.get("score")

        if not isinstance(semantic_score, (int, float)):
            continue

        if semantic_score >= MIN_RELEVANCE_SCORE:
            return True, None

    return False, "No sufficiently relevant documents were found."


def run_checks(checks: list) -> dict | None:
    """
    Run guardrail checks in order and stop at the first failure.

    Each check is a function that returns (passed, reason).
    Returns the failure result, or None if every check passed.
    """

    for check in checks:

        passed, reason = check()

        if not passed:
            return {"passed": False, "reason": reason}

    return None


def run_guardrails(
    query: str,
    user_permissions: list[str],
    stage: str = "pre_retrieval",
    retrieved_chunks: list[dict] | None = None,
    generated_answer: str | None = None
) -> dict:
    """
    Central function to coordinate guardrail checks.
    """

    # 1-3. Validate the user input, detect prompt injection
    # and validate user permissions.
    failure = run_checks([
        lambda: validate_input(query),
        lambda: detect_prompt_injection(query),
        lambda: validate_permissions(user_permissions),
    ])

    if failure:
        return failure

    # 4. Post-retrieval document access and relevance validation.
    if stage == "post_retrieval":

        chunks = retrieved_chunks or []

        failure = run_checks([
            lambda: validate_retrieved_documents(chunks, user_permissions),
            lambda: validate_relevance(chunks),
        ])

        if failure:
            return failure

    elif stage != "pre_retrieval":
        return {
            "passed": False,
            "reason": "Invalid guardrail stage."
        }

    return {
        "passed": True,
        "reason": None
    }

