from textwrap import dedent
from typing import Iterator

from openai import OpenAI

from config.settings import (
    OPENAI_API_KEY,
    OPENAI_MODEL_NAME,
    PROMPT_EXCLUDED_METADATA_KEYS
)


# The OpenAI client is created on first use, so the rest of the
# application (e.g. document ingestion) works without an API key.
_client = None


def get_openai_client() -> OpenAI:
    """Return the shared OpenAI client, creating it on first use."""

    global _client

    if _client is None:

        if not OPENAI_API_KEY:
            raise ValueError(
                "OPENAI_API_KEY is missing. Please check your .env file."
            )

        _client = OpenAI(api_key=OPENAI_API_KEY)

    return _client


def ask_openai(prompt: str) -> str:
    """
    Send a prompt to the configured OpenAI model
    and return the generated text.
    """

    response = get_openai_client().responses.create(
        model=OPENAI_MODEL_NAME,
        input=prompt
    )

    return response.output_text


def check_openai_connection():
    """
    Send a simple request to check OpenAI API connectivity.
    """

    return ask_openai(
        "Reply with exactly: OpenAI connection successful."
    )


def format_chunk_for_prompt(index: int, chunk: dict) -> str:
    """
    Format one retrieved chunk as a numbered block of LLM context.
    Bulky metadata (see PROMPT_EXCLUDED_METADATA_KEYS) is left out.
    """

    prompt_metadata = {
        key: value
        for key, value in chunk.get("metadata", {}).items()
        if key not in PROMPT_EXCLUDED_METADATA_KEYS
    }

    return (
        f"Document Chunk {index}:\n"
        f"Document: {chunk.get('source', 'Unknown')}\n"
        f"Content Type: {chunk.get('content_type', 'Unknown')}\n"
        f"Content:\n{chunk.get('text', '')}\n"
        f"Metadata: {prompt_metadata}\n"
    )


NO_CONTEXT_ANSWER = "I could not find relevant information in the available documents."

# Instructions for the LLM. dedent() removes the code indentation
# so it is not sent to the model.
ANSWER_INSTRUCTIONS = dedent("""
    You are an Enterprise Knowledge Assistant.

    Answer the user's question using ONLY the information
    provided in the retrieved document context.

    Instructions:
    1. Do not use outside knowledge.
    2. Do not invent facts or information.
    3. If the answer is not available in the context,
       clearly say that the information was not found
       in the available documents.
    4. Give a clear and concise answer.
    5. Mention the document name and page or section
       when that information is available.
""").strip()


def validate_question(query: str):
    if not query or not query.strip():
        raise ValueError("Question cannot be empty.")


def build_prompt(query: str, retrieved_chunks: list[dict]) -> str:
    """Build the LLM prompt from the instructions, chunks and question."""

    context = "\n".join(
        format_chunk_for_prompt(index, chunk)
        for index, chunk in enumerate(retrieved_chunks, start=1)
    )

    return (
        f"{ANSWER_INSTRUCTIONS}\n\n"
        f"Retrieved Document Context:\n{context}\n"
        f"User Question:\n{query}\n\n"
        f"Answer:"
    )


def generate_answer(
    query: str,
    retrieved_chunks: list[dict]
) -> dict:
    """
    Generate an answer using retrieved document chunks.
    """

    validate_question(query)

    if not retrieved_chunks:
        return {"answer": NO_CONTEXT_ANSWER, "sources": []}

    sources = [
        {
            "document": chunk.get("source"),
            "content_type": chunk.get("content_type"),
            "metadata": chunk.get("metadata", {})
        }
        for chunk in retrieved_chunks
    ]

    answer = ask_openai(build_prompt(query, retrieved_chunks)).strip()

    return {"answer": answer, "sources": sources}


def stream_answer(query: str, retrieved_chunks: list[dict]) -> Iterator[str]:
    """
    Same as generate_answer, but yields the answer in pieces as the
    model writes it. Closing the generator (e.g. when the user leaves)
    also closes the connection to OpenAI.
    """

    validate_question(query)

    if not retrieved_chunks:
        yield NO_CONTEXT_ANSWER
        return

    stream = get_openai_client().responses.create(
        model=OPENAI_MODEL_NAME,
        input=build_prompt(query, retrieved_chunks),
        stream=True
    )

    with stream:
        for event in stream:
            if event.type == "response.output_text.delta":
                yield event.delta
