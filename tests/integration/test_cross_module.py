"""Cross-module slice: upload (T03) -> process (T04) -> persist pages (T02).

Also pins the T01 error-code contract where those boundaries meet.
"""

import asyncio
import io
from pathlib import Path

import pytest
from PIL import Image
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from docintel.core.config import Settings
from docintel.core.errors import (
    ErrorCode,
    FileTooLarge,
    PasswordProtected,
    UnsupportedFileType,
)
from docintel.db.models import Page
from docintel.db.repositories.pages import PageData, upsert_pages
from docintel.ingestion.service import accept_file
from docintel.ingestion.sniff import DocType
from docintel.ingestion.storage import resolve_storage_path
from docintel.processing.router import PagePipeline, route
from docintel.processing.types import OcrResult, PageSource

from .test_database import _migrate
from .test_database import postgres_url as _postgres_url  # noqa: F401 - fixture

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"


class StaticOcr:
    """Structural stand-in; the digital-PDF pages never reach OCR."""

    def recognize(self, image: Image.Image) -> OcrResult:
        return OcrResult(text="", words=())


@pytest.mark.integration
def test_upload_process_persist_roundtrip(
    _postgres_url: str,  # noqa: F811 - injects the shared fixture
    tmp_path_factory: pytest.TempPathFactory,
) -> None:
    _migrate(_postgres_url, "head", "upgrade")
    uploads = tmp_path_factory.mktemp("uploads")
    pdf_bytes = (FIXTURES / "digital.pdf").read_bytes()

    async def exercise() -> None:
        engine = create_async_engine(_postgres_url)
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        cfg = Settings(database_url=_postgres_url, storage_dir=str(uploads))
        async with sessions() as session:
            # T03 accepts the upload and records it as queued.
            accepted = await accept_file(
                session, io.BytesIO(pdf_bytes), filename="digital.pdf", settings=cfg
            )
            assert accepted.duplicate is False
            assert accepted.document.status == "queued"
            assert accepted.document.storage_key is not None

            # T04 processes the stored file, one page at a time.
            stored = resolve_storage_path(accepted.document.storage_key, storage_dir=uploads)
            pipeline = route(stored, ocr_engine=StaticOcr())
            assert isinstance(pipeline, PagePipeline)
            assert pipeline.doc_type is DocType.PDF
            pages = list(pipeline.pages)
            assert [page.page_no for page in pages] == [1, 2]
            assert all(page.source is PageSource.TEXT_LAYER for page in pages)

            # T02 persists exactly what processing produced.
            page_data: list[PageData] = [
                {
                    "page_no": page.page_no,
                    "source": str(page.source),
                    "text": page.text,
                    "ocr_confidence": None,
                }
                for page in pages
            ]
            inserted = await upsert_pages(session, accepted.document.id, page_data)
            assert len(inserted) == 2
            stored_pages = list(
                (
                    await session.execute(
                        select(Page)
                        .where(Page.document_id == accepted.document.id)
                        .order_by(Page.page_no)
                    )
                )
                .scalars()
                .all()
            )
            assert [row.text for row in stored_pages] == [page.text for page in pages]

            # Identical bytes dedupe back to the same document.
            again = await accept_file(
                session, io.BytesIO(pdf_bytes), filename="copy.pdf", settings=cfg
            )
            assert again.duplicate is True
            assert again.document.id == accepted.document.id
        await engine.dispose()

    asyncio.run(exercise())


@pytest.mark.integration
def test_error_codes_hold_across_boundaries(
    _postgres_url: str,  # noqa: F811 - injects the shared fixture
    tmp_path_factory: pytest.TempPathFactory,
) -> None:
    _migrate(_postgres_url, "head", "upgrade")
    uploads = tmp_path_factory.mktemp("uploads")
    pdf_bytes = (FIXTURES / "digital.pdf").read_bytes()

    async def exercise() -> None:
        engine = create_async_engine(_postgres_url)
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        cfg = Settings(database_url=_postgres_url, storage_dir=str(uploads))
        async with sessions() as session:
            # T03 rejects content that contradicts the extension (T01 code).
            with pytest.raises(UnsupportedFileType) as mismatch:
                await accept_file(session, io.BytesIO(pdf_bytes), filename="scan.png", settings=cfg)
            assert mismatch.value.code is ErrorCode.UNSUPPORTED_FILE_TYPE

            # T01 settings limit rejects an oversized upload.
            strict = Settings(database_url=_postgres_url, storage_dir=str(uploads), max_upload_mb=0)
            with pytest.raises(FileTooLarge) as too_large:
                await accept_file(
                    session, io.BytesIO(pdf_bytes), filename="big.pdf", settings=strict
                )
            assert too_large.value.code is ErrorCode.FILE_TOO_LARGE

            # T04 surfaces encryption as the typed T01 code while processing.
            accepted = await accept_file(
                session,
                io.BytesIO((FIXTURES / "encrypted.pdf").read_bytes()),
                filename="secret.pdf",
                settings=cfg,
            )
            assert accepted.document.storage_key is not None
            stored = resolve_storage_path(accepted.document.storage_key, storage_dir=uploads)
            pipeline = route(stored, ocr_engine=StaticOcr())
            with pytest.raises(PasswordProtected) as locked:
                list(pipeline.pages)
            assert locked.value.code is ErrorCode.PASSWORD_PROTECTED
        await engine.dispose()

    asyncio.run(exercise())
