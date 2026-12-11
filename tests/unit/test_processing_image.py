"""Unit tests for the image reader: PNG, EXIF rotation, TIFF frames, bombs."""

import struct
from pathlib import Path

import pytest
from PIL import Image

from docintel.core.config import Settings
from docintel.core.errors import CorruptFile, PageLimitExceeded
from docintel.processing import image as image_module
from docintel.processing.image import iter_image_pages, preprocess_for_ocr
from docintel.processing.types import OcrResult, PageSource

from .fake_ocr import FakeOcrEngine

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"


def test_png_yields_single_ocr_page() -> None:
    engine = FakeOcrEngine()
    pages = list(iter_image_pages(FIXTURES / "rotated.png", ocr_engine=engine))
    assert len(pages) == 1
    assert pages[0].page_no == 1
    assert pages[0].source is PageSource.OCR
    assert pages[0].text == "ocr rendered text for the page"
    assert len(engine.calls) == 1


def test_rotated_png_applies_exif_orientation() -> None:
    engine = FakeOcrEngine()
    list(iter_image_pages(FIXTURES / "rotated.png", ocr_engine=engine))
    # stored 400x200 with orientation 6 -> displayed 200x400
    assert engine.calls == [(200, 400)]


def test_three_frame_tiff_yields_three_pages() -> None:
    engine = FakeOcrEngine()
    pages = list(iter_image_pages(FIXTURES / "three_frame.tiff", ocr_engine=engine))
    assert [page.page_no for page in pages] == [1, 2, 3]
    assert all(page.source is PageSource.OCR for page in pages)
    assert engine.calls == [(320, 240)] * 3


def test_one_pixel_image_processes() -> None:
    engine = FakeOcrEngine()
    pages = list(iter_image_pages(FIXTURES / "one_pixel.png", ocr_engine=engine))
    assert len(pages) == 1
    assert engine.calls == [(1, 1)]


def test_zero_byte_image_raises_corrupt_file(tmp_path: Path) -> None:
    empty = tmp_path / "empty.png"
    empty.write_bytes(b"")
    with pytest.raises(CorruptFile):
        list(iter_image_pages(empty, ocr_engine=FakeOcrEngine()))


def test_truncated_image_raises_corrupt_file() -> None:
    with pytest.raises(CorruptFile):
        list(iter_image_pages(FIXTURES / "truncated.png", ocr_engine=FakeOcrEngine()))


def test_huge_dimension_image_raises_corrupt_file() -> None:
    with pytest.raises(CorruptFile):
        list(iter_image_pages(FIXTURES / "huge_dimension.png", ocr_engine=FakeOcrEngine()))


def test_image_over_pixel_limit_raises_corrupt_file(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = Settings(max_image_pixels=10_000)  # rotated.png is 400x200
    monkeypatch.setattr(image_module, "get_settings", lambda: settings)
    with pytest.raises(CorruptFile, match="pixel limit"):
        list(iter_image_pages(FIXTURES / "rotated.png", ocr_engine=FakeOcrEngine()))


def test_page_limit_exceeded_for_tiff_frames() -> None:
    with pytest.raises(PageLimitExceeded):
        list(
            iter_image_pages(FIXTURES / "three_frame.tiff", ocr_engine=FakeOcrEngine(), max_pages=2)
        )


def test_preprocess_scales_small_images_before_ocr() -> None:
    engine = FakeOcrEngine()
    list(iter_image_pages(FIXTURES / "one_pixel.png", ocr_engine=engine, preprocess=True))
    assert engine.calls == [(4, 4)]  # MAX_UPSCALE caps 1 px -> 4 px


def test_preprocess_binarizes_low_contrast_input() -> None:
    image = Image.new("L", (60, 60), 120)
    for x in range(10):  # dark 10x10 "ink" block on a flat gray background
        for y in range(10):
            image.putpixel((x, y), 10)
    processed = preprocess_for_ocr(image)
    assert processed.mode == "L"
    assert processed.getextrema() == (0, 255)
    colors = processed.getcolors(maxcolors=256)
    assert colors is not None
    assert {value for _count, value in colors} <= {0, 255}


def test_preprocess_composites_transparency_before_ocr(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    class CapturingEngine:
        def __init__(self) -> None:
            self.images: list[Image.Image] = []

        def recognize(self, image: Image.Image) -> OcrResult:
            self.images.append(image.copy())
            return OcrResult(text="", words=())

    monkeypatch.setattr(image_module, "MIN_OCR_SIDE", 1)
    path = tmp_path / "transparent.png"
    Image.new("RGBA", (60, 60), (0, 0, 0, 0)).save(path)
    engine = CapturingEngine()

    list(iter_image_pages(path, ocr_engine=engine, preprocess=True))

    assert len(engine.images) == 1
    assert engine.images[0].mode == "L"
    assert engine.images[0].getextrema() == (255, 255)


def test_preprocess_normalizes_high_bit_grayscale(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(image_module, "MIN_OCR_SIDE", 1)
    left = struct.pack("<10H", *([10_000] * 10))
    right = struct.pack("<10H", *([20_000] * 10))
    image = Image.frombytes("I;16", (20, 20), (left + right) * 20)

    processed = preprocess_for_ocr(image)

    assert processed.mode == "L"
    assert processed.getextrema() == (0, 255)


def test_preprocess_keeps_opaque_eight_bit_grayscale_conversion(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(image_module, "MIN_OCR_SIDE", 1)
    monkeypatch.setattr(image_module, "_is_low_contrast", lambda _image: False)
    image = Image.new("RGB", (10, 10), (40, 100, 180))

    processed = preprocess_for_ocr(image)

    assert processed.getpixel((5, 5)) == image.convert("L").getpixel((5, 5))
