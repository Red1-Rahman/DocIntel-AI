"""PDF page extraction: text layer when present, OCR when scanned.

Pages are yielded one at a time and the raster of each scanned page is
released right after OCR, so memory stays flat regardless of page count.
"""

from collections.abc import Generator
from pathlib import Path
from typing import Final

import pymupdf

from docintel.core.errors import (
    CorruptFile,
    EmptyDocument,
    PageLimitExceeded,
    PasswordProtected,
)
from docintel.processing.ocr import OcrEngine, lines_from_words, mean_confidence
from docintel.processing.types import PageSource, PageText, TextBlock

#: Pages with fewer extractable characters than this are treated as scanned.
MIN_TEXT_CHARS: Final = 25
#: Render resolution for OCR of scanned pages.
OCR_DPI: Final = 300


def iter_pdf_pages(
    path: str | Path,
    *,
    ocr_engine: OcrEngine,
    max_pages: int | None = None,
) -> Generator[PageText, None, None]:
    """Yield PDF pages lazily; library errors are mapped to typed errors.

    Raises:
        CorruptFile: bytes cannot be parsed as a PDF (includes zero-byte files).
        PasswordProtected: the document is encrypted.
        EmptyDocument: the document has zero pages.
        PageLimitExceeded: ``max_pages`` is set and the document is longer.
    """
    try:
        doc = pymupdf.open(path)
    except (RuntimeError, OSError) as exc:  # FileDataError/EmptyFileError are RuntimeError
        raise CorruptFile(f"cannot read pdf: {exc}") from exc
    try:
        if doc.needs_pass:
            raise PasswordProtected("pdf requires a password")
        if doc.page_count == 0:
            raise EmptyDocument("pdf has no pages")
        if max_pages is not None and doc.page_count > max_pages:
            raise PageLimitExceeded(f"pdf has {doc.page_count} pages, limit is {max_pages}")
        for index in range(doc.page_count):
            yield _read_page(doc, index, ocr_engine)
    finally:
        doc.close()


def _read_page(doc: pymupdf.Document, index: int, ocr_engine: OcrEngine) -> PageText:
    page = doc[index]
    text = page.get_text("text")
    if len(text.strip()) >= MIN_TEXT_CHARS:
        return PageText(
            page_no=index + 1,
            text=text,
            source=PageSource.TEXT_LAYER,
            confidence=1.0,
            blocks=_text_layer_blocks(page),
        )
    return _ocr_page(page, index + 1, ocr_engine)


def _ocr_page(page: pymupdf.Page, page_no: int, ocr_engine: OcrEngine) -> PageText:
    pixmap = page.get_pixmap(dpi=OCR_DPI)
    try:
        image = pixmap.pil_image()
    finally:
        del pixmap  # free the raster as soon as possible
    result = ocr_engine.recognize(image)
    return PageText(
        page_no=page_no,
        text=result.text,
        source=PageSource.OCR,
        confidence=mean_confidence(result.words),
        blocks=lines_from_words(result.words),
    )


def _text_layer_blocks(page: pymupdf.Page) -> tuple[TextBlock, ...]:
    blocks: list[TextBlock] = []
    for x0, y0, x1, y1, block_text, _block_no, block_type in page.get_text("blocks"):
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
