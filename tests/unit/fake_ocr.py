"""Shared fake OCR engine for unit tests; no test ever calls a real engine."""

from PIL import Image

from docintel.processing.types import OcrResult, Word


class FakeOcrEngine:
    """Fixed output; records the size of every image it is asked to read."""

    def __init__(self, result: OcrResult | None = None) -> None:
        self.calls: list[tuple[int, int]] = []
        self._result = result or OcrResult(
            text="ocr rendered text for the page",
            words=(
                Word("ocr", 0.9, (0.0, 0.0, 10.0, 10.0)),
                Word("page", 1.0, (12.0, 0.0, 22.0, 10.0)),
            ),
        )

    def recognize(self, image: Image.Image) -> OcrResult:
        self.calls.append(image.size)
        return self._result
