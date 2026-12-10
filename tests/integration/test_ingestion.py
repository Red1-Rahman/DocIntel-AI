"""accept_file: dedupe by sha256, record the row, clean up on rejection."""

import asyncio
import io
import struct

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from docintel.core.config import Settings
from docintel.core.errors import UnsupportedFileType
from docintel.db.models import Document
from docintel.ingestion.service import accept_file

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
) -> None:
    _migrate(_postgres_url, "head", "upgrade")
    uploads = tmp_path_factory.mktemp("uploads")

    async def exercise() -> None:
        engine = create_async_engine(_postgres_url)
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        cfg = Settings(database_url=_postgres_url, storage_dir=str(uploads))
        async with sessions() as session:
            first = await accept_file(session, io.BytesIO(PNG), filename="scan.png", settings=cfg)
            assert first.duplicate is False

            second = await accept_file(session, io.BytesIO(PNG), filename="copy.png", settings=cfg)
            assert second.duplicate is True
            assert second.document.id == first.document.id

            with pytest.raises(UnsupportedFileType):
                await accept_file(session, io.BytesIO(PNG), filename="invoice.pdf", settings=cfg)

            rows = list((await session.execute(select(Document))).scalars().all())
            assert len(rows) == 1
            assert rows[0].filename == "scan.png"
            assert rows[0].mime == "image/png"
        await engine.dispose()

    asyncio.run(exercise())

    stored_files = [p for p in uploads.iterdir() if p.is_file()]
    assert len(stored_files) == 1
    assert stored_files[0].suffix == ".png"
