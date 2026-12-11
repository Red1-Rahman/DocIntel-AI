"""OCR engine contract and word-grouping helpers.

Engine implementations (Tesseract now, PaddleOCR/docTR in T06) only need to
satisfy :class:`OcrEngine`; callers never see engine-specific types.
"""

from collections.abc import Sequence
from typing import Protocol, runtime_checkable

from PIL import Image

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
