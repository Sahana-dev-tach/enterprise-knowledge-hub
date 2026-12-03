import hashlib
from pathlib import Path

import filetype

from config.settings import (
    SUPPORTED_EXTENSIONS,
    MAX_FILE_SIZE_MB,
    MAX_FILE_SIZE_BYTES
)

# Office formats that are stored as ZIP archives.
ZIP_BASED_EXTENSIONS = {".docx", ".xlsx"}


def ensure_file_exists(file_path: str | Path) -> Path:
    """
    Check that the path exists and points to a file.

    Shared by the validator, the extractors and the normaliser.
    """

    path = Path(file_path)

    if not path.exists():
        raise FileNotFoundError(f"File not found: {file_path}")

    if not path.is_file():
        raise ValueError(f"Path is not a file: {file_path}")

    return path


def compute_file_hash(file_path: str | Path) -> str:
    """
    Return the SHA-256 hash of a file's contents.

    This is the document ID: identical content always gets the same ID.
    The file is read in blocks so large files do not fill memory.
    """

    sha256 = hashlib.sha256()

    with open(file_path, "rb") as file:
        for block in iter(lambda: file.read(1024 * 1024), b""):
            sha256.update(block)

    return sha256.hexdigest()


def validate_file(file_path: str | Path) -> Path:
    """
    Validate a file before processing.
    """

    # 1-2. Check that the file exists and is a file.
    path = ensure_file_exists(file_path)

    # 3. Check the file extension.
    extension = path.suffix.lower()

    if extension not in SUPPORTED_EXTENSIONS:
        raise ValueError(f"Unsupported file format: {extension}")

    # 4. Check file size.
    file_size = path.stat().st_size

    if file_size == 0:
        raise ValueError("The uploaded file is empty.")

    if file_size > MAX_FILE_SIZE_BYTES:
        raise ValueError(
            f"File exceeds the maximum allowed size of "
            f"{MAX_FILE_SIZE_MB} MB."
        )

    # 5. Verify actual file format where detectable.
    detected_type = filetype.guess(str(path))

    if detected_type is not None:

        detected_extension = "." + detected_type.extension.lower()

        # DOCX and XLSX are ZIP-based formats. Depending on the
        # filetype library version they are detected either as
        # their own type or as a generic ZIP archive.
        allowed_detections = {extension}

        if extension in ZIP_BASED_EXTENSIONS:
            allowed_detections.add(".zip")

        if detected_extension not in allowed_detections:
            raise ValueError(
                "File content does not match its extension."
            )

    return path
