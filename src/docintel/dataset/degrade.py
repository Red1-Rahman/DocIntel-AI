"""Deterministic scan-like degradations applied to rendered invoice pages."""

import random
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path

import numpy as np
import pymupdf
from PIL import Image, ImageFilter

from docintel.dataset.models import QualityTier
from docintel.dataset.pdf import PAGE_SIZE


@dataclass(frozen=True)
class DegradationPlan:
    dpi: int
    rotate: float
    blur: float
    noise: float
    perspective: float
    jpeg_quality: int | None


def build_plan(tier: QualityTier, rng: random.Random) -> DegradationPlan:
    """Map a quality tier to concrete, seeded image degradations."""

    if tier == "clean":
        return DegradationPlan(
            dpi=300, rotate=0.0, blur=0.0, noise=0.0, perspective=0.0, jpeg_quality=None
        )
    rotate = rng.choice((-5.0, -3.0, 3.0, 5.0))
    if tier == "degraded":
        return DegradationPlan(
            dpi=150,
            rotate=rotate,
            blur=rng.uniform(0.0, 0.8),
            noise=rng.uniform(2.0, 6.0),
            perspective=rng.uniform(0.0, 0.01),
            jpeg_quality=55,
        )
    return DegradationPlan(
        dpi=96,
        rotate=rotate,
        blur=rng.uniform(1.0, 1.8),
        noise=rng.uniform(8.0, 16.0),
        perspective=rng.uniform(0.02, 0.035),
        jpeg_quality=35,
    )


def rasterize(pdf_bytes: bytes, plan: DegradationPlan, rng: random.Random) -> list[Image.Image]:
    document = pymupdf.open(stream=pdf_bytes, filetype="pdf")
    try:
        images = []
        for number in range(document.page_count):
            page = document.load_page(number)
            pixmap = page.get_pixmap(dpi=plan.dpi)
            image = Image.frombytes("RGB", (pixmap.width, pixmap.height), pixmap.samples)
            images.append(_degrade(image, plan, rng))
        return images
    finally:
        document.close()


def images_to_pdf(images: list[Image.Image], *, title: str, quality: int = 55) -> bytes:
    """Wrap degraded page images into a PDF with no text layer, so OCR is required."""

    document = pymupdf.open()
    for image in images:
        buffer = BytesIO()
        image.convert("L").save(buffer, format="JPEG", quality=quality, optimize=False)
        page = document.new_page(width=PAGE_SIZE[0], height=PAGE_SIZE[1])
        page.insert_image(page.rect, stream=buffer.getvalue())
    document.set_metadata(
        {
            "title": title,
            "author": "DocIntel-AI",
            "creator": "DocIntel-AI",
            "producer": "DocIntel-AI",
            "creationDate": "D:20000101000000Z",
            "modDate": "D:20000101000000Z",
        }
    )
    out = BytesIO()
    document.save(out, deflate=True, no_new_id=True)
    document.close()
    return out.getvalue()


def save_image(image: Image.Image, path: Path, *, jpeg_quality: int | None) -> None:
    if jpeg_quality is None:
        image.save(path, format="PNG", optimize=False)
        return
    image.save(path, format="JPEG", quality=jpeg_quality, optimize=False, progressive=False)


def _degrade(image: Image.Image, plan: DegradationPlan, rng: random.Random) -> Image.Image:
    if plan.rotate:
        image = image.rotate(
            plan.rotate, resample=Image.Resampling.BICUBIC, expand=True, fillcolor=(255, 255, 255)
        )
    if plan.perspective:
        image = _perspective(image, plan.perspective, rng)
    if plan.blur:
        image = image.filter(ImageFilter.GaussianBlur(plan.blur))
    if plan.noise:
        image = _noise(image, plan.noise, rng)
    return image


def _perspective(image: Image.Image, amount: float, rng: random.Random) -> Image.Image:
    width, height = image.size
    dx = max(1, int(width * amount))
    dy = max(1, int(height * amount))
    quad = (
        float(rng.randint(0, dx)),
        float(rng.randint(0, dy)),
        float(width - rng.randint(0, dx)),
        float(rng.randint(0, dy)),
        float(width - rng.randint(0, dx)),
        float(height - rng.randint(0, dy)),
        float(rng.randint(0, dx)),
        float(height - rng.randint(0, dy)),
    )
    return image.transform(
        (width, height),
        Image.Transform.QUAD,
        quad,
        resample=Image.Resampling.BICUBIC,
        fillcolor=(255, 255, 255),
    )


def _noise(image: Image.Image, sigma: float, rng: random.Random) -> Image.Image:
    generator = np.random.default_rng(rng.randrange(1, 2**32))
    pixels = np.asarray(image).astype(np.int16)
    noise = generator.normal(0.0, sigma, pixels.shape)
    return Image.fromarray(np.clip(pixels + noise, 0, 255).astype(np.uint8), mode="RGB")
