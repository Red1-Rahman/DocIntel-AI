"""Magic-byte sniffing and zip/image bomb guards."""

import io
import struct
import zipfile
from pathlib import Path

import pytest

from docintel.core.errors import CorruptFile, UnsupportedFileType
from docintel.ingestion import guards, sniff
from docintel.ingestion.sniff import DocType


def _png(width: int = 8, height: int = 8) -> bytes:
    ihdr = struct.pack(">II", width, height) + b"\x08\x06\x00\x00\x00"
    return b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 13) + b"IHDR" + ihdr


def _jpeg(width: int = 8, height: int = 8) -> bytes:
    sof = b"\xff\xc0" + struct.pack(">HBHHB", 8, 8, height, width, 1)
    return b"\xff\xd8" + b"\xff\xe0\x00\x04JJ" + sof + b"\xff\xd9"


def _tiff(width: int = 8, height: int = 8) -> bytes:
    entries = struct.pack("<HHII", 256, 3, 1, width) + struct.pack("<HHII", 257, 3, 1, height)
    header = b"II*\x00" + struct.pack("<I", 8)
    return header + struct.pack("<H", 2) + entries + struct.pack("<I", 0)


def _big_endian_tiff(width: int = 8, height: int = 8) -> bytes:
    entries = b"".join(
        struct.pack(">HHI", tag, 3, 1) + struct.pack(">H", value) + b"\x00\x00"
        for tag, value in ((256, width), (257, height))
    )
    header = b"MM\x00*" + struct.pack(">I", 8)
    return header + struct.pack(">H", 2) + entries + struct.pack(">I", 0)


def _xlsx(*, with_workbook: bool = True) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", "<Types/>")
        if with_workbook:
            archive.writestr("xl/workbook.xml", "<workbook/>")
    return buffer.getvalue()


@pytest.mark.parametrize(
    ("payload", "filename", "expected"),
    [
        (b"%PDF-1.7\n1 0 obj", "invoice.pdf", DocType.PDF),
        (_png(), "scan.png", DocType.PNG),
        (_jpeg(), "photo.jpg", DocType.JPEG),
        (_jpeg(), "photo.jpeg", DocType.JPEG),
        (_tiff(), "page.tiff", DocType.TIFF),
        (_xlsx(), "book.xlsx", DocType.XLSX),
        (b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 64, "legacy.xls", DocType.XLS),
        (b"name,amount\nAcme,10\n", "list.csv", DocType.CSV),
    ],
)
def test_detect_type_confirms_supported_formats(
    payload: bytes, filename: str, expected: DocType
) -> None:
    assert sniff.detect_type(payload[: sniff.SAMPLE_BYTES], filename) is expected


def test_detect_type_rejects_extension_content_mismatch() -> None:
    with pytest.raises(UnsupportedFileType):
        sniff.detect_type(_png(), "invoice.pdf")


def test_detect_type_rejects_unsupported_extension() -> None:
    with pytest.raises(UnsupportedFileType):
        sniff.detect_type(b"anything at all", "notes.txt")


def test_detect_type_rejects_missing_extension() -> None:
    with pytest.raises(UnsupportedFileType):
        sniff.detect_type(b"%PDF-1.7", "invoice")


def test_detect_type_rejects_empty_file() -> None:
    with pytest.raises(UnsupportedFileType):
        sniff.detect_type(b"", "invoice.pdf")


def test_detect_type_rejects_csv_with_nul_bytes() -> None:
    with pytest.raises(UnsupportedFileType):
        sniff.detect_type(b"a,b\x00c\n", "list.csv")


def test_detect_type_rejects_csv_with_bad_encoding() -> None:
    with pytest.raises(UnsupportedFileType):
        sniff.detect_type(b"caf\xe9,10\n", "list.csv")


def test_detect_type_rejects_invalid_trailing_utf8_byte() -> None:
    with pytest.raises(UnsupportedFileType):
        sniff.detect_type(b"name,value\ninvoice,12\xff", "list.csv")


