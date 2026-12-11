"""OCR engine contract, the Tesseract implementation, registry and disk cache.

Engine implementations (PaddleOCR/docTR arrive in T06) only need to satisfy
:class:`OcrEngine`; callers never see engine-specific types. New engines plug in
through :func:`register_engine`; heavy imports belong *inside* the factory so
importing this module never pulls in an engine that is not selected.
"""

import contextlib
import hashlib
import json
import logging
import math
import os
import re
import tempfile
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any, Final, Protocol, runtime_checkable

from PIL import Image

from docintel.core.errors import OcrError, OcrTimeout, ValidationError
from docintel.processing.types import OcrResult, TextBlock, Word

__all__ = [
    "CachedOcrEngine",
    "OcrEngine",
    "TesseractOcrEngine",
    "available_engines",
    "create_engine",
    "lines_from_words",
    "mean_confidence",
    "register_engine",
]

logger = logging.getLogger(__name__)

#: Bump when the cached payload layout or OCR post-processing changes; old entries become misses.
_CACHE_VERSION: Final = 1
_LANG_PATTERN: Final = re.compile(r"^[A-Za-z0-9_]+(\+[A-Za-z0-9_]+)*$")


@runtime_checkable
class OcrEngine(Protocol):
    """The single method every OCR engine implements.

    Engines may also expose a ``cache_key: str`` attribute that captures every
    setting affecting output (language, model version). :class:`CachedOcrEngine`
    uses it so results from different engines or settings never mix.
    """

    def recognize(self, image: Image.Image) -> OcrResult: ...


def mean_confidence(words: Sequence[Word]) -> float:
    """Average word confidence in ``[0, 1]``; ``0.0`` when there are no words."""
    if not words:
        return 0.0
    mean = math.fsum(word.confidence for word in words) / len(words)
    return min(1.0, max(0.0, mean))  # guard against 1-ulp float drift


def lines_from_words(words: Sequence[Word]) -> tuple[TextBlock, ...]:
    """Group words into lines by vertical position, preserving reading order.

    Known limitation: words are matched on their *top* edge, so a large word and a small
    baseline-aligned neighbour (e.g. a big "TOTAL" beside a small amount) can land on
    separate lines. Measure on real invoices (T06/T17) before changing the criterion.
    """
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
    """Pytesseract-backed engine: one ``image_to_data`` pass per image.

    Args:
        timeout_seconds: per-image wall-clock limit; must be positive (0 would
            mean "no limit" to pytesseract, which is never what a worker wants).
        lang: Tesseract language(s), e.g. ``"eng"`` or ``"eng+ben"``. ``None`` keeps
            Tesseract's default. Only ``[A-Za-z0-9_]`` joined by ``+`` is accepted.

    Tip: when several worker processes run OCR, set ``OMP_THREAD_LIMIT=1`` in their
    environment so Tesseract's OpenMP threads do not oversubscribe the CPU.
    """

    def __init__(self, *, timeout_seconds: int = 60, lang: str | None = None) -> None:
        if timeout_seconds <= 0:
            raise ValidationError(f"timeout_seconds must be positive, got {timeout_seconds!r}")
        if lang is not None and not _LANG_PATTERN.fullmatch(lang):
            raise ValidationError(f"invalid tesseract language spec {lang!r}")
        self._timeout_seconds = timeout_seconds
        self._lang = lang
        self.cache_key: str = f"tesseract|lang={lang or 'default'}"

    def recognize(self, image: Image.Image) -> OcrResult:
        import pytesseract

        options: dict[str, Any] = {}
        if self._lang is not None:  # keep the default call identical to the original
            options["lang"] = self._lang
        try:
            data = pytesseract.image_to_data(
                image,
                output_type=pytesseract.Output.DICT,
                timeout=self._timeout_seconds,
                **options,
            )
        except pytesseract.TesseractNotFoundError as exc:
            raise OcrError("tesseract binary not found") from exc
        except pytesseract.TesseractError as exc:
            raise OcrError(f"tesseract failed: {exc}") from exc
        except RuntimeError as exc:  # pytesseract raises a bare RuntimeError on timeout
            if "timeout" in str(exc).lower():
                raise OcrTimeout(f"tesseract exceeded {self._timeout_seconds}s") from exc
            raise OcrError(f"tesseract failed: {exc}") from exc
        except OSError as exc:
            raise OcrError(f"tesseract failed: {exc}") from exc
        return _result_from_tesseract(data)


def _result_from_tesseract(data: dict[str, Any]) -> OcrResult:
    """Rebuild text lines and words from pytesseract's column-wise dict."""
    words: list[Word] = []
    lines: dict[tuple[int, int, int], list[tuple[float, str]]] = {}
    for index, raw_text in enumerate(data["text"]):
        text = str(raw_text).strip()
        try:
            confidence = float(data["conf"][index])
        except (TypeError, ValueError):
            continue  # unparsable confidence: not a usable word
        if not text or not math.isfinite(confidence) or confidence < 0:
            continue  # tesseract pads non-word slots with conf -1
        left = float(data["left"][index])
        top = float(data["top"][index])
        width = max(float(data["width"][index]), 0.0)
        height = max(float(data["height"][index]), 0.0)
        words.append(
            Word(
                text=text,
                confidence=min(confidence / 100.0, 1.0),
                bbox=(left, top, left + width, top + height),
            )
        )
        key = (data["block_num"][index], data["par_num"][index], data["line_num"][index])
        lines.setdefault(key, []).append((left, text))
    text_lines = [
        " ".join(word for _left, word in sorted(line_words)) for line_words in lines.values()
    ]
    return OcrResult(text="\n".join(text_lines), words=tuple(words))


