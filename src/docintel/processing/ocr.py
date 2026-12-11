"""OCR engine contract, the Tesseract implementation, registry and disk cache.

Engine implementations (PaddleOCR/docTR arrive in T06) only need to satisfy
:class:`OcrEngine`; callers never see engine-specific types.
"""

import hashlib
import json
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any, Final, Protocol, runtime_checkable

import pytesseract
from PIL import Image

from docintel.core.errors import DocIntelError, ValidationError
from docintel.processing.types import OcrResult, TextBlock, Word


@runtime_checkable
class OcrEngine(Protocol):
    """The single method every OCR engine implements."""

    def recognize(self, image: Image.Image) -> OcrResult: ...


def mean_confidence(words: Sequence[Word]) -> float:
    """Average word confidence in ``[0, 1]``; ``0.0`` when there are no words."""
    if not words:
        return 0.0
    return sum(word.confidence for word in words) / len(words)


def lines_from_words(words: Sequence[Word]) -> tuple[TextBlock, ...]:
    """Group words into lines by vertical position, preserving reading order."""
    lines: list[list[Word]] = []
    tops: list[float] = []
    heights: list[float] = []
    for word in sorted(words, key=lambda w: (w.bbox[1], w.bbox[0])):
        top = word.bbox[1]
        height = max(word.bbox[3] - top, 1.0)
        for index, line in enumerate(lines):
            if abs(top - tops[index]) <= max(height, heights[index]) / 2:
                line.append(word)
                heights[index] = max(heights[index], height)
                break
        else:
            lines.append([word])
            tops.append(top)
            heights.append(height)
    return tuple(
        TextBlock(
            text=" ".join(word.text for word in sorted(line, key=lambda w: w.bbox[0])),
            bbox=(
                min(word.bbox[0] for word in line),
                min(word.bbox[1] for word in line),
                max(word.bbox[2] for word in line),
                max(word.bbox[3] for word in line),
            ),
            confidence=mean_confidence(line),
        )
        for line in lines
    )


class TesseractOcrEngine:
    """Pytesseract-backed engine: one ``image_to_data`` pass per image."""

    def __init__(self, *, timeout_seconds: int = 60) -> None:
        self._timeout_seconds = timeout_seconds

    def recognize(self, image: Image.Image) -> OcrResult:
        try:
            data = pytesseract.image_to_data(
                image,
                output_type=pytesseract.Output.DICT,
                timeout=self._timeout_seconds,
            )
        except (RuntimeError, OSError) as exc:  # timeout or missing tesseract binary
            raise DocIntelError(f"tesseract failed: {exc}") from exc
        return _result_from_tesseract(data)


def _result_from_tesseract(data: dict[str, Any]) -> OcrResult:
    """Rebuild text lines and words from pytesseract's column-wise dict."""
    words: list[Word] = []
    lines: dict[tuple[int, int, int], list[tuple[float, str]]] = {}
    for index, raw_text in enumerate(data["text"]):
        text = str(raw_text).strip()
        confidence = float(data["conf"][index])
        if not text or confidence < 0:
            continue  # tesseract pads non-word slots with conf -1
        left = float(data["left"][index])
        top = float(data["top"][index])
        width = float(data["width"][index])
        height = float(data["height"][index])
        words.append(
            Word(
                text=text,
                confidence=confidence / 100.0,
                bbox=(left, top, left + width, top + height),
            )
        )
        key = (data["block_num"][index], data["par_num"][index], data["line_num"][index])
        lines.setdefault(key, []).append((left, text))
    text_lines = [
        " ".join(word for _left, word in sorted(line_words)) for line_words in lines.values()
    ]
    return OcrResult(text="\n".join(text_lines), words=tuple(words))


#: Engine factories; T06 registers PaddleOCR and docTR here.
_ENGINE_FACTORIES: Final[dict[str, Callable[[int], OcrEngine]]] = {
    "tesseract": lambda timeout: TesseractOcrEngine(timeout_seconds=timeout),
}


def create_engine(name: str, *, timeout_seconds: int) -> OcrEngine:
    """Build the OCR engine registered under ``name`` (from ``settings.ocr_engine``)."""
    factory = _ENGINE_FACTORIES.get(name)
    if factory is None:
        available = ", ".join(sorted(_ENGINE_FACTORIES))
        raise ValidationError(f"unknown OCR engine {name!r}; available: {available}")
    return factory(timeout_seconds)


class CachedOcrEngine:
    """Disk cache keyed by sha256 of the image bytes; reprocessing skips OCR."""

    def __init__(self, inner: OcrEngine, cache_dir: str | Path) -> None:
        self._inner = inner
        self._cache_dir = Path(cache_dir)

    def recognize(self, image: Image.Image) -> OcrResult:
        path = self._cache_dir / f"{_image_digest(image)}.json"
        cached = _load_cached(path)
        if cached is not None:
            return cached
        result = self._inner.recognize(image)
        _store_cached(path, result)  # best-effort: a full disk never fails OCR
        return result


def _image_digest(image: Image.Image) -> str:
    header = f"{image.mode}:{image.width}x{image.height}:".encode()
    return hashlib.sha256(header + image.tobytes()).hexdigest()


def _load_cached(path: Path) -> OcrResult | None:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        words = tuple(
            Word(
                text=str(entry[0]),
                confidence=float(entry[1]),
                bbox=(
                    float(entry[2][0]),
                    float(entry[2][1]),
                    float(entry[2][2]),
                    float(entry[2][3]),
                ),
            )
            for entry in payload["words"]
        )
        return OcrResult(text=str(payload["text"]), words=words)
    except (OSError, ValueError, KeyError, IndexError, TypeError):
        return None  # absent or corrupt entry: recompute


def _store_cached(path: Path, result: OcrResult) -> None:
    payload = {
        "text": result.text,
        "words": [[word.text, word.confidence, list(word.bbox)] for word in result.words],
    }
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(".tmp")
        temporary.write_text(json.dumps(payload), encoding="utf-8")
        temporary.replace(path)
    except OSError:
        pass  # best-effort cache
