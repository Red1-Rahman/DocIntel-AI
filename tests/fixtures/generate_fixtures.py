"""Regenerate the tiny fixture files under ``tests/fixtures/``.

Run from the repo root: ``uv run python tests/fixtures/generate_fixtures.py``
Only missing fixtures are written by default (the tree stays clean); pass
``--force`` to rebuild every fixture. Every committed fixture stays under 200 KB.
Note: ``encrypted.pdf`` is not byte-stable across rebuilds (AES uses a random IV).
"""

import io
import struct
import sys
import zlib
from pathlib import Path

import openpyxl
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
    doc.save(path, deflate=True, no_new_id=True)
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
    doc.save(path, deflate=True, no_new_id=True)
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
        no_new_id=True,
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


def make_rotated_png(path: Path) -> None:
    """400x200 PNG tagged with EXIF orientation 6 (rotate 90 CW to display)."""
    image = Image.new("RGB", (400, 200), (255, 255, 255))
    font = ImageFont.load_default(size=40)
    ImageDraw.Draw(image).text((20, 70), "ROTATED", fill=(0, 0, 0), font=font)
    exif = Image.Exif()
    exif[274] = 6  # Orientation
    image.save(path, exif=exif)


def make_three_frame_tiff(path: Path) -> None:
    """Three-frame grayscale TIFF: each frame must become one page."""
    frames = [Image.new("L", (320, 240), shade) for shade in (32, 128, 224)]
    frames[0].save(
        path, format="TIFF", save_all=True, append_images=frames[1:], compression="tiff_lzw"
    )


def make_one_pixel_png(path: Path) -> None:
    """Smallest valid image; must still process without crashing."""
    Image.new("L", (1, 1), 0).save(path)


def make_truncated_png(path: Path) -> None:
    """First half of the rotated PNG: header parses, pixel data is cut off."""
    data = (FIXTURES_DIR / "rotated.png").read_bytes()
    path.write_bytes(data[: len(data) // 2])


def make_huge_dimension_png(path: Path) -> None:
    """PNG header declaring 60000x60000 pixels: a decompression bomb."""
    signature = b"\x89PNG\r\n\x1a\n"
    ihdr_data = struct.pack(">IIBBBBB", 60_000, 60_000, 8, 0, 0, 0, 0)
    chunk = (
        struct.pack(">I", 13)
        + b"IHDR"
        + ihdr_data
        + struct.pack(">I", zlib.crc32(b"IHDR" + ihdr_data))
    )
    path.write_bytes(signature + chunk)


def make_multi_sheet_xlsx(path: Path) -> None:
    """Three sheets: merged title + header + data, an empty sheet, a plain table."""
    workbook = openpyxl.Workbook()
    invoice = workbook.active
    invoice.title = "Invoice"
    invoice.merge_cells("A1:C1")
    invoice["A1"] = "Quarterly Invoice Report"
    invoice.append(["Item", "Qty", "Price"])
    invoice.append(["Widget", 2, 19.99])
    invoice.append(["Gadget", 1, 125.0])
    workbook.create_sheet("Empty")
    items = workbook.create_sheet("Items")
    items.append(["SKU", "Amount"])
    items.append(["A-1", 42.5])
    merged = workbook.create_sheet("Merged")
    merged.merge_cells("A1:C1")
    merged["A1"] = "Quarterly Report"
    merged.merge_cells("A2:C2")
    merged["A2"] = "Details"
    merged.append(["Widget", 2, 19.99])
    workbook.save(path)


def make_latin1_csv(path: Path) -> None:
    """ISO-8859-1 CSV with ';' delimiter and accented French text."""
    content = "Client;Ville;Montant\nÉléphant SAS;été à Paris;1234,56\nCafé Étoile;Zürich;99,00\n"
    path.write_bytes(content.encode("iso-8859-1"))


def make_corrupt_xlsx(path: Path) -> None:
    """First half of the multi-sheet workbook: a broken zip."""
    data = (FIXTURES_DIR / "multi_sheet.xlsx").read_bytes()
    path.write_bytes(data[: len(data) // 2])


def main() -> None:
    force = "--force" in sys.argv[1:]
    FIXTURES_DIR.mkdir(parents=True, exist_ok=True)
    fixtures = [
        (FIXTURES_DIR / "digital.pdf", make_digital_pdf),
        (FIXTURES_DIR / "scanned.pdf", make_scanned_pdf),
        (FIXTURES_DIR / "empty.pdf", make_empty_pdf),
        (FIXTURES_DIR / "encrypted.pdf", make_encrypted_pdf),
        (FIXTURES_DIR / "truncated.pdf", make_truncated_pdf),
        (FIXTURES_DIR / "zero_byte.pdf", make_zero_byte_pdf),
        (FIXTURES_DIR / "fake_executable.pdf", make_fake_executable_pdf),
        (FIXTURES_DIR / "rotated.png", make_rotated_png),
        (FIXTURES_DIR / "three_frame.tiff", make_three_frame_tiff),
        (FIXTURES_DIR / "one_pixel.png", make_one_pixel_png),
        (FIXTURES_DIR / "truncated.png", make_truncated_png),
        (FIXTURES_DIR / "huge_dimension.png", make_huge_dimension_png),
        (FIXTURES_DIR / "multi_sheet.xlsx", make_multi_sheet_xlsx),
        (FIXTURES_DIR / "latin1.csv", make_latin1_csv),
        (FIXTURES_DIR / "corrupt.xlsx", make_corrupt_xlsx),
    ]
    for path, builder in fixtures:
        if force or not path.exists():
            builder(path)
    for fixture in sorted(FIXTURES_DIR.glob("*.*")):
        if fixture.suffix == ".py":
            continue
        size = fixture.stat().st_size
        if size >= 200_000:
            raise SystemExit(f"{fixture.name} is {size} bytes (limit 200 KB)")
        print(f"{fixture.name}: {size} bytes")


if __name__ == "__main__":
    main()
