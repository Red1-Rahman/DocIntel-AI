"""Regenerate the tiny fixture files under ``tests/fixtures/``.

Run from the repo root: ``uv run python tests/fixtures/generate_fixtures.py``
Every committed fixture stays well under 200 KB.
"""

import io
from pathlib import Path

import pymupdf
from PIL import Image, ImageDraw, ImageFont

FIXTURES_DIR = Path(__file__).resolve().parent
#: Password of the encrypted fixture; a test value, not a secret.
ENCRYPTED_PASSWORD = "test-password"  # noqa: S105 - fixture password


def make_digital_pdf(path: Path) -> None:
    """Two-page PDF with a real text layer on both pages."""
    doc = pymupdf.open()
    for page_no in (1, 2):
        page = doc.new_page()
        page.insert_text((72, 72), f"INVOICE digital sample page {page_no}.")
        page.insert_text((72, 100), "Supplier: ACME Corp; Total: 1234.56; ")
    doc.save(path)
    doc.close()


def make_scanned_pdf(path: Path) -> None:
    """One-page PDF that is only an image, so it must go through OCR."""
    image = Image.new("L", (800, 600), 255)
    draw = ImageDraw.Draw(image)
    font = ImageFont.load_default(size=40)
    draw.text((40, 40), "SCANNED INVOICE 98765", fill=0, font=font)
    draw.text((40, 120), "Supplier: Globex; Total: 99.00", fill=0, font=font)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    doc = pymupdf.open()
    page = doc.new_page(width=800, height=600)
    page.insert_image(pymupdf.Rect(0, 0, 800, 600), stream=buffer.getvalue())
    doc.save(path, deflate=True)
    doc.close()


def make_empty_pdf(path: Path) -> None:
    """Valid PDF structure with zero pages (PyMuPDF refuses to save these)."""
    header = b"%PDF-1.4\n"
    catalog = b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n"
    pages = b"2 0 obj\n<< /Type /Pages /Kids [] /Count 0 >>\nendobj\n"
    body = header + catalog + pages
    catalog_offset = len(header)
    pages_offset = catalog_offset + len(catalog)
    xref_offset = len(body)
    xref = (
        b"xref\n0 3\n0000000000 65535 f \n"
        + f"{catalog_offset:010d} 00000 n \n".encode()
        + f"{pages_offset:010d} 00000 n \n".encode()
    )
    trailer = (
        b"trailer\n<< /Size 3 /Root 1 0 R >>\nstartxref\n"
        + f"{xref_offset}\n".encode()
        + b"%%EOF\n"
    )
    path.write_bytes(body + xref + trailer)


def make_encrypted_pdf(path: Path) -> None:
    """Password-protected PDF (AES-256)."""
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 72), "Encrypted content behind a password.")
    doc.save(
        path,
        encryption=pymupdf.PDF_ENCRYPT_AES_256,
        user_pw=ENCRYPTED_PASSWORD,
        owner_pw=ENCRYPTED_PASSWORD,
    )
    doc.close()


def make_truncated_pdf(path: Path) -> None:
    """First half of the digital PDF: parses as broken bytes."""
    data = (FIXTURES_DIR / "digital.pdf").read_bytes()
    path.write_bytes(data[: len(data) // 2])


def make_zero_byte_pdf(path: Path) -> None:
    """Zero bytes with a .pdf name."""
    path.write_bytes(b"")


def make_fake_executable_pdf(path: Path) -> None:
    """Windows executable bytes renamed to .pdf (magic-byte mismatch case)."""
    path.write_bytes(b"MZ\x90\x00" + b"\x00" * 60)


def main() -> None:
    FIXTURES_DIR.mkdir(parents=True, exist_ok=True)
    make_digital_pdf(FIXTURES_DIR / "digital.pdf")
    make_scanned_pdf(FIXTURES_DIR / "scanned.pdf")
    make_empty_pdf(FIXTURES_DIR / "empty.pdf")
    make_encrypted_pdf(FIXTURES_DIR / "encrypted.pdf")
    make_truncated_pdf(FIXTURES_DIR / "truncated.pdf")
    make_zero_byte_pdf(FIXTURES_DIR / "zero_byte.pdf")
    make_fake_executable_pdf(FIXTURES_DIR / "fake_executable.pdf")
    for fixture in sorted(FIXTURES_DIR.glob("*.pdf")):
        size = fixture.stat().st_size
        if size >= 200_000:
            raise SystemExit(f"{fixture.name} is {size} bytes (limit 200 KB)")
        print(f"{fixture.name}: {size} bytes")


if __name__ == "__main__":
    main()
