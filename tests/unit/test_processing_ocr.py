"""Unit tests for the OCR engine contract, word grouping, Tesseract mapping and cache."""

import subprocess
import sys
from pathlib import Path

import pytesseract
import pytest
from PIL import Image

from docintel.core.errors import DocIntelError, ErrorCode, ValidationError
from docintel.processing.ocr import (
    CachedOcrEngine,
    OcrEngine,
    TesseractOcrEngine,
    create_engine,
    lines_from_words,
    mean_confidence,
)
from docintel.processing.types import OcrResult, Word


def word(text: str, top: float, left: float = 0.0, confidence: float = 1.0) -> Word:
    """Build a word whose bbox starts at (left, top) and is 10x20 px."""
    return Word(text=text, confidence=confidence, bbox=(left, top, left + 10, top + 20))


class FakeEngine:
    """Structural stand-in used wherever a real engine is not required."""

    def recognize(self, image: Image.Image) -> OcrResult:
        return OcrResult(text="", words=())


def test_fake_engine_satisfies_protocol() -> None:
    engine: OcrEngine = FakeEngine()
    assert isinstance(engine, OcrEngine)


def test_mean_confidence_empty_returns_zero() -> None:
    assert mean_confidence([]) == 0.0


def test_mean_confidence_averages_words() -> None:
    words = [word("a", 0, confidence=0.5), word("b", 0, confidence=1.0)]
    assert mean_confidence(words) == 0.75


def test_lines_from_words_empty_returns_empty() -> None:
    assert lines_from_words([]) == ()


def test_lines_from_words_merges_words_on_same_line() -> None:
    blocks = lines_from_words(
        [word("hello", 10, left=0, confidence=0.8), word("world", 12, left=20, confidence=1.0)]
    )
    assert len(blocks) == 1
    assert blocks[0].text == "hello world"
    assert blocks[0].bbox == (0.0, 10.0, 30.0, 32.0)
    assert blocks[0].confidence == 0.9


def test_lines_from_words_keeps_separate_lines_in_reading_order() -> None:
    blocks = lines_from_words([word("second", 60), word("first", 10)])
    assert [block.text for block in blocks] == ["first", "second"]


def test_lines_from_words_sorts_words_left_to_right() -> None:
    blocks = lines_from_words([word("world", 10, left=20), word("hello", 10, left=0)])
    assert blocks[0].text == "hello world"


class CountingEngine:
    """Inner engine that counts calls and returns a fixed result."""

    def __init__(self) -> None:
        self.calls = 0

    def recognize(self, image: Image.Image) -> OcrResult:
        self.calls += 1
        return OcrResult(
            text="counted",
            words=(Word("counted", 0.5, (0.0, 0.0, 5.0, 5.0)),),
        )


def _tesseract_data() -> dict[str, list[str]]:
    return {
        "text": ["Invoice", "", "Total", "12.50", "", "95.5"],
        "conf": ["96", "-1", "88", "-1", "-1", "70.5"],
        "left": [10, 0, 10, 60, 0, 60],
        "top": [20, 0, 50, 50, 0, 50],
        "width": [40, 0, 35, 30, 0, 30],
        "height": [12, 0, 12, 12, 0, 12],
        "block_num": [1, 1, 1, 1, 1, 1],
        "par_num": [1, 1, 1, 1, 1, 1],
        "line_num": [1, 1, 2, 2, 2, 2],
    }


def test_tesseract_engine_builds_text_and_words(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, object] = {}

    def fake_image_to_data(
        _image: Image.Image, *, output_type: object = None, timeout: int = 0
    ) -> dict[str, list[str]]:
        captured["timeout"] = timeout
        return _tesseract_data()

    monkeypatch.setattr(pytesseract, "image_to_data", fake_image_to_data)
    engine = TesseractOcrEngine(timeout_seconds=7)
    result = engine.recognize(Image.new("L", (100, 100), 255))
    assert result.text == "Invoice\nTotal 95.5"
    assert [item.text for item in result.words] == ["Invoice", "Total", "95.5"]
    assert result.words[0].confidence == pytest.approx(0.96)
    assert result.words[2].confidence == pytest.approx(0.705)
    assert result.words[0].bbox == (10.0, 20.0, 50.0, 32.0)
    assert captured["timeout"] == 7


