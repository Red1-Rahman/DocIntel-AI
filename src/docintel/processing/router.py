"""Route accepted files to the right reader and contain processing failures.

Known problems raise their typed :class:`DocIntelError` subclass so the worker
can copy ``.code`` onto the document; anything unexpected is logged with a
traceback and re-raised as ``DocIntelError`` (``internal_error``), so the worker
never sees a raw library exception and never crashes.
"""

import logging
from collections.abc import Generator
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from docintel.core.config import Settings, get_settings
from docintel.core.errors import (
    DocIntelError,
    ResourceNotFound,
    UnsupportedFileType,
)
from docintel.ingestion.sniff import SAMPLE_BYTES, DocType, detect_type
from docintel.processing.image import iter_image_pages
from docintel.processing.ocr import CachedOcrEngine, OcrEngine, create_engine
from docintel.processing.pdf import iter_pdf_pages
from docintel.processing.tabular import read_tabular
from docintel.processing.types import PageText, TabularDocument

logger = logging.getLogger(__name__)

_IMAGE_TYPES: Final = frozenset({DocType.PNG, DocType.JPEG, DocType.TIFF})
_TABULAR_TYPES: Final = frozenset({DocType.XLSX, DocType.XLS, DocType.CSV})


@dataclass(frozen=True, slots=True)
class PagePipeline:
    """A routed non-tabular document: pages are read lazily, one at a time."""

    doc_type: DocType
    pages: Generator[PageText, None, None]


@dataclass(frozen=True, slots=True)
class TablePipeline:
    """A routed spreadsheet: tables are materialised up front."""

    doc_type: DocType
    tables: TabularDocument


Pipeline = PagePipeline | TablePipeline


def route(
    path: str | Path,
    *,
    ocr_engine: OcrEngine | None = None,
    preprocess: bool = False,
) -> Pipeline:
    """Route a file by its sniffed magic bytes to the PDF, image or table path.

    An injected ``ocr_engine`` bypasses the registry and the OCR cache (tests
    and benchmarks never touch disk or a real engine).
    """
    source = Path(path)
    cfg = get_settings()
    try:
        doc_type = detect_type(_read_sample(source), source.name)
        if doc_type is DocType.PDF:
            pages = iter_pdf_pages(
                source,
                ocr_engine=_engine(ocr_engine, cfg),
                max_pages=cfg.max_pages,
            )
            return PagePipeline(doc_type, _contain(pages))
        if doc_type in _IMAGE_TYPES:
            pages = iter_image_pages(
                source,
                ocr_engine=_engine(ocr_engine, cfg),
                preprocess=preprocess,
                max_pages=cfg.max_pages,
            )
            return PagePipeline(doc_type, _contain(pages))
        if doc_type in _TABULAR_TYPES:
            return TablePipeline(doc_type, read_tabular(source, doc_type))
        raise UnsupportedFileType(f"{doc_type} is not a processable document type")
    except DocIntelError:
        raise
    except FileNotFoundError as exc:
        raise ResourceNotFound(f"file not found: {source.name}") from exc
    except Exception as exc:
        logger.exception("routing failed for %s", source)
        raise DocIntelError(f"routing failed for {source.name}") from exc


def _engine(injected: OcrEngine | None, cfg: Settings) -> OcrEngine:
    if injected is not None:
        return injected
    raw = create_engine(cfg.ocr_engine, timeout_seconds=cfg.ocr_timeout_seconds)
    namespace = getattr(raw, "cache_key", None)
    if namespace is None:
        namespace = cfg.ocr_engine.strip().casefold()
    return CachedOcrEngine(raw, cfg.ocr_cache_dir, namespace=namespace)


def _read_sample(path: Path) -> bytes:
    with path.open("rb") as handle:
        return handle.read(SAMPLE_BYTES)


def _contain(
    pages: Generator[PageText, None, None],
) -> Generator[PageText, None, None]:
    """Type unknown failures raised while lazily consuming pages."""
    try:
        yield from pages
    except DocIntelError:
        raise
    except Exception as exc:
        logger.exception("page processing failed")
        raise DocIntelError("page processing failed") from exc
