"""Shared result shapes returned by every processing reader."""

from dataclasses import dataclass
from enum import StrEnum


class PageSource(StrEnum):
    """Where a page's text came from."""

    TEXT_LAYER = "text_layer"
    OCR = "ocr"


@dataclass(frozen=True, slots=True)
class Word:
    """A single OCR word. ``bbox`` is ``(x0, y0, x1, y1)`` in pixels."""

    text: str
    confidence: float
    bbox: tuple[float, float, float, float]


@dataclass(frozen=True, slots=True)
class OcrResult:
    """Raw OCR output: full text plus word-level evidence."""

    text: str
    words: tuple[Word, ...]


@dataclass(frozen=True, slots=True)
class TextBlock:
    """A positioned line of text: joined words, union bbox, mean confidence."""

    text: str
    bbox: tuple[float, float, float, float]
    confidence: float


@dataclass(frozen=True, slots=True)
class PageText:
    """One processed page. ``confidence`` is 1.0 for text-layer pages and the
    mean word confidence for OCR pages."""

    page_no: int
    text: str
    source: PageSource
    confidence: float
    blocks: tuple[TextBlock, ...] = ()


@dataclass(frozen=True, slots=True)
class SheetTable:
    """One spreadsheet sheet rendered as a string-typed table."""

    sheet_name: str
    header_row: int
    columns: tuple[str, ...]
    rows: tuple[tuple[str, ...], ...]
    row_count: int


@dataclass(frozen=True, slots=True)
class TabularDocument:
    """All readable sheets of a workbook plus the sheets that held no content."""

    tables: tuple[SheetTable, ...]
    empty_sheets: tuple[str, ...]
