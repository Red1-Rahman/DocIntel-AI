"""Magic-byte file type detection.

Filenames and `Content-Type` headers are never trusted: the bytes decide the type
and the extension must agree with them.
"""

from codecs import getincrementaldecoder
from collections.abc import Sequence
from enum import StrEnum
from pathlib import Path
from typing import Final

from docintel.core.errors import UnsupportedFileType

SAMPLE_BYTES: Final = 65536


class DocType(StrEnum):
    PDF = "pdf"
    PNG = "png"
    JPEG = "jpeg"
    TIFF = "tiff"
    XLSX = "xlsx"
    XLS = "xls"
    CSV = "csv"


MIME_TYPES: Final[dict[DocType, str]] = {
    DocType.PDF: "application/pdf",
    DocType.PNG: "image/png",
    DocType.JPEG: "image/jpeg",
    DocType.TIFF: "image/tiff",
    DocType.XLSX: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    DocType.XLS: "application/vnd.ms-excel",
    DocType.CSV: "text/csv",
}

#: Canonical extension used for the stored file name.
EXTENSIONS: Final[dict[DocType, str]] = {
    DocType.PDF: ".pdf",
    DocType.PNG: ".png",
    DocType.JPEG: ".jpeg",
    DocType.TIFF: ".tiff",
    DocType.XLSX: ".xlsx",
    DocType.XLS: ".xls",
    DocType.CSV: ".csv",
}

#: Accepted user extensions and the type each one must match.
ALLOWED_EXTENSIONS: Final[dict[str, DocType]] = {
    ".pdf": DocType.PDF,
    ".png": DocType.PNG,
    ".jpg": DocType.JPEG,
    ".jpeg": DocType.JPEG,
    ".tif": DocType.TIFF,
    ".tiff": DocType.TIFF,
    ".xlsx": DocType.XLSX,
    ".xls": DocType.XLS,
    ".csv": DocType.CSV,
}

_MAGIC: Final[tuple[tuple[bytes, DocType], ...]] = (
    (b"%PDF-", DocType.PDF),
    (b"\x89PNG\r\n\x1a\n", DocType.PNG),
    (b"\xff\xd8\xff", DocType.JPEG),
    (b"II*\x00", DocType.TIFF),
    (b"MM\x00*", DocType.TIFF),
    (b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1", DocType.XLS),
    (b"PK\x03\x04", DocType.XLSX),
)


def sniff_bytes(sample: bytes) -> DocType | None:
    """Return the type suggested by the leading bytes, or ``None`` if unknown."""
    if not sample:
        return None
    for magic, doc_type in _MAGIC:
        if sample.startswith(magic):
            return doc_type
    if _looks_like_text(sample):
        return DocType.CSV
    return None


def detect_type(sample: bytes, filename: str) -> DocType:
    """Confirm a supported type: extension agrees with the sniffed bytes.

    Raises :class:`UnsupportedFileType` for unknown extensions, empty files,
    and any extension/content mismatch.
    """
    extension = Path(filename.replace("\\", "/")).suffix.lower()
    expected = ALLOWED_EXTENSIONS.get(extension)
    if expected is None:
        raise UnsupportedFileType(f"extension {extension or '(none)'} is not supported")
    if not sample:
        raise UnsupportedFileType("file is empty")
    detected = sniff_bytes(sample)
    if detected is not expected:
        raise UnsupportedFileType("file contents do not match the extension")
    return expected


def assert_xlsx_members(names: Sequence[str]) -> None:
    """Require the zip entries that make an archive a real xlsx workbook."""
    if "[Content_Types].xml" not in names or "xl/workbook.xml" not in names:
        raise UnsupportedFileType("zip archive is not a valid xlsx workbook")


def _looks_like_text(sample: bytes) -> bool:
    """CSV has no magic bytes: it must be NUL-free and decode as UTF-8 text."""
    if b"\x00" in sample:
        return False
    decoder = getincrementaldecoder("utf-8")()
    try:
        decoder.decode(sample, final=False)
    except UnicodeDecodeError:
        return False
    buffered_bytes, _ = decoder.getstate()
    return not buffered_bytes or len(sample) == SAMPLE_BYTES
