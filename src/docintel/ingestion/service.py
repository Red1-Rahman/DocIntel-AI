"""Accept uploads: sniff, guard, hash, dedupe and record the document row."""

import asyncio
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO
from uuid import UUID

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from docintel.core.config import Settings, get_settings
from docintel.db.models import Document
from docintel.db.repositories.documents import create_document, get_document_by_sha256
from docintel.ingestion import guards, sniff
from docintel.ingestion.sniff import DocType
from docintel.ingestion.storage import StoredFile, finalize, save_stream

logger = logging.getLogger(__name__)

_IMAGE_TYPES = frozenset({DocType.PNG, DocType.JPEG, DocType.TIFF})


@dataclass(frozen=True)
class AcceptResult:
    document: Document
    duplicate: bool


async def accept_file(
    session: AsyncSession,
    stream: BinaryIO,
    *,
    filename: str,
    batch_id: UUID | None = None,
    settings: Settings | None = None,
) -> AcceptResult:
    """Store a validated upload and create its ``documents`` row.

    Returns the existing row with ``duplicate=True`` when the sha256 already
    exists; any failure removes the stored file.
    """
    cfg = settings or get_settings()
    stored = await _save_stream(
        stream,
        dest_dir=Path(cfg.storage_dir),
        max_bytes=cfg.max_upload_mb * 1024 * 1024,
    )
    path = stored.path
    try:
        doc_type = await asyncio.to_thread(_confirm_type, path, filename, cfg)
        path = await asyncio.to_thread(finalize, stored, sniff.EXTENSIONS[doc_type])
        return await _record(session, stored, path, filename, doc_type, batch_id)
    except BaseException:
        await asyncio.to_thread(path.unlink, missing_ok=True)
        raise


async def _save_stream(stream: BinaryIO, *, dest_dir: Path, max_bytes: int) -> StoredFile:
    worker = asyncio.create_task(
        asyncio.to_thread(save_stream, stream, dest_dir=dest_dir, max_bytes=max_bytes)
    )
    try:
        return await asyncio.shield(worker)
    except asyncio.CancelledError as cancellation:
        try:
            stored = await _wait_for_task(worker)
            cleanup = asyncio.create_task(asyncio.to_thread(stored.path.unlink, missing_ok=True))
            await _wait_for_task(cleanup)
        except (Exception, asyncio.CancelledError) as error:
            raise cancellation from error
        raise cancellation


async def _wait_for_task[T](task: asyncio.Task[T]) -> T:
    while not task.done():
        try:
            await asyncio.shield(task)
        except asyncio.CancelledError:
            continue
    return task.result()


async def _record(
    session: AsyncSession,
    stored: StoredFile,
    path: Path,
    filename: str,
    doc_type: DocType,
    batch_id: UUID | None,
) -> AcceptResult:
    existing = await get_document_by_sha256(session, stored.sha256)
    if existing is not None:
        await asyncio.to_thread(path.unlink, missing_ok=True)
        logger.info("duplicate upload rejected", extra={"sha256": stored.sha256[:12]})
        return AcceptResult(document=existing, duplicate=True)
    try:
        document = await create_document(
            session,
            filename=_safe_name(filename),
            mime=sniff.MIME_TYPES[doc_type],
            sha256=stored.sha256,
            size=stored.size,
            storage_key=path.name,
            batch_id=batch_id,
        )
        await session.commit()
    except IntegrityError:
        # Concurrent upload of the same bytes: the unique index won the race.
        await session.rollback()
        existing = await get_document_by_sha256(session, stored.sha256)
        if existing is None:
            raise
        await asyncio.to_thread(path.unlink, missing_ok=True)
        return AcceptResult(document=existing, duplicate=True)
    return AcceptResult(document=document, duplicate=False)


def _confirm_type(path: Path, filename: str, cfg: Settings) -> DocType:
    with path.open("rb") as handle:
        sample = handle.read(sniff.SAMPLE_BYTES)
    doc_type = sniff.detect_type(sample, filename)
    if doc_type is DocType.XLSX:
        names = guards.guard_zip(
            path,
            max_uncompressed_bytes=cfg.max_zip_uncompressed_mb * 1024 * 1024,
            max_entries=cfg.max_zip_entries,
        )
        sniff.assert_xlsx_members(names)
    elif doc_type in _IMAGE_TYPES:
        guards.guard_image(path, max_pixels=cfg.max_image_pixels)
    return doc_type


def _safe_name(filename: str) -> str:
    """Keep only the base name, capped at the column width."""
    name = Path(filename.replace("\\", "/")).name.strip()
    return name[:255] or "upload"
