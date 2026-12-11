"""Unit tests for the PDF reader: text layer, OCR routing, typed errors."""

import io
import sys
from pathlib import Path

import pymupdf
import pytest
from PIL import Image, ImageDraw

from docintel.core.errors import (
    CorruptFile,
    EmptyDocument,
    PageLimitExceeded,
    PasswordProtected,
)
from docintel.processing.pdf import iter_pdf_pages
from docintel.processing.types import OcrResult, PageSource, Word

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"


class FakeOcrEngine:
    """Fixed output; records the size of every image it is asked to read."""

    def __init__(self) -> None:
        self.calls: list[tuple[int, int]] = []

    def recognize(self, image: Image.Image) -> OcrResult:
        self.calls.append(image.size)
        return OcrResult(
            text="ocr rendered text for the page",
            words=(
                Word("ocr", 0.9, (0.0, 0.0, 10.0, 10.0)),
                Word("page", 1.0, (12.0, 0.0, 22.0, 10.0)),
            ),
        )


def test_digital_pdf_yields_text_layer_pages() -> None:
    engine = FakeOcrEngine()
    pages = list(iter_pdf_pages(FIXTURES / "digital.pdf", ocr_engine=engine))
    assert [page.page_no for page in pages] == [1, 2]
    assert all(page.source is PageSource.TEXT_LAYER for page in pages)
    assert pages[0].confidence == 1.0
    assert "INVOICE digital sample page 1" in pages[0].text
    assert pages[0].blocks
    assert engine.calls == []  # no OCR for pages with a text layer


def test_scanned_pdf_routes_page_to_ocr() -> None:
    engine = FakeOcrEngine()
    pages = list(iter_pdf_pages(FIXTURES / "scanned.pdf", ocr_engine=engine))
    assert len(pages) == 1
    page = pages[0]
    assert page.source is PageSource.OCR
    assert page.text == "ocr rendered text for the page"
    assert page.confidence == pytest.approx(0.95)
    assert [block.text for block in page.blocks] == ["ocr page"]
    assert len(engine.calls) == 1


def test_encrypted_pdf_raises_password_protected() -> None:
    with pytest.raises(PasswordProtected):
        list(iter_pdf_pages(FIXTURES / "encrypted.pdf", ocr_engine=FakeOcrEngine()))


def test_empty_pdf_raises_empty_document() -> None:
    with pytest.raises(EmptyDocument):
        list(iter_pdf_pages(FIXTURES / "empty.pdf", ocr_engine=FakeOcrEngine()))


def test_truncated_pdf_raises_corrupt_file() -> None:
    with pytest.raises(CorruptFile):
        list(iter_pdf_pages(FIXTURES / "truncated.pdf", ocr_engine=FakeOcrEngine()))


def test_zero_byte_pdf_raises_corrupt_file() -> None:
    with pytest.raises(CorruptFile):
        list(iter_pdf_pages(FIXTURES / "zero_byte.pdf", ocr_engine=FakeOcrEngine()))


def test_fake_executable_named_pdf_raises_corrupt_file() -> None:
    with pytest.raises(CorruptFile):
        list(iter_pdf_pages(FIXTURES / "fake_executable.pdf", ocr_engine=FakeOcrEngine()))


def test_page_limit_exceeded() -> None:
    with pytest.raises(PageLimitExceeded):
        list(iter_pdf_pages(FIXTURES / "digital.pdf", ocr_engine=FakeOcrEngine(), max_pages=1))


def test_iteration_can_stop_early() -> None:
    iterator = iter_pdf_pages(FIXTURES / "digital.pdf", ocr_engine=FakeOcrEngine())
    first = next(iterator)
    assert first.page_no == 1
    iterator.close()  # closes the document without reading the remaining pages


def _build_long_pdf(path: Path, pages: int) -> None:
    """Synthetic scanned-style PDF: every page is one small image."""
    image = Image.new("L", (300, 200), 255)
    ImageDraw.Draw(image).text((10, 10), "scan", fill=0)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    doc = pymupdf.open()
    for _ in range(pages):
        page = doc.new_page(width=300, height=200)
        page.insert_image(pymupdf.Rect(0, 0, 300, 200), stream=buffer.getvalue())
    doc.save(path, deflate=True)
    doc.close()


def _peak_rss_mb() -> float:
    """Peak resident set size of this process in MiB (Windows and POSIX)."""
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes

        class ProcessMemoryCounters(ctypes.Structure):
            _fields_ = [
                ("cb", wintypes.DWORD),
                ("PageFaultCount", wintypes.DWORD),
                ("PeakWorkingSetSize", ctypes.c_size_t),
                ("WorkingSetSize", ctypes.c_size_t),
                ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                ("PagefileUsage", ctypes.c_size_t),
                ("PeakPagefileUsage", ctypes.c_size_t),
            ]

        counters = ProcessMemoryCounters()
        counters.cb = ctypes.sizeof(counters)
        psapi = ctypes.WinDLL("psapi", use_last_error=True)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        psapi.GetProcessMemoryInfo.argtypes = [
            wintypes.HANDLE,
            ctypes.POINTER(ProcessMemoryCounters),
            wintypes.DWORD,
        ]
        psapi.GetProcessMemoryInfo.restype = wintypes.BOOL
        kernel32.GetCurrentProcess.restype = wintypes.HANDLE
        handle = kernel32.GetCurrentProcess()
        if not psapi.GetProcessMemoryInfo(handle, ctypes.byref(counters), counters.cb):
            raise OSError(f"GetProcessMemoryInfo failed: {ctypes.get_last_error()}")
        return counters.PeakWorkingSetSize / (1024 * 1024)
    import resource

    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return peak / 1024 if sys.platform != "darwin" else peak / (1024 * 1024)


@pytest.mark.slow
def test_three_hundred_page_pdf_processes_with_flat_memory(tmp_path: Path) -> None:
    path = tmp_path / "long.pdf"
    _build_long_pdf(path, pages=300)
    baseline = _peak_rss_mb()
    engine = FakeOcrEngine()
    count = sum(1 for _ in iter_pdf_pages(path, ocr_engine=engine))
    peak = _peak_rss_mb()
    print(f"peak RSS {peak:.1f} MiB, baseline {baseline:.1f} MiB")
    assert baseline > 0  # the measurement itself must work
    assert count == 300
    assert len(engine.calls) == 300
    assert peak - baseline < 200  # pages must not accumulate in memory
