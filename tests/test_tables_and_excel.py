"""
Tests for how tables are stored:
- Excel values keep the formatting people see (8%, 52,500, dates).
- Long tables are split into chunks of whole rows, and every chunk
  repeats the header so the columns keep their names.
"""

from datetime import date, datetime

import pytest
from openpyxl import Workbook

from config.settings import CHUNK_SIZE
from src.chunking.document_chunker import split_table, table_header
from src.ingestion.document_extractor import extract_xlsx
from src.ingestion.table_utils import format_cell


# ----------------------------------
# EXCEL CELL FORMATTING
# ----------------------------------

@pytest.mark.parametrize("value, number_format, expected", [
    (0.08, "0%", "8%"),
    (0.4621, "0.0%", "46.2%"),
    (52500, "#,##0", "52,500"),
    (132, "#,##0.00", "132.00"),
    (1234.5, "£#,##0.00", "£1,234.50"),
    (-1234.5, '"£"#,##0.00', "-£1,234.50"),
    (52500, "General", "52500"),
    (52500.0, None, "52500"),
    (3.25, "General", "3.25"),
    ("EMP3042", "General", "EMP3042"),
    (True, "General", "True"),
    (None, "0%", ""),
    (datetime(2027, 6, 30), "yyyy-mm-dd", "2027-06-30"),
    (datetime(2027, 6, 30, 9, 15), "yyyy-mm-dd hh:mm", "2027-06-30 09:15"),
    (date(2027, 6, 30), "General", "2027-06-30"),
])
def test_format_cell_shows_values_as_excel_does(value, number_format, expected):
    assert format_cell(value, number_format) == expected


def test_extract_xlsx_keeps_percent_and_thousands(tmp_path):

    workbook = Workbook()
    sheet = workbook.active
    sheet.append(["employee_id", "Salary (£)", "Bonus (%)", "Rate", "Review date"])
    sheet.append(["EMP3042", 52500, 0.08, 132, datetime(2027, 6, 30)])

    sheet["B2"].number_format = "#,##0"
    sheet["C2"].number_format = "0%"
    sheet["D2"].number_format = "#,##0.00"
    sheet["E2"].number_format = "yyyy-mm-dd"

    path = tmp_path / "salaries.xlsx"
    workbook.save(path)

    rows = extract_xlsx(str(path))[0]["rows"]

    assert rows[1] == ["EMP3042", "52,500", "8%", "132.00", "2027-06-30"]


# ----------------------------------
# TABLE CHUNKS
# ----------------------------------

HEADER = "employee_id | Grade | Salary (£) | Bonus (%)"


def make_table(row_count: int, header: str = HEADER) -> str:
    rows = [f"EMP{3000 + i} | G{i % 5 + 1} | {30000 + i * 500:,} | {i % 10}%" for i in range(row_count)]
    return "\n".join([header, *rows])


def test_short_table_is_one_chunk():
    table = make_table(3)
    assert split_table(table) == [table]


def test_long_table_repeats_header_in_every_chunk():

    table = make_table(200)
    chunks = split_table(table)

    assert len(chunks) > 1
    assert all(chunk.startswith(HEADER + "\n") for chunk in chunks)
    assert all(len(chunk) <= CHUNK_SIZE for chunk in chunks)

    # Every row appears exactly once, whole and in order.
    rows = [line for chunk in chunks for line in chunk.split("\n")[1:]]
    assert rows == table.split("\n")[1:]


def test_title_rows_above_the_header_are_repeated():

    title = "Salaries and Grades 2026"
    table = make_table(200, header=f"{title}\n{HEADER}")

    assert table_header(table.split("\n")) == [title, HEADER]
    assert all(chunk.startswith(f"{title}\n{HEADER}\n") for chunk in split_table(table))


def test_row_longer_than_chunk_size_is_split_as_text():

    long_row = "EMP9999 | G9 | " + "note " * (CHUNK_SIZE // 4)
    table = "\n".join([HEADER, "EMP1 | G1 | 30,000 | 5%", long_row])

    chunks = split_table(table)

    assert all(len(chunk) <= CHUNK_SIZE for chunk in chunks)
    assert "EMP9999" in "".join(chunks)


def test_very_long_header_falls_back_to_text_splitting():

    header = " | ".join(f"column_{i}" for i in range(CHUNK_SIZE // 20))
    table = make_table(200, header=header)

    chunks = split_table(table)

    assert len(chunks) > 1
    assert all(len(chunk) <= CHUNK_SIZE for chunk in chunks)
