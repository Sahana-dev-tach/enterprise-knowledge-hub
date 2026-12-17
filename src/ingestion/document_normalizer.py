from pathlib import Path

from config.settings import VALID_ACCESS_TAGS
from src.ingestion.file_validator import ensure_file_exists, compute_file_hash
from src.ingestion.table_utils import rows_to_text


def build_source_metadata(
    path: Path,
    access_tags: list[str],
    section_path: str = None,
    page_number: int = None
) -> dict:
    """Build consistent source metadata for every document."""

    return {
        "file_name": path.name,
        "section_path": section_path,
        "page_number": page_number,
        "access_tags": access_tags
    }


def clean_access_tags(access_tags: list[str]) -> list[str]:
    """
    Lower-case, de-duplicate and validate document access tags.
    """

    access_tags = list(set(tag.lower().strip() for tag in access_tags))

    if not access_tags:
        raise ValueError("Every document must have at least one access tag.")

    invalid_tags = set(access_tags) - VALID_ACCESS_TAGS

    if invalid_tags:
        raise ValueError(f"Invalid access tags: {invalid_tags}")

    return access_tags


def normalise_document(file_path: str, extracted_content, access_tags: list[str]) -> list[dict]:
    """
    Convert extracted TXT, PDF, DOCX, XLSX and CSV content
    into a common structure.
    """
    path = ensure_file_exists(file_path)

    # Identify the document type.
    file_type = path.suffix.lower().strip(".")

    # Generate a stable ID using the document's content.
    # Each normalised record will use the same document ID.
    document_id = compute_file_hash(path)

    # Validate document access tags.
    access_tags = clean_access_tags(access_tags)

    source_path = str(path.resolve())

    def build_record(content_type: str, text: str, metadata: dict) -> dict:
        """Create one normalised record for this document."""

        return {
            "document_id": document_id,
            "source": path.name,
            "source_path": source_path,
            "file_type": file_type,
            "content_type": content_type,
            "text": text,
            "access_tags": access_tags,
            "metadata": metadata
        }

    def source_metadata(**kwargs) -> dict:
        """Shortcut for build_source_metadata with this document's path and tags."""

        return build_source_metadata(path, access_tags, **kwargs)

    normalised_records = []

    # Case 1: TXT document
    if file_type == "txt":

        if isinstance(extracted_content, str) and extracted_content.strip():

            normalised_records.append(
                build_record("text", extracted_content.strip(), source_metadata())
            )

    # Case 2: PDF document
    elif file_type == "pdf":

        for item in extracted_content:

            content_type = item["content_type"]

            if content_type == "image":

                normalised_records.append(build_record("image", "", {
                    **source_metadata(page_number=item["page_number"]),

                    # Preserve image-specific metadata.
                    **item.get("metadata", {})
                }))

                continue

            item_text = item["text"].strip()

            if not item_text:
                continue

            record = build_record(
                content_type,
                item_text,
                source_metadata(page_number=item["page_number"])
            )

            # Preserve the original table rows and columns.
            if content_type == "table":
                record["metadata"]["table_rows"] = item["table_rows"]

            normalised_records.append(record)

    # Case 3: DOCX document
    elif file_type == "docx":

        for item in extracted_content:

            content_type = item["content_type"]

            if content_type == "paragraph":

                paragraph_text = item["text"].strip()

                if paragraph_text:

                    # Mark headings like PDF headings, so the chunker
                    # starts a new chunk at each section.
                    if item.get("metadata", {}).get("is_heading"):
                        content_type = "heading"

                    normalised_records.append(
                        build_record(content_type, paragraph_text, source_metadata())
                    )

            # Process tables
            elif content_type == "table":

                table_text = rows_to_text(item["rows"])

                if table_text.strip():
                    normalised_records.append(
                        build_record(content_type, table_text, source_metadata())
                    )

    # Case 4: XLSX and CSV documents (each item is one table)
    elif file_type in ("xlsx", "csv"):

        for item in extracted_content:

            table_text = rows_to_text(item["rows"])

            if table_text.strip():

                sheet_name = item.get("metadata", {}).get("sheet_name", path.stem)

                normalised_records.append(
                    build_record("table", table_text, source_metadata(section_path=sheet_name))
                )

    else:
        raise ValueError(
            f"Unsupported document format: {file_type}"
        )

    if not normalised_records:
        raise ValueError("No content available for normalisation.")

    return normalised_records
