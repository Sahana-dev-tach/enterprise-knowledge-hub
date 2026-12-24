import csv
import threading
from pathlib import Path

from docx import Document
from docx.table import Table
from docx.text.paragraph import Paragraph
from docling.document_converter import DocumentConverter, PdfFormatOption
from docling.datamodel.base_models import InputFormat
from docling.datamodel.pipeline_options import (
    PdfPipelineOptions,
    RapidOcrOptions
)
from docling_core.types.doc import TextItem, TableItem, PictureItem
from openpyxl import load_workbook

from config.settings import (
    PDF_DO_OCR,
    PDF_OCR_LANGUAGES,
    PDF_DO_TABLE_STRUCTURE,
    PDF_GENERATE_PICTURE_IMAGES,
    PDF_IMAGES_SCALE,
    PROCESSED_IMAGES_DIR
)
from src.ingestion.file_validator import ensure_file_exists, compute_file_hash
from src.ingestion.table_utils import format_cell, rows_to_text
from src.model_loading import MODEL_LOAD_LOCK

# The shared Docling converter is used by one PDF at a time.
# (Docling already uses several threads inside each conversion.)
_pdf_lock = threading.Lock()
_pdf_converter = None


def validate_input_file(file_path: str, expected_extension: str) -> Path:
    """
    Validate that the given path exists, is a file
    and has the expected file extension.
    """

    path = ensure_file_exists(file_path)

    if path.suffix.lower() != expected_extension:
        raise ValueError(
            f"Only {expected_extension.upper()} files are supported."
        )

    return path

def extract_csv(file_path: str) -> list[dict]:
    """
    Extract rows and columns from a CSV file.
    The extracted content is returned as a table record.
    """

    path = validate_input_file(file_path, ".csv")

    extracted_content = []

    with path.open(
        mode="r",
        encoding="utf-8-sig",
        newline=""
    ) as file:

        reader = csv.reader(file)

        rows = []

        for row in reader:

            row_data = [value.strip() for value in row]

            # Skip completely empty rows.
            if not any(row_data):
                continue

            rows.append(row_data)

        if rows:
            extracted_content.append({
                "content_type": "table",
                "rows": rows,
                "table_number": 1,
                "metadata": {
                    "row_count": len(rows),
                    "column_count": max(len(row) for row in rows)
                }
            })

    if not extracted_content:
        raise ValueError("No data found in the CSV file.")

    return extracted_content

def extract_xlsx(file_path: str) -> list[dict]:
    """
    Extract worksheet data from an XLSX file.
    Each worksheet is returned as a separate table record.
    """

    path = validate_input_file(file_path, ".xlsx")

    workbook = load_workbook(
        filename=path,
        read_only=True,
        data_only=True
    )

    extracted_content = []

    try:
        for sheet_number, worksheet in enumerate(workbook.worksheets, start=1):

            rows = []

            for row in worksheet.iter_rows():

                # Convert cells into text as Excel displays them
                # (e.g. 0.08 formatted as a percentage becomes "8%").
                row_data = [
                    format_cell(cell.value, getattr(cell, "number_format", None))
                    for cell in row
                ]

                # Remove empty cells at the end of each row.
                while row_data and not row_data[-1]:
                    row_data.pop()

                # Skip completely empty rows.
                if not any(row_data):
                    continue

                rows.append(row_data)

            # Skip empty worksheets.
            if not rows:
                continue

            extracted_content.append({
                "content_type": "table",
                "rows": rows,
                "table_number": sheet_number,
                "metadata": {
                    "sheet_name": worksheet.title,
                    "sheet_number": sheet_number,
                    "row_count": len(rows)
                }
            })

    finally:
        workbook.close()

    if not extracted_content:
        raise ValueError("No data found in the XLSX file.")

    return extracted_content

def get_pdf_converter() -> DocumentConverter:
    """
    Create the Docling PDF converter once and reuse it.

    Its layout, table and OCR models are loaded here, up front and under
    MODEL_LOAD_LOCK, rather than during the first conversion - so they
    are never loaded at the same time as the embedding model.
    """

    global _pdf_converter

    with MODEL_LOAD_LOCK:

        if _pdf_converter is None:

            pipeline_options = PdfPipelineOptions(
                do_ocr=PDF_DO_OCR,
                ocr_options=RapidOcrOptions(lang=PDF_OCR_LANGUAGES),
                do_table_structure=PDF_DO_TABLE_STRUCTURE,
                generate_picture_images=PDF_GENERATE_PICTURE_IMAGES,
                images_scale=PDF_IMAGES_SCALE
            )

            converter = DocumentConverter(
                format_options={
                    InputFormat.PDF: PdfFormatOption(
                        pipeline_options=pipeline_options
                    )
                }
            )
            converter.initialize_pipeline(InputFormat.PDF)

            _pdf_converter = converter

        return _pdf_converter


