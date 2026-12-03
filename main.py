"""
Command-line version of the Enterprise RAG system.

Ingests the documents listed in INGESTION_FILE_PATHS, then answers one
question. The web application (api/) uses the same pipelines.
"""

import logging
from pathlib import Path

from config.settings import (
    INGESTION_FILE_PATHS,
    DEFAULT_DOCUMENT_ACCESS_TAGS,
    DEFAULT_USER_PERMISSIONS,
    RESET_COLLECTION_ON_START,
    LOG_LEVEL
)
from src.answer_generation.answer_generator import check_openai_connection
from src.answer_generation.question_answering import (
    answer_question as run_question_answering,
    retrieve_relevant_chunks  # re-exported for scripts that import it from main
)
from src.cache.redis_cache import is_redis_available, invalidate_cache
from src.ingestion.pipeline import (
    ingest_files,
    summarise_results,
    process_document,  # re-exported for scripts that import it from main
    FINAL_STATUSES,
    SKIPPED,
    DUPLICATE,
    FAILED
)
from src.vector_store.vector_store import reset_qdrant_collection

logger = logging.getLogger(__name__)


# ----------------------------------
# DOCUMENT INGESTION
# ----------------------------------

def print_status(result: dict):
    """Print one line whenever a file's processing status changes."""

    line = f"[{result['status']:<10}] {Path(result['file_path']).name}"

    if result["chunk_count"]:
        line += f" ({result['chunk_count']} chunks)"

    if result["reason"]:
        line += f" - {result['reason']}"

    print(line)


def print_ingestion_summary(summary: dict[str, list[dict]]):
    """Print how many files ended in each status, and why files were not stored."""

    print("\n" + "=" * 60)
    print("Ingestion summary")
    print("=" * 60)

    for status in FINAL_STATUSES:
        print(f"{status.capitalize():<10}: {len(summary[status])}")

    for status in (SKIPPED, DUPLICATE, FAILED):
        for result in summary[status]:
            print(f"- {status.capitalize()} {result['file_path']}: {result['reason']}")


def ingest_documents(
    file_paths: list[str],
    access_tags: list[str] = DEFAULT_DOCUMENT_ACCESS_TAGS
) -> dict[str, list[dict]]:
    """
    Ingest several documents concurrently, printing progress.

    Returns the results grouped by final status (see
    src/ingestion/pipeline.py for the list of statuses).
    """

    print(f"\nIngesting {len(file_paths)} document(s)...")

    results = ingest_files(file_paths, access_tags, on_status=print_status)

    summary = summarise_results(results)

    print_ingestion_summary(summary)

    return summary


# ----------------------------------
# QUESTION ANSWERING
# ----------------------------------

def print_sources(chunks: list[dict]):
    """Print each distinct source document with its page or section."""

    printed = set()

    for chunk in chunks:

        metadata = chunk.get("metadata", {})
        location = metadata.get("page_number") or metadata.get("section_path")

        line = chunk.get("source") or "Unknown"

        if location:
            line += f" (page/section: {location})"

        if line not in printed:
            printed.add(line)
            print("-", line)


def answer_question(
    query: str,
    user_permissions: list[str],
    document_ids: list[str] | None = None
):
    """
    Answer a question and print the answer with its sources.
    If `document_ids` is given, only those documents are searched.
    """

    print("\nSearching documents and generating answer...")

    result = run_question_answering(query, user_permissions, document_ids)

    if result["blocked"]:
        print("\nRequest blocked by guardrails:")
        print(result["reason"])
        return

    print("\nFinal Answer:")
    print("==============================")
    print(result["answer"])

    print("\nSources:")
    print("==============================")
    print_sources(result["chunks"])


# ----------------------------------
# APPLICATION ENTRY POINT
# ----------------------------------

def configure_logging():
    """Show log messages from the RAG modules on the console."""

    logging.basicConfig(
        level=LOG_LEVEL,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )


def main():

    configure_logging()

    print("\nChecking OpenAI connection...")
    print(check_openai_connection())

    if RESET_COLLECTION_ON_START:
        print("\nResetting Qdrant collection...")
        reset_qdrant_collection()
        invalidate_cache()

    # Documents to ingest are configured in config/settings.py.
    ingest_documents(INGESTION_FILE_PATHS)

    if is_redis_available():
        print("\nRedis cache: available")
    else:
        print("\nRedis cache: unavailable (searches will run without caching)")

    query = input("\nEnter your question: ").strip()

    if not query:
        print("Please enter a valid question.")
        return

    answer_question(query, DEFAULT_USER_PERMISSIONS)


if __name__ == "__main__":
    main()