def test_tesseract_engine_maps_failures_to_typed_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def boom(*_args: object, **_kwargs: object) -> dict[str, list[str]]:
        raise RuntimeError("Tesseract process timeout")

    monkeypatch.setattr(pytesseract, "image_to_data", boom)
    with pytest.raises(DocIntelError, match="tesseract exceeded") as excinfo:
        TesseractOcrEngine().recognize(Image.new("L", (10, 10)))
    assert excinfo.value.code is ErrorCode.INTERNAL_ERROR


def test_create_engine_builds_tesseract_and_rejects_unknown() -> None:
    assert isinstance(create_engine("tesseract", timeout_seconds=5), TesseractOcrEngine)
    with pytest.raises(ValidationError, match="unknown OCR engine"):
        create_engine("doctr", timeout_seconds=5)


def test_cached_engine_reuses_ocr_across_instances(tmp_path: Path) -> None:
    first_inner = CountingEngine()
    image = Image.new("L", (4, 4), 10)
    CachedOcrEngine(first_inner, tmp_path).recognize(image)
    second_inner = CountingEngine()
    result = CachedOcrEngine(second_inner, tmp_path).recognize(image)
    assert result.text == "counted"
    assert first_inner.calls == 1
    assert second_inner.calls == 0  # a fresh instance reads the disk entry
    assert len(list(tmp_path.glob("*.json"))) == 1


def test_cached_engine_misses_for_different_pixels(tmp_path: Path) -> None:
    inner = CountingEngine()
    engine = CachedOcrEngine(inner, tmp_path)
    engine.recognize(Image.new("L", (4, 4), 10))
    engine.recognize(Image.new("L", (4, 4), 200))
    engine.recognize(Image.new("L", (5, 4), 10))
    assert inner.calls == 3


def test_cached_engine_digest_includes_palette_transparency(tmp_path: Path) -> None:
    inner = CountingEngine()
    engine = CachedOcrEngine(inner, tmp_path)
    transparent = Image.new("P", (1, 1), 0)
    opaque = Image.new("P", (1, 1), 0)
    palette = [0] * 768
    palette[:3] = [255, 0, 0]
    transparent.putpalette(palette)
    opaque.putpalette(palette)
    transparent.info["transparency"] = 0

    engine.recognize(transparent)
    engine.recognize(opaque)

    assert inner.calls == 2


def test_importing_ocr_helpers_does_not_import_pytesseract() -> None:
    code = (
        "import sys; from docintel.processing.ocr import lines_from_words; "
        "assert 'pytesseract' not in sys.modules"
    )
    subprocess.run(  # noqa: S603 - fixed code; no untrusted shell input
        [sys.executable, "-c", code],
        check=True,
        cwd=Path(__file__).resolve().parents[2],
    )


def test_cached_engine_survives_corrupt_cache_entry(tmp_path: Path) -> None:
    inner = CountingEngine()
    engine = CachedOcrEngine(inner, tmp_path)
    image = Image.new("L", (4, 4), 10)
    engine.recognize(image)
    next(tmp_path.glob("*.json")).write_text("{not json", encoding="utf-8")
    engine.recognize(image)
    assert inner.calls == 2  # corrupt entry falls back to recomputing


def test_cached_engine_survives_unwritable_cache(tmp_path: Path) -> None:
    blocker = tmp_path / "blocker"
    blocker.write_text("file, not a directory", encoding="utf-8")
    engine = CachedOcrEngine(CountingEngine(), blocker)
    result = engine.recognize(Image.new("L", (4, 4), 10))
    assert result.text == "counted"  # cache writes are best-effort
