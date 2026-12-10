import asyncio
import socket
import time
from collections.abc import Iterator

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import inspect
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from testcontainers.community.postgres import PostgresContainer

from docintel.core.errors import DuplicateInvoiceError
from docintel.db.models import Invoice
from docintel.db.repositories.documents import create_document
from docintel.db.repositories.events import add_event
from docintel.db.repositories.extractions import save_extraction
from docintel.db.repositories.invoices import create_invoice, list_invoices
from docintel.db.repositories.pages import PageData, search_pages, upsert_pages


@pytest.fixture(scope="module")
def postgres_url() -> Iterator[str]:
    with PostgresContainer("postgres:16-alpine", driver="asyncpg") as postgres:
        port = int(postgres.get_exposed_port(5432))
        deadline = time.monotonic() + 15
        while True:
            try:
                with socket.create_connection(("127.0.0.1", port), timeout=1):
                    break
            except OSError:
                if time.monotonic() >= deadline:
                    raise
                time.sleep(0.1)
        yield postgres.get_connection_url(host="127.0.0.1")


def _migrate(url: str, revision: str, direction: str) -> None:
    config = Config("alembic.ini")
    config.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    if direction == "upgrade":
        command.upgrade(config, revision)
    else:
        command.downgrade(config, revision)


@pytest.mark.integration
def test_migration_and_postgres_repositories(postgres_url: str) -> None:
    _migrate(postgres_url, "head", "upgrade")
    config = Config("alembic.ini")
    config.set_main_option("sqlalchemy.url", postgres_url.replace("%", "%%"))
    command.check(config)

    async def exercise_database() -> None:
        engine = create_async_engine(postgres_url)
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        async with sessions.begin() as session:
            document = await create_document(
                session,
                filename="invoice.pdf",
                mime="application/pdf",
                sha256="a" * 64,
                size=1024,
            )
            page_data: list[PageData] = [
                {
                    "page_no": 1,
                    "source": "text_layer",
                    "text": "Invoice from Acme Corporation, invoice number AC-100.",
                    "ocr_confidence": None,
                }
            ]
            await upsert_pages(session, document.id, page_data)
            await upsert_pages(
                session,
                document.id,
                [page_data[0] | {"text": "Updated invoice from Acme Corporation."}],
            )
            extraction = await save_extraction(
                session,
                document_id=document.id,
                version=1,
                model="test-model",
                prompt_version="v1",
                raw_json={"invoice_number": "AC-100"},
            )
            await add_event(
                session,
                document_id=document.id,
                stage="extract",
                status="completed",
                duration_ms=12,
            )
            invoice = await create_invoice(
                session,
                Invoice(
                    document_id=document.id,
                    extraction_id=extraction.id,
                    number="AC-100",
                    supplier="Acme Corporation",
                    supplier_norm="acmecorporation",
                    number_norm="AC100",
                ),
            )
            assert invoice.id is not None
            with pytest.raises(DuplicateInvoiceError):
                await create_invoice(
                    session,
                    Invoice(
                        document_id=document.id,
                        number="AC-100",
                        supplier="Acme Corporation",
                        supplier_norm="acmecorporation",
                        number_norm="AC100",
                    ),
                )
            results = await search_pages(session, '"Updated invoice"')
            assert [page.page_no for page in results] == [1]
            assert await list_invoices(session, status="needs_review") == [invoice]
        await engine.dispose()

    asyncio.run(exercise_database())
    _migrate(postgres_url, "base", "downgrade")

    async def assert_empty_schema() -> None:
        engine = create_async_engine(postgres_url)
        async with engine.connect() as connection:
            table_names = await connection.run_sync(
                lambda sync_connection: inspect(sync_connection).get_table_names()
            )
        await engine.dispose()
        assert table_names == ["alembic_version"]

    asyncio.run(assert_empty_schema())
