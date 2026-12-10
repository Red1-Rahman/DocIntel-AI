"""accept_file: dedupe by sha256, record the row, clean up on rejection."""

import asyncio
import hashlib
import io
import struct
from uuid import UUID

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from docintel.core.config import Settings
from docintel.core.errors import UnsupportedFileType
from docintel.db.models import Document
from docintel.ingestion import service as ingestion_service
from docintel.ingestion.service import AcceptResult, accept_file
from docintel.ingestion.storage import resolve_storage_path

from .test_database import _migrate
from .test_database import postgres_url as _postgres_url  # noqa: F401 - fixture

PNG = (
    b"\x89PNG\r\n\x1a\n"
    + struct.pack(">I", 13)
    + b"IHDR"
    + struct.pack(">II", 8, 8)
    + b"\x08\x06\x00\x00\x00"
)


@pytest.mark.integration
def test_accept_file_deduplicates_and_rejects(
    _postgres_url: str,  # noqa: F811 - injects the shared fixture
    tmp_path_factory: pytest.TempPathFactory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _migrate(_postgres_url, "head", "upgrade")
    uploads = tmp_path_factory.mktemp("uploads")

    async def exercise() -> UUID:
        engine = create_async_engine(_postgres_url)
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        cfg = Settings(database_url=_postgres_url, storage_dir=str(uploads))
        async with sessions() as session:
            first = await accept_file(session, io.BytesIO(PNG), filename="scan.png", settings=cfg)
            assert first.duplicate is False
            first_document_id = first.document.id
            assert first.document.storage_key is not None

            second = await accept_file(session, io.BytesIO(PNG), filename="copy.png", settings=cfg)
            assert second.duplicate is True
            assert second.document.id == first.document.id
            assert second.document.storage_key == first.document.storage_key

            with pytest.raises(UnsupportedFileType):
                await accept_file(session, io.BytesIO(PNG), filename="invoice.pdf", settings=cfg)

            rows = list((await session.execute(select(Document))).scalars().all())
            assert len(rows) == 1
            assert rows[0].filename == "scan.png"
            assert rows[0].mime == "image/png"

            concurrent_png = PNG[:16] + struct.pack(">II", 9, 8) + PNG[24:]
            concurrent_sha256 = hashlib.sha256(concurrent_png).hexdigest()
            original_lookup = ingestion_service.get_document_by_sha256
            initial_lookups = 0
            both_looked_up = asyncio.Event()

            async def synchronized_lookup(
                upload_session: AsyncSession, sha256: str
            ) -> Document | None:
                nonlocal initial_lookups
                if sha256 != concurrent_sha256 or initial_lookups >= 2:
                    return await original_lookup(upload_session, sha256)
                result = await original_lookup(upload_session, sha256)
                initial_lookups += 1
                if initial_lookups == 2:
                    both_looked_up.set()
                await both_looked_up.wait()
                return result

            monkeypatch.setattr(ingestion_service, "get_document_by_sha256", synchronized_lookup)

            async def concurrent_upload() -> AcceptResult:
                async with sessions() as upload_session:
                    return await accept_file(
                        upload_session,
                        io.BytesIO(concurrent_png),
                        filename="concurrent.png",
                        settings=cfg,
                    )

            concurrent_results = await asyncio.gather(concurrent_upload(), concurrent_upload())
            assert sorted(result.duplicate for result in concurrent_results) == [False, True]
            assert concurrent_results[0].document.id == concurrent_results[1].document.id
            concurrent_rows = list(
                (
                    await session.execute(
                        select(Document).where(Document.sha256 == concurrent_sha256)
                    )
                )
                .scalars()
                .all()
            )
            assert len(concurrent_rows) == 1
        await engine.dispose()
        return first_document_id

    first_document_id = asyncio.run(exercise())

    stored_files = [p for p in uploads.iterdir() if p.is_file()]
    assert len(stored_files) == 2
    assert all(path.suffix == ".png" for path in stored_files)

    async def verify_reloaded_storage_key() -> None:
        engine = create_async_engine(_postgres_url)
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        async with sessions() as session:
            document = await session.get(Document, first_document_id)
            assert document is not None
            assert document.storage_key is not None
            stored_path = resolve_storage_path(document.storage_key, storage_dir=uploads)
            assert stored_path.is_file()
        await engine.dispose()

    asyncio.run(verify_reloaded_storage_key())
