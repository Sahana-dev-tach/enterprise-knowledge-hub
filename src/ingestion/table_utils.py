def rows_to_text(rows: list[list[str]]) -> str:
    """
    Convert table rows into plain text.

    Each row becomes one line and cells are separated by " | ".
    Used by the PDF extractor and by the normaliser for
    DOCX, XLSX and CSV tables.
    """

    return "\n".join(
        " | ".join(row) for row in rows
    )
