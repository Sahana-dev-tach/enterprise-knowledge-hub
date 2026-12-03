"""
Tests for multiple-document ingestion: mixed supported, unsupported
and broken files, duplicates, updates, status tracking, concurrency
and searching within selected documents.

Services are isolated by tests/conftest.py.
"""

import shutil
import threading
import time

import pytest
from docx import Document
from openpyxl import Workbook

import main
import src.ingestion.pipeline as pipeline
import src.vector_store.vector_store as vector_store
from src.image_processing.image_analyser import process_image_records
from src.ingestion.file_validator import validate_file, compute_file_hash
from src.retrieval.retriever import retrieve_chunks, keyword_search


# ----------------------------------
# HELPERS TO CREATE TEST FILES
# ----------------------------------

def make_docx(path):
    document = Document()
    document.add_heading("Leave Policy", level=1)
    document.add_paragraph("Employees receive 25 days of annual leave.")
    document.save(path)


def make_xlsx(path):
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Products"
    sheet.append(["product_id", "name", "price"])
    sheet.append(["PRD100", "Desk", "250"])
    workbook.save(path)


@pytest.fixture
def mixed_upload(tmp_path):
    """Create a folder of uploaded files of many kinds."""

    folder = tmp_path / "uploads"
    folder.mkdir()

    files = {}

    # Supported, valid files.
    files["csv"] = folder / "employees.csv"
    files["csv"].write_text("employee_id,name\nEMP1001,Sara\n", encoding="utf-8")

    files["txt"] = folder / "policy.txt"
    files["txt"].write_text("Remote working requires manager approval.", encoding="utf-8")

    files["docx"] = folder / "handbook.docx"
    make_docx(files["docx"])

    files["xlsx"] = folder / "catalogue.xlsx"
    make_xlsx(files["xlsx"])

    # Same content as employees.csv under another name.
    files["csv_copy"] = folder / "employees_copy.csv"
    shutil.copy(files["csv"], files["csv_copy"])

    # Unsupported file types.
    files["pkl"] = folder / "model.pkl"
    files["pkl"].write_bytes(b"\x80\x04\x95binary pickle data")

    files["json"] = folder / "data.json"
    files["json"].write_text('{"a": 1}', encoding="utf-8")

    files["no_extension"] = folder / "README"
    files["no_extension"].write_text("hello", encoding="utf-8")

    # Invalid files with a supported extension.
    files["empty"] = folder / "empty.txt"
    files["empty"].write_text("", encoding="utf-8")

    files["mismatch"] = folder / "fake.docx"
    files["mismatch"].write_bytes(b"%PDF-1.4\nthis is really a PDF")

    files["missing"] = folder / "missing.csv"

    # Broken files that pass validation but fail during processing.
    files["corrupt_docx"] = folder / "corrupt.docx"
    files["corrupt_docx"].write_bytes(b"this is not a real docx file")

    files["whitespace_txt"] = folder / "blank.txt"
    files["whitespace_txt"].write_text("   \n  ", encoding="utf-8")

    return {name: str(path) for name, path in files.items()}


def paths_with_status(results, status):
    return {result["file_path"] for result in results if result["status"] == status}


# ----------------------------------
# VALIDATION
# ----------------------------------

def test_real_docx_and_xlsx_pass_validation(mixed_upload):
    validate_file(mixed_upload["docx"])
    validate_file(mixed_upload["xlsx"])


@pytest.mark.parametrize("name", ["pkl", "json", "no_extension"])
def test_unsupported_types_are_rejected(mixed_upload, name):
    with pytest.raises(ValueError, match="Unsupported file format"):
        validate_file(mixed_upload[name])


def test_disguised_file_is_rejected(mixed_upload):
    with pytest.raises(ValueError, match="does not match"):
        validate_file(mixed_upload["mismatch"])


# ----------------------------------
# MIXED BATCHES
# ----------------------------------

