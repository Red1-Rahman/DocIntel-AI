"""Image page extraction: every image becomes an OCR page, one page per TIFF frame.

Frames are detached from the file handle one at a time and released right after
OCR, so memory stays flat no matter how many frames a TIFF has.
"""

import math
from collections.abc import Generator
from pathlib import Path
from typing import Final

from PIL import Image, ImageFilter, ImageOps

from docintel.core.config import get_settings
from docintel.core.errors import CorruptFile, PageLimitExceeded
from docintel.processing.ocr import OcrEngine, lines_from_words, mean_confidence
from docintel.processing.types import PageSource, PageText

#: Images whose short side is below this are upscaled before OCR.
MIN_OCR_SIDE: Final = 1000
#: Never upscale by more than this factor, so memory stays bounded.
MAX_UPSCALE: Final = 4.0
#: Grayscale standard deviation below this counts as low contrast.
LOW_CONTRAST_STDDEV: Final = 40.0
#: Errors Pillow raises while parsing hostile or broken image bytes.
#: (UnidentifiedImageError is an OSError subclass; DecompressionBombError is not.)
PIL_ERRORS: Final = (
    OSError,
    EOFError,
    SyntaxError,
    ValueError,
    Image.DecompressionBombError,
)


def iter_image_pages(
    path: str | Path,
    *,
    ocr_engine: OcrEngine,
    preprocess: bool = False,
    max_pages: int | None = None,
) -> Generator[PageText, None, None]:
    """Yield one OCR page per image; each TIFF frame counts as a page.

    Raises:
        CorruptFile: bytes cannot be parsed as an image, or declared pixels
            exceed ``settings.max_image_pixels``.
        PageLimitExceeded: ``max_pages`` is set and the image has more frames.
    """
    try:
        image = Image.open(path)
    except PIL_ERRORS as exc:
        raise CorruptFile(f"cannot read image: {exc}") from exc
    with image:
        try:
            # Not every format defines n_frames (JPEG does not); default to one.
            frames: int = getattr(image, "n_frames", 1)
        except PIL_ERRORS as exc:
            raise CorruptFile(f"cannot read image: {exc}") from exc
        if max_pages is not None and frames > max_pages:
            raise PageLimitExceeded(f"image has {frames} pages, limit is {max_pages}")
        max_pixels = get_settings().max_image_pixels
        for index in range(frames):
            try:
                image.seek(index)
                if image.width * image.height > max_pixels:
                    raise CorruptFile("image dimensions exceed the pixel limit")
                frame = ImageOps.exif_transpose(image.copy())
                if preprocess:
                    frame = preprocess_for_ocr(frame)
            except PIL_ERRORS as exc:
                raise CorruptFile(f"cannot read image: {exc}") from exc
            try:
                result = ocr_engine.recognize(frame)
            finally:
                frame.close()
            yield PageText(
                page_no=index + 1,
                text=result.text,
                source=PageSource.OCR,
                confidence=mean_confidence(result.words),
                blocks=lines_from_words(result.words),
            )


def preprocess_for_ocr(image: Image.Image) -> Image.Image:
    """Optional OCR preparation: grayscale, upscale, denoise, binarize flat pages.

    Deskew is deferred to the T06 OCR benchmark; this path is opt-in and its
    quality is measured there before it is ever enabled by default.
    """
    prepared = _grayscale_for_ocr(image)
    short_side = min(prepared.size)
    if 0 < short_side < MIN_OCR_SIDE:
        scale = min(MAX_UPSCALE, MIN_OCR_SIDE / short_side)
        width, height = prepared.size
        prepared = prepared.resize(
            (max(1, round(width * scale)), max(1, round(height * scale))),
            Image.Resampling.LANCZOS,
        )
    prepared = prepared.filter(ImageFilter.MedianFilter(size=3))
    if _is_low_contrast(prepared):
        prepared = prepared.point(_otsu_lut(_otsu_threshold(prepared.histogram())))
    return prepared


def _grayscale_for_ocr(image: Image.Image) -> Image.Image:
    if "A" in image.getbands() or "transparency" in image.info:
        with image.convert("RGBA") as rgba, Image.new("RGBA", image.size, "white") as background:
            composited = Image.alpha_composite(background, rgba)
            try:
                return composited.convert("L")
            finally:
                composited.close()

    if image.mode == "I" or image.mode == "F" or image.mode.startswith("I;16"):
        extrema = image.getextrema()
        if isinstance(extrema[0], tuple):
            return image.convert("L")
        low, high = extrema
        if high > low and math.isfinite(low) and math.isfinite(high):
            normalized = image.point(lambda value: (value - low) * 255 / (high - low) + 0.5)
            try:
                return normalized.convert("L")
            finally:
                normalized.close()
    return image.convert("L")


def _is_low_contrast(image: Image.Image) -> bool:
    histogram = image.histogram()
    total = sum(histogram)
    if total == 0:
        return True
    mean = sum(index * count for index, count in enumerate(histogram)) / total
    variance = sum(count * (index - mean) ** 2 for index, count in enumerate(histogram)) / total
    return math.sqrt(variance) < LOW_CONTRAST_STDDEV


def _otsu_threshold(histogram: list[int]) -> int:
    """Return the Otsu split point of a 256-bin histogram."""
    total = sum(histogram)
    if total == 0:
        return 0
    total_weighted = sum(index * count for index, count in enumerate(histogram))
    weight_background = 0
    sum_background = 0
    best_variance = 0.0
    threshold = 0
    for index, count in enumerate(histogram):
        weight_background += count
        if weight_background == 0:
            continue
        weight_foreground = total - weight_background
        if weight_foreground == 0:
            break
        sum_background += index * count
        mean_background = sum_background / weight_background
        mean_foreground = (total_weighted - sum_background) / weight_foreground
        variance = weight_background * weight_foreground * (mean_background - mean_foreground) ** 2
        if variance > best_variance:
            best_variance = variance
            threshold = index
    return threshold


def _otsu_lut(threshold: int) -> list[int]:
    return [0 if value <= threshold else 255 for value in range(256)]
