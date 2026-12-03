from pathlib import Path

import pytest

from src.ingestion.document_extractor import extract_text
from src.ingestion.document_extractor import extract_pdf


def test_extract_txt_success(tmp_path):
    # Arrange: create a temporary TXT file.
    sample_file = tmp_path / "sample.txt"
    sample_file.write_text(
        "Employee Annual Leave Policy",
        encoding="utf-8"
    )

    # Act: extract the text.
    result = extract_text(str(sample_file))

    # Assert: check the extracted text.
    assert result == "Employee Annual Leave Policy"


def test_extract_txt_file_not_found():
    # Try to extract a file that does not exist.
    with pytest.raises(FileNotFoundError):
        extract_text("data/input/missing.txt")


def test_extract_txt_wrong_extension(tmp_path):
    # Create a file with a CSV extension.
    sample_file = tmp_path / "sample.csv"
    sample_file.write_text("name,age", encoding="utf-8")

    # Check that our extractor rejects it.
    with pytest.raises(ValueError):
        extract_text(str(sample_file))


def test_extract_txt_empty_file(tmp_path):
    # Create an empty TXT file.
    sample_file = tmp_path / "empty.txt"
    sample_file.write_text("", encoding="utf-8")

    # Check that our extractor rejects it.
    with pytest.raises(ValueError):
        extract_text(str(sample_file))


def test_extract_pdf_success(tmp_path):
    import fitz

    # Arrange: create a temporary PDF with two pages.
    # Each page ends with a full sentence. (Docling joins a line without
    # closing punctuation to the next page, treating it as a continuation.)
    pdf_path = tmp_path / "sample.pdf"

    pdf = fitz.open()

    page1 = pdf.new_page()
    page1.insert_text((50, 50), "Annual leave is 25 days.")

    page2 = pdf.new_page()
    page2.insert_text((50, 50), "Sick leave needs a certificate.")

    pdf.save(pdf_path)
    pdf.close()

    # Act: extract the PDF content.
    result = extract_pdf(str(pdf_path))

    # Assert: check the extracted pages.
    assert len(result) == 2
    assert result[0]["page_number"] == 1
    assert result[0]["text"] == "Annual leave is 25 days."
    assert result[1]["page_number"] == 2
    assert result[1]["text"] == "Sick leave needs a certificate."


def test_extract_pdf_file_not_found():
    with pytest.raises(FileNotFoundError):
        extract_pdf("data/input/missing.pdf")


def test_extract_pdf_wrong_extension(tmp_path):
    sample_file = tmp_path / "sample.txt"
    sample_file.write_text("This is a text file.")

    with pytest.raises(ValueError):
        extract_pdf(str(sample_file))


def test_extract_pdf_empty_document(tmp_path):
    import fitz

    # Create a PDF with a blank page.
    pdf_path = tmp_path / "empty.pdf"

    pdf = fitz.open()
    pdf.new_page()
    pdf.save(pdf_path)
    pdf.close()

    with pytest.raises(ValueError):
        extract_pdf(str(pdf_path))
