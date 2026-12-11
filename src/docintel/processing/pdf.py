"""PDF page extraction: text layer when present, OCR when scanned.

Pages are yielded one at a time and the raster of each scanned page is
released right after it is handed to OCR, so memory stays flat regardless of
page count. Rasterisation is bounded by a pixel budget, so a hostile PDF that
declares a poster-sized page cannot exhaust memory.

Note: PyMuPDF is not documented as thread-safe. Run PDF work in separate worker
*processes* (or a single thread per process), never from a shared thread pool.
"""

import logging
import math
import unicodedata
from collections.abc import Generator
from pathlib import Path
from typing import Final, Protocol, cast

import pymupdf

from docintel.core.errors import (
    CorruptFile,
    EmptyDocument,
    PageLimitExceeded,
    PageTooLarge,
    PasswordProtected,
    ValidationError,
)
from docintel.processing.ocr import OcrEngine, lines_from_words, mean_confidence
from docintel.processing.types import PageSource, PageText, TextBlock

__all__ = [
    "DEFAULT_MAX_RENDER_PIXELS",
    "MIN_TEXT_CHARS",
    "OCR_DPI",
    "iter_pdf_pages",
]

logger = logging.getLogger(__name__)

#: Pages with fewer extractable characters than this are treated as scanned.
MIN_TEXT_CHARS: Final = 25
#: Render resolution for OCR of scanned pages.
OCR_DPI: Final = 300
#: Accepted ``dpi`` range. Below ``MIN_OCR_DPI`` OCR is unreliable, so we refuse instead.
MIN_OCR_DPI: Final = 72
MAX_OCR_DPI: Final = 600
#: Largest raster (width x height) we will ever allocate; mirrors ``MAX_IMAGE_PIXELS``.
DEFAULT_MAX_RENDER_PIXELS: Final = 100_000_000
#: A text layer whose characters are at least this share replacement/control/private-use
#: is a broken font mapping, not text: such pages go to OCR instead.
GARBLED_RATIO: Final = 0.3
_BROKEN_CATEGORIES: Final = frozenset({"Cc", "Cn", "Co", "Cs"})
#: MuPDF reports bad files as RuntimeError (open) or FzErrorBase subclasses (page access).
_MUPDF_ERROR_BASE: Final[type[Exception]] = cast(
    type[Exception],
    getattr(getattr(pymupdf, "mupdf"), "FzErrorBase"),  # noqa: B009
)
_LIBRARY_ERRORS: Final = (RuntimeError, ValueError, OSError, _MUPDF_ERROR_BASE)


class _DocumentStatus(Protocol):
    is_pdf: bool
    is_repaired: bool


def iter_pdf_pages(
    path: str | Path,
    *,
    ocr_engine: OcrEngine,
    max_pages: int | None = None,
    dpi: int = OCR_DPI,
    min_text_chars: int = MIN_TEXT_CHARS,
    max_render_pixels: int = DEFAULT_MAX_RENDER_PIXELS,
) -> Generator[PageText, None, None]:
    """Yield PDF pages lazily; library errors are mapped to typed errors.

    Arguments are validated immediately; the file itself is opened on the first
    ``next()``. Defaults reproduce the previous behaviour, except that a page whose
    raster would exceed ``max_render_pixels`` is rendered at a lower DPI.

    Raises:
        ValidationError: an argument is out of range (raised at call time).
        CorruptFile: bytes cannot be parsed as a PDF (includes zero-byte files,
            non-PDF content and pages that fail to decode).
        PasswordProtected: the document is encrypted.
        EmptyDocument: the document has zero pages.
        PageLimitExceeded: ``max_pages`` is set and the document is longer.
        PageTooLarge: a scanned page cannot be rasterised within the pixel budget.
    """
    if max_pages is not None and max_pages < 1:
        raise ValidationError(f"max_pages must be >= 1, got {max_pages!r}")
    if not MIN_OCR_DPI <= dpi <= MAX_OCR_DPI:
        raise ValidationError(f"dpi must be in [{MIN_OCR_DPI}, {MAX_OCR_DPI}], got {dpi!r}")
    if min_text_chars < 1:
        raise ValidationError(f"min_text_chars must be >= 1, got {min_text_chars!r}")
    if max_render_pixels < 1:
        raise ValidationError(f"max_render_pixels must be >= 1, got {max_render_pixels!r}")
    return _iter_pages(path, ocr_engine, max_pages, dpi, min_text_chars, max_render_pixels)


