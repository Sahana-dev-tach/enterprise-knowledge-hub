from langchain_text_splitters import RecursiveCharacterTextSplitter
from config.settings import (
    CHUNK_SIZE,
    CHUNK_OVERLAP,
    CHUNK_SEPARATORS
)

# Create the recursive text splitter.
text_splitter = RecursiveCharacterTextSplitter(
    chunk_size=CHUNK_SIZE,
    chunk_overlap=CHUNK_OVERLAP,
    separators=CHUNK_SEPARATORS,
    keep_separator=True
)


def build_chunk_metadata(records: list[dict]) -> dict:
    """Create source metadata for a chunk."""

    first_metadata = records[0].get("metadata", {})

    section_paths = {
        record.get("metadata", {}).get("section_path")
        for record in records
    }

    page_numbers = {
        record.get("metadata", {}).get("page_number")
        for record in records
    }

    return {
        "file_name": first_metadata.get("file_name"),
        "section_path": (
            next(iter(section_paths))
            if len(section_paths) == 1
            else None
        ),
        "page_number": (
            next(iter(page_numbers))
            if len(page_numbers) == 1
            else None
        ),
        "access_tags": records[0]["access_tags"]
    }


def is_heading(record: dict) -> bool:
    """
    Identify whether a normalised record represents a heading.
    """

    metadata = record.get("metadata", {})

    if record.get("content_type") == "heading":
        return True

    if metadata.get("is_heading") is True:
        return True

    heading_style = metadata.get("heading_style", "")

    return heading_style.startswith("Heading")


def split_if_needed(text: str) -> list[str]:
    """
    Split text into smaller parts only when it exceeds
    the configured chunk size.
    """

    if len(text) > CHUNK_SIZE:
        return text_splitter.split_text(text)

    return [text]


def build_chunk(
    source_record: dict,
    content_type: str,
    text: str,
    metadata_records: list[dict],
    chunk_number: int
) -> dict:
    """
    Create one chunk using the document details of
    `source_record` and metadata built from `metadata_records`.
    """

    return {
        "chunk_id": f"{source_record['document_id'][:12]}_{chunk_number}",
        "document_id": source_record["document_id"],
        "source": source_record["source"],
        "source_path": source_record["source_path"],
        "file_type": source_record["file_type"],
        "content_type": content_type,
        "text": text,
        "access_tags": source_record["access_tags"],
        "metadata": build_chunk_metadata(metadata_records)
    }


def chunk_documents(normalised_records: list[dict]) -> list[dict]:
    """
    Group related paragraphs into chunks.
    Keep headings with the content that follows them.
    Keep tables and images as separate chunks.
    """

    chunks = []
    paragraph_group = []

    def add_chunks(
        source_record: dict,
        content_type: str,
        text: str,
        metadata_records: list[dict]
    ):
        """Split the text if needed and add each part as a chunk."""

        for part in split_if_needed(text):
            chunks.append(
                build_chunk(
                    source_record,
                    content_type,
                    part,
                    metadata_records,
                    chunk_number=len(chunks) + 1
                )
            )

    def flush_paragraph_group():
        """Convert the current group of paragraphs into chunks and start a new group."""

        if paragraph_group:

            chunk_text = "\n\n".join(
                record["text"].strip()
                for record in paragraph_group
                if record.get("text", "").strip()
            )

            if chunk_text:
                add_chunks(paragraph_group[0], "text", chunk_text, paragraph_group)

        paragraph_group.clear()

    for record in normalised_records:

        content_type = record.get("content_type")

        # Case 1: A heading starts a new paragraph group.
        if is_heading(record):

            flush_paragraph_group()
            paragraph_group.append(record)

        # Case 2: Tables must remain separate.
        elif content_type == "table":

            flush_paragraph_group()
            add_chunks(record, "table", record["text"], [record])

        # Case 3: Image OCR text becomes a separate image chunk.
        elif content_type == "image":

            # Finish the previous paragraph group.
            flush_paragraph_group()

            image_text = record.get("text", "").strip()

            # Skip images where OCR did not find any text.
            if not image_text:
                continue

            add_chunks(record, "image", image_text, [record])

        # Case 4: Ordinary paragraphs belong to the current group.
        else:
            paragraph_group.append(record)

    # Save the final paragraph group.
    flush_paragraph_group()

    return chunks