def test_detect_type_accepts_incomplete_utf8_at_sample_boundary() -> None:
    prefix = b"name,value\ninvoice,12"
    sample = prefix + b"x" * (sniff.SAMPLE_BYTES - len(prefix) - 2) + b"\xe2\x82"
    assert sniff.detect_type(sample, "list.csv") is DocType.CSV


def test_detect_type_rejects_incomplete_utf8_at_end_of_file() -> None:
    with pytest.raises(UnsupportedFileType):
        sniff.detect_type(b"name,value\ninvoice,12\xe2\x82", "list.csv")


def test_assert_xlsx_members_requires_workbook_entries() -> None:
    with pytest.raises(UnsupportedFileType):
        sniff.assert_xlsx_members(["mimetype", "META-INF/MANIFEST.MF"])
    with pytest.raises(UnsupportedFileType):
        sniff.assert_xlsx_members(["[Content_Types].xml", "xl/worksheets/sheet1.xml"])
    sniff.assert_xlsx_members(["[Content_Types].xml", "xl/workbook.xml"])


def test_guard_zip_rejects_corrupt_archive(tmp_path: Path) -> None:
    path = tmp_path / "bad.xlsx"
    path.write_bytes(b"PK\x03\x04 not really a zip")
    with pytest.raises(CorruptFile):
        guards.guard_zip(path, max_uncompressed_bytes=1000, max_entries=10)


def test_guard_zip_rejects_too_many_entries(tmp_path: Path) -> None:
    path = tmp_path / "many.xlsx"
    with zipfile.ZipFile(path, "w") as archive:
        for i in range(6):
            archive.writestr(f"xl/row{i}.xml", "<row/>")
    with pytest.raises(CorruptFile):
        guards.guard_zip(path, max_uncompressed_bytes=10_000, max_entries=5)


def test_guard_zip_rejects_uncompressed_size_bomb(tmp_path: Path) -> None:
    path = tmp_path / "bomb.xlsx"
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", "<Types/>")
        archive.writestr("xl/sheet1.xml", b"\x00" * 200_000)
    with pytest.raises(CorruptFile):
        guards.guard_zip(path, max_uncompressed_bytes=1000, max_entries=10)


def test_guard_zip_returns_entry_names(tmp_path: Path) -> None:
    path = tmp_path / "ok.xlsx"
    path.write_bytes(_xlsx())
    names = guards.guard_zip(path, max_uncompressed_bytes=10_000, max_entries=10)
    assert "[Content_Types].xml" in names


def test_image_dimensions_reads_png_jpeg_tiff(tmp_path: Path) -> None:
    for payload, name in ((_png(3, 4), "a.png"), (_jpeg(5, 6), "b.jpg"), (_tiff(7, 8), "c.tif")):
        path = tmp_path / name
        path.write_bytes(payload)
        expected = {"a.png": (3, 4), "b.jpg": (5, 6), "c.tif": (7, 8)}[name]
        assert guards.image_dimensions(path) == expected


def test_guard_image_allows_small_big_endian_tiff(tmp_path: Path) -> None:
    path = tmp_path / "big-endian.tiff"
    path.write_bytes(_big_endian_tiff())

    assert guards.image_dimensions(path) == (8, 8)
    guards.guard_image(path, max_pixels=1_000_000)


def test_guard_image_rejects_pixel_bomb(tmp_path: Path) -> None:
    path = tmp_path / "bomb.png"
    path.write_bytes(_png(width=100_000, height=100_000))
    with pytest.raises(CorruptFile):
        guards.guard_image(path, max_pixels=1_000_000)


def test_guard_image_allows_small_image(tmp_path: Path) -> None:
    path = tmp_path / "ok.png"
    path.write_bytes(_png(width=8, height=8))
    guards.guard_image(path, max_pixels=1_000_000)


def test_guard_image_rejects_uninspectable_image(tmp_path: Path) -> None:
    path = tmp_path / "broken.png"
    path.write_bytes(b"\x89PNG\r\n\x1a\n")
    with pytest.raises(CorruptFile, match="could not read image dimensions"):
        guards.guard_image(path, max_pixels=1)
