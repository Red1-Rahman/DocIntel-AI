"""Shared result shapes returned by every processing reader.

Every type is a frozen, slotted dataclass (hashable and cheap) that checks its
own invariants on construction. A bad value therefore fails at the boundary
that produced it (an OCR adapter, a reader) instead of surfacing later inside
extraction, the database layer or the UI. Sequences are normalised to tuples so
an accidentally passed ``list`` can never make a "frozen" object mutable.
"""

import math
from collections.abc import Iterable
from dataclasses import dataclass
from enum import StrEnum

__all__ = [
    "BBox",
    "OcrResult",
    "PageSource",
    "PageText",
    "SheetTable",
    "TabularDocument",
    "TextBlock",
    "Word",
]

#: ``(x0, y0, x1, y1)`` with ``x0 <= x1`` and ``y0 <= y1``.
type BBox = tuple[float, float, float, float]


def _check_confidence(value: float, field: str) -> None:
    if not math.isfinite(value) or not 0.0 <= value <= 1.0:
        raise ValueError(f"{field} must be a finite number in [0, 1], got {value!r}")


def _check_bbox(bbox: BBox, field: str) -> None:
    if len(bbox) != 4 or not all(math.isfinite(coord) for coord in bbox):
        raise ValueError(f"{field} must be four finite numbers, got {bbox!r}")
    x0, y0, x1, y1 = bbox
    if x1 < x0 or y1 < y0:
        raise ValueError(f"{field} must satisfy x0 <= x1 and y0 <= y1, got {bbox!r}")


def _freeze[T](items: Iterable[T]) -> tuple[T, ...]:
    """``tuple(items)``; returns the same object when it already is a tuple."""
    return items if isinstance(items, tuple) else tuple(items)


class PageSource(StrEnum):
    """Where a page's text came from."""

    TEXT_LAYER = "text_layer"
    OCR = "ocr"


@dataclass(frozen=True, slots=True)
class Word:
    """A single OCR word. ``bbox`` is ``(x0, y0, x1, y1)`` in pixels."""

    text: str
    confidence: float
    bbox: BBox

    def __post_init__(self) -> None:
        object.__setattr__(self, "bbox", _freeze(self.bbox))
        _check_confidence(self.confidence, "Word.confidence")
        _check_bbox(self.bbox, "Word.bbox")


@dataclass(frozen=True, slots=True)
class OcrResult:
    """Raw OCR output: full text plus word-level evidence."""

    text: str
    words: tuple[Word, ...]

    def __post_init__(self) -> None:
        object.__setattr__(self, "words", _freeze(self.words))


@dataclass(frozen=True, slots=True)
class TextBlock:
    """A positioned line of text: joined words, union bbox, mean confidence."""

    text: str
    bbox: BBox
    confidence: float

    def __post_init__(self) -> None:
        object.__setattr__(self, "bbox", _freeze(self.bbox))
        _check_confidence(self.confidence, "TextBlock.confidence")
        _check_bbox(self.bbox, "TextBlock.bbox")


@dataclass(frozen=True, slots=True)
class PageText:
    """One processed page. ``confidence`` is 1.0 for text-layer pages and the
    mean word confidence for OCR pages (0.0 for a blank OCR page)."""

    page_no: int
    text: str
    source: PageSource
    confidence: float
    blocks: tuple[TextBlock, ...] = ()

    def __post_init__(self) -> None:
        if self.page_no < 1:
            raise ValueError(f"PageText.page_no is 1-based, got {self.page_no!r}")
        _check_confidence(self.confidence, "PageText.confidence")
        # Accept the plain string a DB row or JSON payload carries; reject unknown values.
        object.__setattr__(self, "source", PageSource(self.source))
        object.__setattr__(self, "blocks", _freeze(self.blocks))


@dataclass(frozen=True, slots=True)
class SheetTable:
    """One spreadsheet sheet rendered as a string-typed table."""

    sheet_name: str
    header_row: int
    columns: tuple[str, ...]
    rows: tuple[tuple[str, ...], ...]
    row_count: int

    def __post_init__(self) -> None:
        if self.header_row < 0:
            raise ValueError(f"SheetTable.header_row must be >= 0, got {self.header_row!r}")
        if self.row_count < 0:
            raise ValueError(f"SheetTable.row_count must be >= 0, got {self.row_count!r}")
        object.__setattr__(self, "columns", _freeze(self.columns))
        if not (isinstance(self.rows, tuple) and all(isinstance(row, tuple) for row in self.rows)):
            object.__setattr__(self, "rows", tuple(_freeze(row) for row in self.rows))


@dataclass(frozen=True, slots=True)
class TabularDocument:
    """All readable sheets of a workbook plus the sheets that held no content."""

    tables: tuple[SheetTable, ...]
    empty_sheets: tuple[str, ...]

    def __post_init__(self) -> None:
        object.__setattr__(self, "tables", _freeze(self.tables))
        object.__setattr__(self, "empty_sheets", _freeze(self.empty_sheets))
