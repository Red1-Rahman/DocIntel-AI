"""Streamed storage: random name, sha256, byte cap, cleanup."""

import hashlib
import io
from pathlib import Path

import pytest

from docintel.core.errors import FileTooLarge
from docintel.ingestion import storage


def test_save_stream_writes_and_hashes(tmp_path: Path) -> None:
    payload = b"invoice payload"
    stored = storage.save_stream(io.BytesIO(payload), dest_dir=tmp_path, max_bytes=1000)
    assert stored.path.exists()
    assert stored.path.suffix == ".part"
    assert stored.path.read_bytes() == payload
    assert stored.size == len(payload)
    assert stored.sha256 == hashlib.sha256(payload).hexdigest()


def test_save_stream_uses_a_random_name(tmp_path: Path) -> None:
    first = storage.save_stream(io.BytesIO(b"a"), dest_dir=tmp_path, max_bytes=1000)
    second = storage.save_stream(io.BytesIO(b"a"), dest_dir=tmp_path, max_bytes=1000)
    assert first.path != second.path
    assert len(list(tmp_path.iterdir())) == 2


def test_save_stream_rejects_oversize_and_removes_partial(tmp_path: Path) -> None:
    with pytest.raises(FileTooLarge):
        storage.save_stream(io.BytesIO(b"x" * 100), dest_dir=tmp_path, max_bytes=10)
    assert list(tmp_path.iterdir()) == []


def test_save_stream_accepts_empty_stream(tmp_path: Path) -> None:
    stored = storage.save_stream(io.BytesIO(b""), dest_dir=tmp_path, max_bytes=10)
    assert stored.size == 0
    assert stored.path.exists()


def test_finalize_renames_part_to_extension(tmp_path: Path) -> None:
    stored = storage.save_stream(io.BytesIO(b"%PDF-1.7"), dest_dir=tmp_path, max_bytes=100)
    target = storage.finalize(stored, ".pdf")
    assert target.suffix == ".pdf"
    assert target.exists()
    assert not stored.path.exists()
