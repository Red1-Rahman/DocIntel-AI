"""Zip-bomb and image-bomb guards for stored uploads."""

import io
import struct
import zipfile
from pathlib import Path
from typing import BinaryIO, Final

from docintel.core.errors import CorruptFile

_MAX_IFD_ENTRIES: Final = 4096


def guard_zip(path: Path, *, max_uncompressed_bytes: int, max_entries: int) -> list[str]:
    """Reject corrupt archives and zip bombs; return the entry names."""
    try:
        with zipfile.ZipFile(path) as archive:
            infos = archive.infolist()
    except (OSError, zipfile.BadZipFile) as e:
        raise CorruptFile("file is not a valid zip archive") from e
    if len(infos) > max_entries:
        raise CorruptFile("zip archive has more entries than allowed")
    total = sum(info.file_size for info in infos)
    if total > max_uncompressed_bytes:
        raise CorruptFile("zip archive expands beyond the allowed size")
    return [info.filename for info in infos]


def guard_image(path: Path, *, max_pixels: int) -> None:
    """Reject images whose declared width x height exceeds the pixel limit."""
    dimensions = image_dimensions(path)
    if dimensions is None:
        raise CorruptFile("could not read image dimensions")
    width, height = dimensions
    if width <= 0 or height <= 0 or width * height > max_pixels:
        raise CorruptFile("image dimensions exceed the pixel limit")


def image_dimensions(path: Path) -> tuple[int, int] | None:
    """Read ``(width, height)`` from a PNG/JPEG/TIFF header, or ``None``."""
    with path.open("rb") as fh:
        header = fh.read(24)
        if header.startswith(b"\x89PNG\r\n\x1a\n"):
            if len(header) >= 24 and header[12:16] == b"IHDR":
                return struct.unpack(">II", header[16:24])
            return None
        if header.startswith(b"\xff\xd8\xff"):
            return _jpeg_dimensions(fh)
        if header.startswith((b"II*\x00", b"MM\x00*")):
            return _tiff_dimensions(fh, header)
    return None


def _jpeg_dimensions(fh: BinaryIO) -> tuple[int, int] | None:
    """Walk JPEG segments until a SOF marker yields the frame size."""
    fh.seek(2)
    while True:
        if fh.read(1) != b"\xff":
            return None
        code = fh.read(1)
        while code == b"\xff":  # fill bytes between markers
            code = fh.read(1)
        if not code:
            return None
        marker = code[0]
        if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7:
            continue  # markers without a length field
        length_bytes = fh.read(2)
        if len(length_bytes) < 2:
            return None
        length = struct.unpack(">H", length_bytes)[0]
        if length < 2:
            return None
        if 0xC0 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):
            payload = fh.read(5)
            if len(payload) < 5:
                return None
            _, height, width = struct.unpack(">BHH", payload)
            return width, height
        fh.seek(length - 2, io.SEEK_CUR)


def _tiff_dimensions(fh: BinaryIO, header: bytes) -> tuple[int, int] | None:
    """Read ImageWidth/ImageLength from the first TIFF IFD."""
    little_endian = header[:2] == b"II"

    def u16(raw: bytes) -> int:
        return int.from_bytes(raw, "little" if little_endian else "big")

    if len(header) < 8:
        return None
    offset = int.from_bytes(header[4:8], "little" if little_endian else "big")
    fh.seek(offset)
    count_bytes = fh.read(2)
    if len(count_bytes) < 2:
        return None
    count = u16(count_bytes)
    if count > _MAX_IFD_ENTRIES:
        return None
    dimensions: dict[int, int] = {}
    for _ in range(count):
        entry = fh.read(12)
        if len(entry) < 12:
            return None
        tag = u16(entry[:2])
        value_type = u16(entry[2:4])
        raw = entry[8:12]
        if tag not in (256, 257):
            continue
        if int.from_bytes(entry[4:8], "little" if little_endian else "big") != 1:
            return None  # count != 1 means the value field is an offset, not a size
        if value_type == 3:  # SHORT: left-justified in the value field
            value = u16(raw[:2])
        elif value_type == 4:  # LONG
            value = int.from_bytes(raw, "little" if little_endian else "big")
        else:
            return None
        dimensions[tag] = value
        if len(dimensions) == 2:
            return dimensions[256], dimensions[257]
    return None