type EngineFactory = Callable[[int], OcrEngine]

#: Engine factories keyed by lower-case name; use :func:`register_engine` to add one.
_ENGINE_FACTORIES: Final[dict[str, EngineFactory]] = {
    "tesseract": lambda timeout: TesseractOcrEngine(timeout_seconds=timeout),
}


def register_engine(name: str, factory: EngineFactory, *, replace: bool = False) -> None:
    """Register ``factory(timeout_seconds) -> OcrEngine`` under ``name``.

    Raises:
        ValidationError: empty name, or the name exists and ``replace`` is false.
    """
    key = name.strip().casefold()
    if not key:
        raise ValidationError("engine name must not be empty")
    if key in _ENGINE_FACTORIES and not replace:
        raise ValidationError(f"OCR engine {key!r} is already registered")
    _ENGINE_FACTORIES[key] = factory


def available_engines() -> tuple[str, ...]:
    """Names accepted by :func:`create_engine`, sorted."""
    return tuple(sorted(_ENGINE_FACTORIES))


def create_engine(name: str, *, timeout_seconds: int) -> OcrEngine:
    """Build the OCR engine registered under ``name`` (from ``settings.ocr_engine``)."""
    factory = _ENGINE_FACTORIES.get(name.strip().casefold())
    if factory is None:
        available = ", ".join(sorted(_ENGINE_FACTORIES))
        raise ValidationError(f"unknown OCR engine {name!r}; available: {available}")
    return factory(timeout_seconds)


class CachedOcrEngine:
    """Disk cache keyed by the image bytes *and* the engine identity.

    Reprocessing a page skips OCR. The engine identity (``inner.cache_key`` or its
    class name, or an explicit ``namespace``) is part of the key, so switching
    ``OCR_ENGINE`` or the language never serves another engine's output, which would
    silently corrupt the T06 benchmark.
    """

    def __init__(
        self,
        inner: OcrEngine,
        cache_dir: str | Path,
        *,
        namespace: str | None = None,
    ) -> None:
        if not str(cache_dir).strip():
            raise ValidationError("cache_dir must not be empty")  # Path("") means "."
        self._inner = inner
        self._cache_dir = Path(cache_dir)
        self._namespace = namespace or str(
            getattr(inner, "cache_key", f"{type(inner).__module__}.{type(inner).__qualname__}")
        )

    def recognize(self, image: Image.Image) -> OcrResult:
        path = self._cache_dir / f"{_cache_key(image, self._namespace)}.json"
        cached = _load_cached(path)
        if cached is not None:
            return cached
        result = self._inner.recognize(image)
        _store_cached(path, result)  # best-effort: a full disk never fails OCR
        return result


def _image_digest(image: Image.Image) -> str:
    header = f"{image.mode}:{image.width}x{image.height}:".encode()
    palette = bytes(image.getpalette() or ()) if image.mode == "P" else b""
    with image.convert("RGBA") as rgba:
        visible_pixels = rgba.tobytes()
    return hashlib.sha256(header + image.tobytes() + palette + visible_pixels).hexdigest()


def _cache_key(image: Image.Image, namespace: str) -> str:
    return hashlib.sha256(
        f"v{_CACHE_VERSION}|{namespace}|{_image_digest(image)}".encode()
    ).hexdigest()


def _load_cached(path: Path) -> OcrResult | None:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        if payload.get("v", _CACHE_VERSION) != _CACHE_VERSION:
            return None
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
    except FileNotFoundError:
        return None  # plain cache miss
    except (OSError, ValueError, KeyError, IndexError, TypeError, AttributeError):
        logger.warning("discarding unreadable ocr cache entry", extra={"cache_entry": path.name})
        return None  # corrupt entry: recompute


def _store_cached(path: Path, result: OcrResult) -> None:
    payload = {
        "v": _CACHE_VERSION,
        "text": result.text,
        "words": [[word.text, word.confidence, list(word.bbox)] for word in result.words],
    }
    temporary: str | None = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        # Unique temp file per writer: concurrent workers must never share a temp path.
        with tempfile.NamedTemporaryFile(
            "w", encoding="utf-8", dir=path.parent, prefix=".ocr-", suffix=".tmp", delete=False
        ) as handle:
            temporary = handle.name
            json.dump(payload, handle, allow_nan=False)
        os.replace(temporary, path)  # atomic: readers see the old or the new file, never half
        temporary = None
    except (OSError, ValueError):
        logger.warning("ocr cache write failed", extra={"cache_entry": path.name})
    finally:
        if temporary is not None:
            with contextlib.suppress(OSError):
                os.unlink(temporary)