def test_mixed_batch_processes_valid_files_and_reports_the_rest(mixed_upload):

    results = pipeline.ingest_files(list(mixed_upload.values()))

    # One result per input file, in the same order.
    assert [r["file_path"] for r in results] == list(mixed_upload.values())

    assert paths_with_status(results, pipeline.NEW) == {
        mixed_upload["csv"], mixed_upload["txt"],
        mixed_upload["docx"], mixed_upload["xlsx"]
    }

    # The copy is recognised before any processing.
    assert paths_with_status(results, pipeline.DUPLICATE) == {mixed_upload["csv_copy"]}

    assert paths_with_status(results, pipeline.SKIPPED) == {
        mixed_upload["pkl"], mixed_upload["json"],
        mixed_upload["no_extension"], mixed_upload["empty"],
        mixed_upload["mismatch"], mixed_upload["missing"]
    }

    assert paths_with_status(results, pipeline.FAILED) == {
        mixed_upload["corrupt_docx"], mixed_upload["whitespace_txt"]
    }

    # Every file that was not stored has a reason.
    for result in results:
        if result["status"] in (pipeline.SKIPPED, pipeline.FAILED, pipeline.DUPLICATE):
            assert result["reason"]

    # Stored documents keep their ID and chunk count.
    for result in results:
        if result["status"] == pipeline.NEW:
            assert result["document_id"] == compute_file_hash(result["file_path"])
            assert result["chunk_count"] > 0
            assert vector_store.document_exists(result["document_id"])


def test_cli_summary_groups_results(mixed_upload):

    summary = main.ingest_documents([mixed_upload["csv"], mixed_upload["pkl"]])

    assert [r["file_path"] for r in summary["new"]] == [mixed_upload["csv"]]
    assert [r["file_path"] for r in summary["skipped"]] == [mixed_upload["pkl"]]


# ----------------------------------
# DUPLICATES, UNCHANGED AND UPDATED DOCUMENTS
# ----------------------------------

def test_rerun_marks_documents_unchanged_without_reprocessing(mixed_upload, monkeypatch):

    valid = [mixed_upload[name] for name in ("csv", "txt", "docx", "xlsx")]

    pipeline.ingest_files(valid)

    # A second run must not extract or embed anything again.
    def must_not_run(*args, **kwargs):
        raise AssertionError("unchanged document was processed again")

    monkeypatch.setattr(pipeline, "process_document", must_not_run)
    monkeypatch.setattr(pipeline, "generate_embeddings", must_not_run)

    results = pipeline.ingest_files(valid)

    assert paths_with_status(results, pipeline.UNCHANGED) == set(valid)


def test_same_content_under_new_name_is_duplicate(mixed_upload):

    pipeline.ingest_files([mixed_upload["csv"]])

    result = pipeline.ingest_file(mixed_upload["csv_copy"])

    assert result["status"] == pipeline.DUPLICATE
    assert "employees.csv" in result["reason"]


def test_updated_document_replaces_old_version(mixed_upload):

    txt_path = mixed_upload["txt"]

    pipeline.ingest_files([txt_path])
    old_document_id = compute_file_hash(txt_path)

    with open(txt_path, "w", encoding="utf-8") as file:
        file.write("Remote working now requires director approval.")

    result = pipeline.ingest_file(txt_path)

    assert result["status"] == pipeline.UPDATED
    assert vector_store.document_exists(result["document_id"])
    assert not vector_store.document_exists(old_document_id)


def test_explicit_replace_of_another_document(mixed_upload):

    old = pipeline.ingest_file(mixed_upload["txt"])

    result = pipeline.ingest_file(
        mixed_upload["docx"], replaces_document_id=old["document_id"]
    )

    assert result["status"] == pipeline.UPDATED
    assert not vector_store.document_exists(old["document_id"])


