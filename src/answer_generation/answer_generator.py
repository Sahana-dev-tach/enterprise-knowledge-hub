from textwrap import dedent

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


def generate_answer(
    query: str,
    retrieved_chunks: list[dict]
) -> dict:
    """
    Generate an answer using retrieved document chunks.
    """

    # Step 1: Validate the user question.
    if not query or not query.strip():
        raise ValueError("Question cannot be empty.")

    # Step 2: Check whether any relevant chunks were retrieved.
    if not retrieved_chunks:
        return {
            "answer": "I could not find relevant information in the available documents.",
            "sources": []
        }

    # Step 3: Prepare the retrieved document context.
    context_parts = []
    sources = []

    for index, chunk in enumerate(retrieved_chunks, start=1):

        context_parts.append(format_chunk_for_prompt(index, chunk))

        # Collect source information.
        sources.append({
            "document": chunk.get("source"),
            "content_type": chunk.get("content_type"),
            "metadata": chunk.get("metadata", {})
        })

    context = "\n".join(context_parts)

    # Step 4: Create instructions for the LLM.
    # dedent() removes the code indentation so it is not sent to the model.
    instructions = dedent("""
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

    prompt = (
        f"{instructions}\n\n"
        f"Retrieved Document Context:\n{context}\n"
        f"User Question:\n{query}\n\n"
        f"Answer:"
    )

    # Step 5-6: Send the prompt to OpenAI and extract the answer.
    answer = ask_openai(prompt).strip()

    # Step 7: Return the answer and source information.
    return {
        "answer": answer,
        "sources": sources
    }
