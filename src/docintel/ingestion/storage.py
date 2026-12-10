"""Streamed upload storage: byte cap, random name, sha256 while streaming."""

import hashlib
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO

from docintel.core.errors import FileTooLarge

CHUNK_BYTES = 64 * 1024


@dataclass(frozen=True)
class StoredFile:
    path: Path
    size: int
    sha256: str


def save_stream(stream: BinaryIO, *, dest_dir: Path, max_bytes: int) -> StoredFile:
    """Write ``stream`` to ``dest_dir/<uuid>.part``, hashing as it goes.

    The partial file is removed if the stream is oversize or raises.
    """
    dest_dir.mkdir(parents=True, exist_ok=True)
    path = dest_dir / f"{uuid.uuid4().hex}.part"
    digest = hashlib.sha256()
    size = 0
    try:
        with path.open("wb") as handle:
            while chunk := stream.read(CHUNK_BYTES):
                size += len(chunk)
                if size > max_bytes:
                    raise FileTooLarge(f"file exceeds the {max_bytes} byte limit")
                digest.update(chunk)
                handle.write(chunk)
    except BaseException:
        path.unlink(missing_ok=True)
        raise
    return StoredFile(path=path, size=size, sha256=digest.hexdigest())


def finalize(stored: StoredFile, extension: str) -> Path:
    """Rename the temporary ``.part`` file to ``<uuid><extension>``."""
    target = stored.path.with_suffix(extension)
    stored.path.rename(target)
    return target


def resolve_storage_path(storage_key: str, *, storage_dir: Path) -> Path:
    """Resolve a database storage key without allowing it to escape the storage directory."""
    if (
        not storage_key
        or Path(storage_key).name != storage_key
        or "/" in storage_key
        or "\\" in storage_key
    ):
        raise ValueError("storage key must be a file name")
    return storage_dir / storage_key