def test_failed_storage_keeps_old_version(mixed_upload, monkeypatch):

    txt_path = mixed_upload["txt"]

    pipeline.ingest_files([txt_path])
    old_document_id = compute_file_hash(txt_path)

    with open(txt_path, "w", encoding="utf-8") as file:
        file.write("Changed content that will fail to store.")

    def broken_store(chunks):
        raise RuntimeError("Qdrant is unavailable")

    monkeypatch.setattr(pipeline, "store_embeddings", broken_store)

    result = pipeline.ingest_file(txt_path)

    assert result["status"] == pipeline.FAILED
    assert "Qdrant is unavailable" in result["reason"]
    assert vector_store.document_exists(old_document_id)


# ----------------------------------
# STATUS TRACKING AND CONCURRENCY
# ----------------------------------

def test_status_updates_are_reported_in_order(mixed_upload):

    updates = []

    pipeline.ingest_files([mixed_upload["csv"]], on_status=updates.append)

    assert [u["status"] for u in updates] == [
        pipeline.QUEUED, pipeline.PROCESSING, pipeline.NEW
    ]


def test_worker_pool_limits_concurrency(tmp_path, monkeypatch):

    files = []
    for number in range(6):
        path = tmp_path / f"doc_{number}.txt"
        path.write_text(f"Document number {number} content.", encoding="utf-8")
        files.append(str(path))

    active = 0
    peak = 0
    lock = threading.Lock()
    original_process_document = pipeline.process_document

    def tracked_process_document(*args, **kwargs):
        nonlocal active, peak
        with lock:
            active += 1
            peak = max(peak, active)
        time.sleep(0.2)
        try:
            return original_process_document(*args, **kwargs)
        finally:
            with lock:
                active -= 1

    monkeypatch.setattr(pipeline, "process_document", tracked_process_document)

    results = pipeline.ingest_files(files, max_workers=2)

    assert all(result["status"] == pipeline.NEW for result in results)
    assert peak == 2


def test_cache_is_cleared_once_after_changes(mixed_upload, isolated_services):

    fake_redis = isolated_services

    pipeline.ingest_files([mixed_upload["csv"], mixed_upload["txt"]])
    assert fake_redis.get("rag_cache_version") == "1"

    # Nothing changed: the cache is kept.
    pipeline.ingest_files([mixed_upload["csv"]])
    assert fake_redis.get("rag_cache_version") == "1"


# ----------------------------------
# SEARCHING SELECTED DOCUMENTS
# ----------------------------------

def test_search_can_be_limited_to_selected_documents(mixed_upload):

    results = pipeline.ingest_files([mixed_upload["csv"], mixed_upload["txt"]])
    csv_id, txt_id = (r["document_id"] for r in results)

    all_docs = retrieve_chunks("approval", ["internal"], top_k=10)
    only_csv = retrieve_chunks("approval", ["internal"], top_k=10, document_ids=[csv_id])

    assert {c["document_id"] for c in all_docs} == {csv_id, txt_id}
    assert {c["document_id"] for c in only_csv} == {csv_id}

    keyword_only_txt = keyword_search("EMP1001", ["internal"], document_ids=[txt_id])
    assert keyword_only_txt == []


def test_document_filter_cannot_bypass_permissions(mixed_upload):

    results = pipeline.ingest_files([mixed_upload["txt"]], access_tags=["pii"])
    pii_document_id = results[0]["document_id"]

    found = retrieve_chunks(
        "remote working", ["internal"], document_ids=[pii_document_id]
    )

    assert found == []


# ----------------------------------
# IMAGE OCR
# ----------------------------------

def test_unreadable_image_does_not_stop_processing():

    records = [
        {
            "content_type": "image",
            "text": "",
            "metadata": {"image_path": "does/not/exist.png"}
        },
        {"content_type": "paragraph", "text": "Normal text", "metadata": {}}
    ]

    result = process_image_records(records)

    assert result[0]["metadata"]["ocr_status"] == "failed"
    assert result[1]["text"] == "Normal text"
