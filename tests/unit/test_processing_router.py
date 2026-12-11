"""Unit tests for the router: dispatch, settings wiring, error containment."""

import logging
from pathlib import Path

import pytest
from PIL import Image

from docintel.core.config import Settings
from docintel.core.errors import (
    DocIntelError,
    ErrorCode,
    PageLimitExceeded,
    PasswordProtected,
    ResourceNotFound,
    UnsupportedFileType,
)
from docintel.ingestion.sniff import DocType
from docintel.processing import ocr, router
from docintel.processing.router import PagePipeline, TablePipeline, route
from docintel.processing.types import OcrResult, PageSource

from .fake_ocr import FakeOcrEngine

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"


def test_route_pdf_returns_lazy_page_pipeline() -> None:
    engine = FakeOcrEngine()
    pipeline = route(FIXTURES / "digital.pdf", ocr_engine=engine)
    assert isinstance(pipeline, PagePipeline)
    assert pipeline.doc_type is DocType.PDF
    pages = list(pipeline.pages)
    assert [page.page_no for page in pages] == [1, 2]
    assert engine.calls == []  # text-layer pages never reach OCR


def test_route_scanned_pdf_ocrs_through_injected_engine() -> None:
    engine = FakeOcrEngine()
    pipeline = route(FIXTURES / "scanned.pdf", ocr_engine=engine)
    pages = list(pipeline.pages)
    assert len(pages) == 1
    assert pages[0].source is PageSource.OCR
    assert len(engine.calls) == 1


def test_route_image_returns_page_pipeline() -> None:
    pipeline = route(FIXTURES / "rotated.png", ocr_engine=FakeOcrEngine())
    assert isinstance(pipeline, PagePipeline)
    assert pipeline.doc_type is DocType.PNG
    assert len(list(pipeline.pages)) == 1


def test_route_tabular_returns_table_pipeline_without_an_engine() -> None:
    # no engine injected: spreadsheets must never construct one
    pipeline = route(FIXTURES / "multi_sheet.xlsx")
    assert isinstance(pipeline, TablePipeline)
    assert pipeline.doc_type is DocType.XLSX
    assert [table.sheet_name for table in pipeline.tables.tables] == [
        "Invoice",
        "Items",
        "Merged",
    ]


def test_route_rejects_unsupported_file(tmp_path: Path) -> None:
    path = tmp_path / "notes.txt"
    path.write_text("just text", encoding="utf-8")
    with pytest.raises(UnsupportedFileType, match="not supported"):
        route(path)


def test_route_maps_missing_file_to_resource_not_found(tmp_path: Path) -> None:
    with pytest.raises(ResourceNotFound):
        route(tmp_path / "gone.pdf")


def test_route_passes_known_reader_errors_through() -> None:
    pipeline = route(FIXTURES / "encrypted.pdf", ocr_engine=FakeOcrEngine())
    with pytest.raises(PasswordProtected):  # raised while pages are consumed
        list(pipeline.pages)


def test_route_contains_unknown_errors_as_internal_error(
    caplog: pytest.LogCaptureFixture,
) -> None:
    class ExplodingEngine:
        def recognize(self, image: Image.Image) -> OcrResult:
            raise ValueError("boom")

    pipeline = route(FIXTURES / "scanned.pdf", ocr_engine=ExplodingEngine())
    with caplog.at_level(logging.ERROR), pytest.raises(DocIntelError) as excinfo:
        list(pipeline.pages)
    assert excinfo.value.code is ErrorCode.INTERNAL_ERROR
    failure = next(record for record in caplog.records if "failed" in record.message)
    assert failure.exc_info is not None  # the traceback was logged


def test_route_wires_settings_max_pages(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(router, "get_settings", lambda: Settings(max_pages=1))
    pipeline = route(FIXTURES / "digital.pdf", ocr_engine=FakeOcrEngine())
    with pytest.raises(PageLimitExceeded):
        list(pipeline.pages)


def test_route_wraps_default_engine_with_cache(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    fake = FakeOcrEngine()
    monkeypatch.setattr(router, "get_settings", lambda: Settings(ocr_cache_dir=str(tmp_path)))
    monkeypatch.setattr(router, "create_engine", lambda *_a, **_kw: fake)
    pipeline = route(FIXTURES / "scanned.pdf")  # no injection: registry + cache path
    pages = list(pipeline.pages)
    assert len(pages) == 1
    assert len(fake.calls) == 1
    assert len(list(tmp_path.glob("*.json"))) == 1  # OCR output was cached


def test_route_separates_cache_namespaces_for_registered_engines(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    calls: list[str] = []

    class UnkeyedEngine:
        def __init__(self, label: str) -> None:
            self.label = label

        def recognize(self, image: Image.Image) -> OcrResult:
            calls.append(self.label)
            return OcrResult(text=self.label, words=())

    monkeypatch.setitem(
        ocr._ENGINE_FACTORIES, "review-first", lambda _timeout: UnkeyedEngine("first")
    )
    monkeypatch.setitem(
        ocr._ENGINE_FACTORIES, "review-second", lambda _timeout: UnkeyedEngine("second")
    )
    settings = Settings(ocr_engine="review-first", ocr_cache_dir=str(tmp_path))
    monkeypatch.setattr(router, "get_settings", lambda: settings)

    first = route(FIXTURES / "scanned.pdf")
    assert isinstance(first, PagePipeline)
    first_page = next(iter(first.pages))
    settings = Settings(ocr_engine="review-second", ocr_cache_dir=str(tmp_path))
    second = route(FIXTURES / "scanned.pdf")
    assert isinstance(second, PagePipeline)
    second_page = next(iter(second.pages))

    assert first_page.text == "first"
    assert second_page.text == "second"
    assert calls == ["first", "second"]
    assert len(list(tmp_path.glob("*.json"))) == 2
