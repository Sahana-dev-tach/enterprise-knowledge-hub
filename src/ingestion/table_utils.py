import re
from datetime import date, datetime, time

# Currency symbols that can appear in an Excel number format.
CURRENCY_SYMBOLS = re.compile(r"[£$€¥]")


def format_decimals(number_format: str) -> int:
    """Number of decimal places in an Excel number format, e.g. "#,##0.00" -> 2."""

    match = re.search(r"0\.(0+)", number_format.split(";")[0])
    return len(match.group(1)) if match else 0


def format_cell(value, number_format: str | None = None) -> str:
    """
    Show a spreadsheet value the way Excel displays it, so that 0.08
    formatted as "0%" becomes "8%" and 52500 formatted as "#,##0"
    becomes "52,500". Dates become ISO dates (2027-06-30).
    Values in the "General" format are shown as they are.
    """

    if value is None:
        return ""

    if isinstance(value, datetime):
        if value.time() == time(0, 0):
            return value.date().isoformat()
        return value.isoformat(sep=" ", timespec="minutes")

    if isinstance(value, date):
        return value.isoformat()

    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return str(value).strip()

    number_format = number_format or "General"
    decimals = format_decimals(number_format)

    if "%" in number_format:
        return f"{value * 100:,.{decimals}f}%"

    currency = CURRENCY_SYMBOLS.search(number_format)

    if currency or "#,##0" in number_format:
        sign = "-" if value < 0 else ""
        symbol = currency.group(0) if currency else ""
        return f"{sign}{symbol}{abs(value):,.{decimals}f}"

    if isinstance(value, float) and value.is_integer():
        return str(int(value))

    return str(value)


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
