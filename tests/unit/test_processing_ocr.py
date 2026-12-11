"""Unit tests for the OCR engine contract and word-grouping helpers."""

from PIL import Image

from docintel.processing.ocr import OcrEngine, lines_from_words, mean_confidence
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
