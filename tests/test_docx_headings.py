"""Word headings must start a new chunk, like PDF headings do."""

from docx import Document

from src.chunking.document_chunker import chunk_documents
from src.ingestion.document_extractor import extract_document
from src.ingestion.document_normalizer import normalise_document


def test_word_headings_start_new_chunks(tmp_path):
    path = tmp_path / "policy.docx"

    document = Document()
    document.add_heading("Annual Leave", level=1)
    document.add_paragraph("Employees get 25 days.")
    document.add_heading("Sick Leave", level=2)
    document.add_paragraph("A certificate is needed after 7 days.")
    document.save(path)

    records = normalise_document(str(path), extract_document(str(path)), ["internal"])

    assert [record["content_type"] for record in records] == [
        "heading", "paragraph", "heading", "paragraph"
    ]
    assert [chunk["text"] for chunk in chunk_documents(records)] == [
        "Annual Leave\n\nEmployees get 25 days.",
        "Sick Leave\n\nA certificate is needed after 7 days."
    ]