def extract_pdf(file_path: str) -> list[dict]:
    """
    Extract text, headings, tables and images from PDF documents.

    Supports digital and scanned PDFs using Docling and RapidOCR.
    """

    path = validate_input_file(file_path, ".pdf")

    # Convert PDF into a structured document.
    with _pdf_lock:
        result = get_pdf_converter().convert(str(path))
    document = result.document

    extracted_records = []
    image_count = 0

    # Create a folder to save extracted images. The content hash keeps
    # files with the same name (e.g. two uploads of "report.pdf") apart.
    image_output_dir = (
        PROCESSED_IMAGES_DIR / f"{path.stem}_{compute_file_hash(path)[:12]}"
    )
    image_output_dir.mkdir(parents=True, exist_ok=True)

    # Process document elements in reading order.
    for item, level in document.iterate_items():

        # Skip elements without page information.
        if not item.prov:
            continue

        page_number = item.prov[0].page_no
        bbox = item.prov[0].bbox.model_dump()

        # Extract tables.
        if isinstance(item, TableItem):

            table_df = item.export_to_dataframe(doc=document)

            table_rows = [
                [str(value) for value in table_df.columns]
            ]

            table_rows.extend(
                table_df.fillna("").astype(str).values.tolist()
            )

            table_text = rows_to_text(table_rows)

            if table_text.strip():
                extracted_records.append({
                    "page_number": page_number,
                    "content_type": "table",
                    "text": table_text,
                    "table_rows": table_rows,
                    "metadata": {
                        "hierarchy_level": level,
                        "bbox": bbox
                    }
                })

        # Extract headings and paragraphs.
        elif isinstance(item, TextItem):

            text = item.text.strip()

            if not text:
                continue

            label = str(item.label).split(".")[-1].lower()

            content_type = (
                "heading"
                if label in ("title", "section_header")
                else "paragraph"
            )

            extracted_records.append({
                "page_number": page_number,
                "content_type": content_type,
                "text": text,
                "metadata": {
                    "docling_label": label,
                    "hierarchy_level": level,
                    "bbox": bbox
                }
            })

        # Extract pictures, charts and diagrams.
        elif isinstance(item, PictureItem):

            image = item.get_image(document)

            if image is None:
                continue

            image_count += 1

            image_name = (
                f"page_{page_number}_image_{image_count}.png"
            )

            image_path = image_output_dir / image_name

            # Save the extracted image.
            image.save(image_path, format="PNG")

            extracted_records.append({
                "page_number": page_number,
                "content_type": "image",
                "text": "",
                "metadata": {
                    "image_id": (
                        f"{path.stem}_page_{page_number}_image_{image_count}"
                    ),
                    "image_path": str(image_path),
                    "image_type": "picture",
                    "bbox": bbox,
                    "hierarchy_level": level
                }
            })

    if not extracted_records:
        raise ValueError("No extractable content found in the PDF.")

    return extracted_records


def extract_text(file_path: str) -> str:
    """
    Extract text content from a TXT file.
    Args:
        file_path: Location of the TXT file.
    Returns:
        Extracted text as a string.
    """
    path = validate_input_file(file_path, ".txt")

    # Read the file using UTF-8 encoding.
    text = path.read_text(encoding='utf-8')

    # Remove unnecessary spaces at the beginning and end.
    text = text.strip()

    # check whether the file contain any text
    if not text:
        raise ValueError(f"The file {file_path} is empty.")
    return text


def extract_docx(file_path: str) -> list[dict]:

    path = validate_input_file(file_path, ".docx")

    document = Document(path)

    extracted_content = []

    paragraph_number = 0
    table_number = 0

    # Read paragraphs and tables in document order.
    for item in document.iter_inner_content():

        # Extract paragraphs.
        if isinstance(item, Paragraph):

            text = item.text.strip()

            if text:
                paragraph_number += 1

                # Get the paragraph's Word style.
                style_name = item.style.name

                # Identify whether this paragraph is a heading.
                is_heading = style_name.startswith("Heading")

                extracted_content.append({
                    "content_type": "paragraph",
                    "paragraph_number": paragraph_number,
                    "text": text,
                    "metadata": {
                        "style": style_name,
                        "is_heading": is_heading
                    }
                })

        # Extract tables.
        elif isinstance(item, Table):

            table_number += 1

            rows = []

            for row in item.rows:

                row_data = [
                    cell.text.strip()
                    for cell in row.cells
                ]

                rows.append(row_data)

            extracted_content.append({
                "content_type": "table",
                "table_number": table_number,
                "rows": rows
            })

    if not extracted_content:
        raise ValueError("No extractable content found in the DOCX file.")

    return extracted_content


# Maps each supported file extension to its extraction function.
EXTRACTORS = {
    ".txt": extract_text,
    ".pdf": extract_pdf,
    ".docx": extract_docx,
    ".xlsx": extract_xlsx,
    ".csv": extract_csv,
}


def extract_document(file_path: str):
    """
    Extract content from a document by choosing the
    extractor that matches its file extension.
    """

    file_type = Path(file_path).suffix.lower()

    extractor = EXTRACTORS.get(file_type)

    if extractor is None:
        raise ValueError(f"Unsupported file format: {file_type}")

    return extractor(file_path)