def _iter_pages(
    path: str | Path,
    ocr_engine: OcrEngine,
    max_pages: int | None,
    dpi: int,
    min_text_chars: int,
    max_render_pixels: int,
) -> Generator[PageText, None, None]:
    try:
        # filetype="pdf" stops MuPDF from sniffing other formats (XPS, EPUB, SVG...):
        # a smaller attack surface, and a wrong file type becomes CorruptFile.
        doc = pymupdf.open(path, filetype="pdf")
    except _LIBRARY_ERRORS as exc:  # FileDataError/EmptyFileError are RuntimeError
        raise CorruptFile(f"cannot read pdf: {exc}") from exc
    try:
        # PyMuPDF 2.2 exposes these runtime attributes but omits them from its stubs.
        status = cast(_DocumentStatus, doc)
        if not status.is_pdf:  # MuPDF also opens images/EPUB/XPS; only real PDFs are accepted
            raise CorruptFile("file is not a PDF document")
        if doc.needs_pass:
            raise PasswordProtected("pdf requires a password")
        if doc.page_count == 0:
            raise EmptyDocument("pdf has no pages")
        if max_pages is not None and doc.page_count > max_pages:
            raise PageLimitExceeded(f"pdf has {doc.page_count} pages, limit is {max_pages}")
        if status.is_repaired:
            logger.warning("pdf was structurally repaired", extra={"pages": doc.page_count})
        for index in range(doc.page_count):
            yield _read_page(
                doc,
                index,
                ocr_engine,
                dpi=dpi,
                min_text_chars=min_text_chars,
                max_render_pixels=max_render_pixels,
            )
    finally:
        doc.close()


def _read_page(
    doc: pymupdf.Document,
    index: int,
    ocr_engine: OcrEngine,
    *,
    dpi: int = OCR_DPI,
    min_text_chars: int = MIN_TEXT_CHARS,
    max_render_pixels: int = DEFAULT_MAX_RENDER_PIXELS,
) -> PageText:
    page_no = index + 1
    try:
        page = doc[index]
        text = page.get_text("text")
    except _LIBRARY_ERRORS as exc:
        raise CorruptFile(f"pdf page {page_no} is unreadable: {exc}") from exc
    stripped = text.strip()
    if len(stripped) >= min_text_chars and not _is_garbled(stripped):
        return PageText(
            page_no=page_no,
            text=text,
            source=PageSource.TEXT_LAYER,
            confidence=1.0,
            blocks=_text_layer_blocks(page, page_no),
        )
    return _ocr_page(page, page_no, ocr_engine, dpi=dpi, max_render_pixels=max_render_pixels)


def _is_garbled(text: str) -> bool:
    """True when most characters are replacement/control/private-use code points."""
    visible = [char for char in text if not char.isspace()]
    if not visible:
        return False
    broken = sum(
        1
        for char in visible
        if char == "\ufffd" or unicodedata.category(char) in _BROKEN_CATEGORIES
    )
    return broken / len(visible) >= GARBLED_RATIO


def _fit_dpi(page: pymupdf.Page, dpi: int, max_pixels: int, page_no: int) -> int:
    """Highest DPI <= ``dpi`` whose raster fits ``max_pixels``; refuses absurd pages."""
    rect = page.rect
    width_pt, height_pt = float(rect.width), float(rect.height)
    if not (math.isfinite(width_pt) and math.isfinite(height_pt)) or min(width_pt, height_pt) <= 0:
        raise CorruptFile(f"pdf page {page_no} has invalid dimensions")

    def pixels(at_dpi: int) -> int:
        return math.ceil(width_pt * at_dpi / 72) * math.ceil(height_pt * at_dpi / 72)

    if pixels(dpi) <= max_pixels:
        return dpi
    if pixels(MIN_OCR_DPI) > max_pixels:
        raise PageTooLarge(
            f"pdf page {page_no} ({width_pt:.0f}x{height_pt:.0f} pt) cannot be rendered "
            f"within {max_pixels} pixels"
        )
    low, high = MIN_OCR_DPI, dpi
    while low < high:
        middle = (low + high + 1) // 2
        if pixels(middle) <= max_pixels:
            low = middle
        else:
            high = middle - 1
    fitted = low
    logger.info("scanned page rendered at reduced dpi", extra={"page": page_no, "dpi": fitted})
    return fitted


def _ocr_page(
    page: pymupdf.Page,
    page_no: int,
    ocr_engine: OcrEngine,
    *,
    dpi: int = OCR_DPI,
    max_render_pixels: int = DEFAULT_MAX_RENDER_PIXELS,
) -> PageText:
    render_dpi = _fit_dpi(page, dpi, max_render_pixels, page_no)
    try:
        pixmap = page.get_pixmap(dpi=render_dpi)
        try:
            image = pixmap.pil_image()
        finally:
            del pixmap  # free the raster before the (slow) OCR call
    except _LIBRARY_ERRORS as exc:
        raise CorruptFile(f"pdf page {page_no} cannot be rendered: {exc}") from exc
    result = ocr_engine.recognize(image)
    return PageText(
        page_no=page_no,
        text=result.text,
        source=PageSource.OCR,
        confidence=mean_confidence(result.words),
        blocks=lines_from_words(result.words),
    )


def _text_layer_blocks(page: pymupdf.Page, page_no: int = 0) -> tuple[TextBlock, ...]:
    try:
        raw_blocks = page.get_text("blocks")
    except _LIBRARY_ERRORS as exc:
        raise CorruptFile(f"pdf page {page_no or '?'} text blocks are unreadable: {exc}") from exc
    blocks: list[TextBlock] = []
    for x0, y0, x1, y1, block_text, _block_no, block_type in raw_blocks:
        if block_type != 0 or not block_text.strip():  # type 1 = image block
            continue
        blocks.append(
            TextBlock(
                text=block_text,
                bbox=(float(x0), float(y0), float(x1), float(y1)),
                confidence=1.0,
            )
        )
    return tuple(blocks)
